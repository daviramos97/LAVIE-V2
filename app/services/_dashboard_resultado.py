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


def aba_resultado(db: Session, d_ini: date, d_fim: date, regime: str = "competencia") -> dict[str, Any]:
    """DRE simplificado, ponto de equilíbrio, lucro/pedido, fluxo diário e Pareto 80/20."""
    reg = normalizar_regime(regime)
    ini_iso, fim_iso = d_ini.isoformat(), d_fim.isoformat()
    dias = max(1, (d_fim - d_ini).days + 1)
    dre, qtd_pedidos = _dre_competencia(db, ini_iso, fim_iso) if reg == "competencia" else _dre_caixa(db, ini_iso, fim_iso)
    rec, desp, res = dre["receita_liquida_cent"], dre["despesas_operacionais_cent"], dre["resultado_cent"]
    return {
        "regime": reg,
        "dre": dre,
        "ponto_equilibrio_cent": max(0, desp - rec),
        "lucro_medio_pedido_cent": dividir_arredondado(res, qtd_pedidos),
        "qtd_pedidos": qtd_pedidos,
        "fluxo_diario_medio_cent": dividir_arredondado(res, dias),
        "faturamento_diario_medio_cent": dividir_arredondado(rec, dias),
        "pareto": _pareto_produtos(db, d_ini, d_fim),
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
    else:
        top_par = dados_aba["pareto"][:12]
        base["pareto"] = {
            "rotulos": [p["nome"] for p in top_par],
            "valores": [cent_para_reais(p["receita_cent"]) for p in top_par],
            "acumulado": [p["pct_acumulado"] for p in top_par],
        }
    return base
