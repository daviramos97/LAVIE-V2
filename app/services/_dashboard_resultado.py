"""Consultas da aba Resultado (DRE + Pareto) e montagem de payloads Chart.js."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, StatusVenda
from app.models import Despesa, Parcela, Produto, Venda, VendaItem
from app.services._dashboard_periodo import (
    cent_para_reais,
    dividir_arredondado,
    normalizar_regime,
)
from app.services._custos_helpers import extrair_fragrancia_e_volume

_CORTE_LUCRO_REAL = date(2025, 1, 1)
_IGNORAR_FRAG = ("HIDRATANTE", "ESTOJO", "NAO ESPECIFICADA", "NÃO ESPECIFICADA")


def _pareto_produtos(db: Session, d_ini: date, d_fim: date) -> list[dict[str, Any]]:
    """Calcula análise Pareto (80/20) de produtos por receita (último item = 100%)."""
    nome_p = func.coalesce(Produto.nome, VendaItem.produto_nome)
    rows = db.execute(
        select(
            VendaItem.produto_id,
            func.coalesce(Produto.codigo, "").label("codigo"),
            nome_p.label("nome"),
            func.coalesce(func.sum(VendaItem.quantidade), 0).label("quantidade"),
            func.coalesce(func.sum(VendaItem.subtotal_cent), 0).label("receita_cent"),
        )
        .join(Venda, Venda.id == VendaItem.venda_id)
        .outerjoin(Produto, Produto.id == VendaItem.produto_id)
        .where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.data_venda >= d_ini.isoformat(),
            Venda.data_venda <= f"{d_fim.isoformat()} 23:59:59",
        )
        .group_by(VendaItem.produto_id, Produto.codigo, nome_p)
        .having(func.coalesce(func.sum(VendaItem.subtotal_cent), 0) > 0)
        .order_by(desc("receita_cent"), nome_p.asc())
    ).all()
    total_rec = sum(int(r.receita_cent or 0) for r in rows)
    if total_rec <= 0:
        return []
    pareto: list[dict[str, Any]] = []
    acum = 0
    for idx, r in enumerate(rows):
        rec = int(r.receita_cent or 0)
        pct_antes = (acum / total_rec) * 100.0
        acum += rec
        pareto.append(
            {
                "produto_id": r.produto_id,
                "codigo": r.codigo,
                "nome": r.nome,
                "quantidade": int(r.quantidade or 0),
                "receita_cent": rec,
                "pct_individual": round((rec / total_rec) * 100.0, 1),
                "pct_acumulado": 100.0 if idx == len(rows) - 1 else round((acum / total_rec) * 100.0, 1),
                "classe_abc": "A" if pct_antes < 80.0 else ("B" if pct_antes < 95.0 else "C"),
            }
        )
    return pareto


def _dre_competencia(db: Session, ini_iso: str, fim_iso: str) -> tuple[dict[str, Any], int]:
    fim_ts = f"{fim_iso} 23:59:59"
    v = db.execute(
        select(
            func.coalesce(func.sum(Venda.subtotal_cent), 0),
            func.coalesce(func.sum(Venda.desconto_cent), 0),
            func.coalesce(func.sum(Venda.frete_cent), 0),
            func.coalesce(func.sum(Venda.total_cent), 0),
            func.count(Venda.id),
        ).where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
    ).one()
    it = db.execute(
        select(
            func.coalesce(func.sum(VendaItem.quantidade * VendaItem.custo_unit_cent), 0),
            func.coalesce(func.sum(VendaItem.desconto_cent), 0),
        )
        .join(Venda, Venda.id == VendaItem.venda_id)
        .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
    ).one()
    desp = int(
        db.execute(
            select(func.coalesce(func.sum(Despesa.valor_cent), 0)).where(
                Despesa.status == StatusDespesa.ATIVA.value,
                Despesa.data_compra >= ini_iso,
                Despesa.data_compra <= fim_iso,
            )
        ).scalar_one()
        or 0
    )
    sub, desc_g, frete, rec, qtd = (int(x or 0) for x in v)
    cmv, desc_i = int(it[0] or 0), int(it[1] or 0)
    base_prod = sub - desc_g
    lucro_bruto = base_prod - cmv
    res = rec - desp
    return {
        "venda_bruta_cent": sub + desc_i,
        "descontos_cent": desc_g + desc_i,
        "frete_cent": frete,
        "receita_liquida_cent": rec,
        "cmv_cent": cmv,
        "lucro_bruto_cent": lucro_bruto,
        "margem_bruta_pct": round((lucro_bruto / base_prod) * 100.0, 1) if base_prod > 0 else 0.0,
        "despesas_operacionais_cent": desp,
        "resultado_cent": res,
        "margem_liquida_pct": round((res / rec) * 100.0, 1) if rec > 0 else 0.0,
    }, qtd


def _dre_caixa(db: Session, ini_iso: str, fim_iso: str) -> tuple[dict[str, Any], int]:
    ent = db.execute(
        select(func.coalesce(func.sum(Parcela.valor_cent), 0), func.count(func.distinct(Parcela.venda_id)))
        .join(Venda, Venda.id == Parcela.venda_id)
        .where(
            Parcela.venda_id.is_not(None),
            Parcela.status == StatusParcela.PAGO.value,
            Venda.status == StatusVenda.ATIVA.value,
            Parcela.pago_em >= ini_iso,
            Parcela.pago_em <= fim_iso,
        )
    ).one()
    desp = int(
        db.execute(
            select(func.coalesce(func.sum(Parcela.valor_cent), 0))
            .join(Despesa, Despesa.id == Parcela.despesa_id)
            .where(
                Parcela.despesa_id.is_not(None),
                Parcela.status == StatusParcela.PAGO.value,
                Despesa.status == StatusDespesa.ATIVA.value,
                Parcela.pago_em >= ini_iso,
                Parcela.pago_em <= fim_iso,
            )
        ).scalar_one()
        or 0
    )
    rec, qtd = int(ent[0] or 0), int(ent[1] or 0)
    res = rec - desp
    return {
        "venda_bruta_cent": rec,
        "descontos_cent": 0,
        "frete_cent": 0,
        "receita_liquida_cent": rec,
        "cmv_cent": None,
        "lucro_bruto_cent": None,
        "margem_bruta_pct": None,
        "despesas_operacionais_cent": desp,
        "resultado_cent": res,
        "margem_liquida_pct": round((res / rec) * 100.0, 1) if rec > 0 else 0.0,
    }, qtd


def _lucro_fragrancias_periodo(db: Session, d_ini: date, d_fim: date) -> tuple[list[dict[str, Any]], bool]:
    """Lucro bruto por fragrância (vendas ativas a partir de 01/01/2025, usando custo atual)."""
    if d_fim < _CORTE_LUCRO_REAL:
        return [], True
    ini_ef = max(d_ini, _CORTE_LUCRO_REAL)
    nome_p = func.coalesce(Produto.nome, VendaItem.produto_nome)
    rows = db.execute(
        select(
            nome_p.label("nome"),
            VendaItem.quantidade,
            VendaItem.subtotal_cent,
            VendaItem.custo_unit_cent,
            func.coalesce(Produto.custo_cent, 0).label("custo_atual_cent"),
        )
        .join(Venda, Venda.id == VendaItem.venda_id)
        .outerjoin(Produto, Produto.id == VendaItem.produto_id)
        .where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.data_venda >= ini_ef.isoformat(),
            Venda.data_venda <= f"{d_fim.isoformat()} 23:59:59",
        )
    ).all()
    agrup: dict[str, dict[str, Any]] = {}
    for r in rows:
        base, _ = extrair_fragrancia_e_volume(str(r.nome or ""))
        chave = (base or "").strip().upper()
        if not chave or any(t in chave for t in _IGNORAR_FRAG):
            continue
        qtd = int(r.quantidade or 0)
        rec = int(r.subtotal_cent or 0)
        if qtd <= 0 or rec <= 0:
            continue
        c_unit = int(r.custo_atual_cent or 0) or int(r.custo_unit_cent or 0)
        ent = agrup.setdefault(chave, {"nome": chave, "quantidade": 0, "receita_cent": 0, "custo_cent": 0})
        ent["quantidade"] += qtd
        ent["receita_cent"] += rec
        ent["custo_cent"] += qtd * c_unit
    lista: list[dict[str, Any]] = []
    for ent in agrup.values():
        lucro = ent["receita_cent"] - ent["custo_cent"]
        ent["lucro_cent"] = lucro
        ent["margem_pct"] = round((lucro / ent["receita_cent"]) * 100.0, 1) if ent["receita_cent"] > 0 else 0.0
        lista.append(ent)
    lista.sort(key=lambda x: (-x["lucro_cent"], -x["receita_cent"], x["nome"]))
    return lista, False


def _margem_unitaria_catalogo(db: Session) -> list[dict[str, Any]]:
    """Ranking unitário do catálogo ativo (prioriza 50 ml; senão o maior volume disponível)."""
    prods = db.execute(select(Produto).where(Produto.ativo == 1, Produto.preco_cent > 0)).scalars().all()
    melhor: dict[str, tuple[int, float, dict[str, Any]]] = {}
    for p in prods:
        base, vol = extrair_fragrancia_e_volume(p.nome)
        chave = (base or "").strip().upper()
        if not chave or vol <= 0 or any(t in chave for t in _IGNORAR_FRAG):
            continue
        prio = 2 if abs(vol - 50.0) < 0.5 else 1
        lucro = int(p.preco_cent) - int(p.custo_cent)
        margem = round((lucro / p.preco_cent) * 100.0, 1)
        item = {
            "nome": chave,
            "volume_ml": int(round(vol)),
            "preco_cent": int(p.preco_cent),
            "custo_cent": int(p.custo_cent),
            "lucro_cent": lucro,
            "margem_pct": margem,
        }
        ant = melhor.get(chave)
        if ant is None or (prio, vol) > (ant[0], ant[1]):
            melhor[chave] = (prio, vol, item)
    lista = [v[2] for v in melhor.values()]
    lista.sort(key=lambda x: (-x["margem_pct"], -x["lucro_cent"], x["nome"]))
    return lista


def aba_resultado(db: Session, d_ini: date, d_fim: date, regime: str = "competencia") -> dict[str, Any]:
    """DRE simplificado, ponto de equilíbrio, lucro/pedido e lucratividade por fragrância."""
    reg = normalizar_regime(regime)
    ini_iso, fim_iso = d_ini.isoformat(), d_fim.isoformat()
    dias = max(1, (d_fim - d_ini).days + 1)
    dre, qtd_pedidos = _dre_competencia(db, ini_iso, fim_iso) if reg == "competencia" else _dre_caixa(db, ini_iso, fim_iso)
    rec, desp, res = dre["receita_liquida_cent"], dre["despesas_operacionais_cent"], dre["resultado_cent"]
    lucro_per, antes_2025 = _lucro_fragrancias_periodo(db, d_ini, d_fim)
    return {
        "regime": reg,
        "dre": dre,
        "ponto_equilibrio_cent": max(0, desp - rec),
        "lucro_medio_pedido_cent": dividir_arredondado(res, qtd_pedidos),
        "qtd_pedidos": qtd_pedidos,
        "fluxo_diario_medio_cent": dividir_arredondado(res, dias),
        "faturamento_diario_medio_cent": dividir_arredondado(rec, dias),
        "pareto": _pareto_produtos(db, d_ini, d_fim),
        "lucratividade": {
            "periodo": lucro_per,
            "unitaria": _margem_unitaria_catalogo(db),
            "antes_2025": antes_2025,
            "recortado_2025": (not antes_2025) and d_ini < _CORTE_LUCRO_REAL,
        },
    }


def montar_dados_graficos(
    serie: dict[str, Any],
    dados_aba: dict[str, Any],
    aba: str,
    regime: str,
) -> dict[str, Any]:
    """Monta payload JSON pronto para Chart.js (valores já convertidos em reais no servidor)."""
    base: dict[str, Any] = {
        "aba": aba,
        "regime": regime,
        "rotulos": serie["rotulos"],
        "vendas": [cent_para_reais(c) for c in serie["vendas_cent"]],
        "despesas": [cent_para_reais(c) for c in serie["despesas_cent"]],
        "lucro": [cent_para_reais(c) for c in serie["lucro_cent"]],
        "margem": serie["margem_pct"],
    }
    if aba == "vendas":
        gens = [g for g in dados_aba["generos"] if g["quantidade"] > 0]
        base["generos"] = {
            "rotulos": [g["rotulo"] for g in gens],
            "quantidades": [g["quantidade"] for g in gens],
            "codigos": [g["codigo"] for g in gens],
        }
        top_p = dados_aba["top_produtos_qtd"][:8]
        base["top_produtos_qtd"] = {
            "rotulos": [p["nome"] for p in top_p],
            "quantidades": [p["quantidade"] for p in top_p],
        }
    elif aba == "despesas":
        cats = dados_aba["por_categoria"][:6]
        if len(dados_aba["por_categoria"]) > 6:
            restante = sum(c["total_cent"] for c in dados_aba["por_categoria"][6:])
            cats = [*cats, {"nome": "Outras", "total_cent": restante}]
        base["categorias"] = {
            "rotulos": [c["nome"] for c in cats],
            "valores": [cent_para_reais(c["total_cent"]) for c in cats],
        }
        forns = dados_aba["top_fornecedores"][:5]
        base["fornecedores"] = {
            "rotulos": [f["nome"] for f in forns],
            "valores": [cent_para_reais(f["total_cent"]) for f in forns],
        }
    elif aba == "estoque":
        base["estoque"] = dados_aba["graficos"]
    else:
        luc = dados_aba["lucratividade"]
        top_per = luc["periodo"][:12]
        top_uni = luc["unitaria"][:12]
        base["lucratividade"] = {
            "periodo": {
                "rotulos": [p["nome"] for p in top_per],
                "valores": [cent_para_reais(p["lucro_cent"]) for p in top_per],
                "margens": [p["margem_pct"] for p in top_per],
            },
            "unitaria": {
                "rotulos": [p["nome"] for p in top_uni],
                "valores": [p["margem_pct"] for p in top_uni],
                "lucros": [cent_para_reais(p["lucro_cent"]) for p in top_uni],
            },
        }
    return base
