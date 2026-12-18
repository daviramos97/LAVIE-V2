"""Gerador de Lotes Multi-Fragrância, Snapshots Imutáveis e Importadores de Pedidos/Estoque."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.enums import StatusLote
from app.erros import RegraNegocioError
from app.models import Config, Produto
from app.models_producao import Insumo, KitEmbalagem, LoteItem, LoteItemInsumoSnapshot, LoteProducao
from app.services._producao_ciclo import (
    alternar_status_producao_pedido,
    cancelar_lote,
    concluir_lote,
    consolidar_insumos_lote,
    iniciar_maceracao,
    obter_lote_detalhado,
)
from app.services._vendas_consulta import obter_lista_producao
from app.services.custos_config import obter_custo_essencia_por_mil
from app.services.formulas import (
    EnhancerEntrada,
    calcular_composicao,
    extrair_fragrancia_e_volume,
    obter_formula_ativa,
)
from app.services.insumos import custo_quantidade_cent, resolver_kit_padrao
from app.util.datas import hoje

__all__ = [
    "ItemLoteEntrada",
    "LoteEntrada",
    "alternar_status_producao_pedido",
    "cancelar_lote",
    "concluir_lote",
    "consolidar_insumos_lote",
    "criar_lote",
    "iniciar_maceracao",
    "itens_sugeridos_estoque_baixo",
    "itens_sugeridos_pedidos",
    "listar_lotes",
    "obter_lote_detalhado",
]


@dataclass
class ItemLoteEntrada:
    produto_id: int | None
    fragrancia_nome: str
    volume_unidade_ml: float
    quantidade_unidades: int
    genero: str | None = None
    incluir_embalagem: bool = True


@dataclass
class LoteEntrada:
    data_producao: str
    itens: list[ItemLoteEntrada]
    margem_perda_pct: float = 0.0
    dias_maceracao: int | None = None
    observacoes: str | None = None


def _consumir_proximo_codigo_lote(db: Session, data_iso: str) -> str:
    cfg = db.get(Config, "proximo_numero_lote")
    if cfg is None:
        cfg = Config(chave="proximo_numero_lote", valor="1")
        db.add(cfg)
    seq = int(cfg.valor)
    cfg.valor = str(seq + 1)
    ano = (data_iso or hoje().isoformat())[:4]
    return f"LVP-{ano}-{seq:03d}"


def _calcular_data_fim_maceracao(data_iso: str, dias: int) -> str:
    return (date.fromisoformat(data_iso[:10]) + timedelta(days=max(0, int(dias)))).isoformat()


def _montar_snapshots_item(
    db: Session,
    item_in: ItemLoteEntrada,
    fator_perda: float,
) -> tuple[dict[str, Any], list[LoteItemInsumoSnapshot]]:
    prod = db.get(Produto, item_in.produto_id) if item_in.produto_id else None
    if prod is not None:
        frag_base, vol_prod = extrair_fragrancia_e_volume(prod.nome)
        fragrancia = frag_base
        vol_un = float(item_in.volume_unidade_ml or vol_prod)
        genero, colecao, inspiracao, codigo_prod = item_in.genero or prod.genero, prod.colecao, prod.inspiracao, prod.codigo
    else:
        fragrancia = item_in.fragrancia_nome.strip().upper()
        vol_un = float(item_in.volume_unidade_ml or 50.0)
        genero, colecao, inspiracao, codigo_prod = item_in.genero or "MASCULINO", None, None, None

    qtd = int(item_in.quantidade_unidades)
    if qtd <= 0 or vol_un <= 0:
        raise RegraNegocioError("Quantidade e volume devem ser maiores que zero.")

    ess_pm_frag, ess_custom = obter_custo_essencia_por_mil(db, fragrancia)
    ess_override = ess_pm_frag if ess_custom else None
    formula = obter_formula_ativa(db, fragrancia)
    if formula is not None:
        enh = [EnhancerEntrada(i.insumo_id, i.unidade_entrada, i.quantidade_entrada) for i in formula.itens]
        calc = calcular_composicao(
            db, formula.volume_base_ml, formula.essencia_ml, formula.propileno_ml, formula.agua_ml, enh,
            formula.essencia_insumo_id, formula.solvente_insumo_id, formula.propileno_insumo_id, formula.agua_insumo_id,
            genero, custo_essencia_por_mil_override=ess_override,
        )
        vol_base, formula_id, formula_versao, dias_mac = float(formula.volume_base_ml), formula.id, formula.versao, formula.dias_maceracao
    else:
        calc = calcular_composicao(
            db, 50.0, 10.0, 1.0, 1.0, [], genero=genero, custo_essencia_por_mil_override=ess_override
        )
        vol_base, formula_id, formula_versao, dias_mac = 50.0, None, 0, 15

    escala_liq = (vol_un / vol_base) * qtd * fator_perda
    snapshots: list[LoteItemInsumoSnapshot] = []
    custo_item_total = 0

    for ln in calc["linhas"]:
        ins: Insumo = ln["insumo"]
        ml_tot = round(float(ln["ml"]) * escala_liq, 2)
        g_tot = round(float(ln["g"]) * escala_liq, 2)
        gotas_tot = round(float(ln["gotas"]) * escala_liq, 1) if ln["gotas"] > 0 else 0.0
        qtd_custo = g_tot if ins.unidade_estoque == "G" else ml_tot
        custo_pm = (
            ess_override
            if (ess_override is not None and ins.codigo.upper() == "ESSPAD")
            else ins.custo_por_mil_cent
        )
        custo_c = custo_quantidade_cent(custo_pm, qtd_custo)
        custo_item_total += custo_c
        snapshots.append(
            LoteItemInsumoSnapshot(
                insumo_id=ins.id, insumo_nome=ins.nome, tipo=ins.tipo,
                unidade_estoque=ins.unidade_estoque, diluicao_pct=float(ins.diluicao_pct),
                ordem_mistura=int(ln["ordem"]), quantidade_ml=ml_tot, quantidade_g=g_tot,
                quantidade_gotas=gotas_tot, quantidade_un=0.0, custo_cent=custo_c,
            )
        )

    kit: KitEmbalagem | None = resolver_kit_padrao(db, vol_un, genero) if item_in.incluir_embalagem else None
    if kit is not None:
        ins_map = {i.id: i for i in db.execute(select(Insumo)).scalars()}
        for idx, ki in enumerate(kit.itens, start=1):
            ins_k = ins_map.get(ki.insumo_id)
            if not ins_k:
                continue
            un_tot = round(float(ki.quantidade) * qtd, 2)
            custo_k = custo_quantidade_cent(ins_k.custo_por_mil_cent, un_tot)
            custo_item_total += custo_k
            ue = ins_k.unidade_estoque.upper()
            snapshots.append(
                LoteItemInsumoSnapshot(
                    insumo_id=ins_k.id, insumo_nome=ins_k.nome, tipo=ins_k.tipo,
                    unidade_estoque=ins_k.unidade_estoque, diluicao_pct=100.0,
                    ordem_mistura=80 + idx,
                    quantidade_ml=un_tot if ue == "ML" else 0.0,
                    quantidade_g=un_tot if ue == "G" else 0.0,
                    quantidade_gotas=0.0,
                    quantidade_un=un_tot if ue == "UN" else 0.0,
                    custo_cent=custo_k,
                )
            )

    meta = {
        "produto_id": prod.id if prod else None, "fragrancia_nome": fragrancia,
        "produto_codigo": codigo_prod, "colecao": colecao, "inspiracao": inspiracao,
        "genero": genero, "formula_id": formula_id, "formula_versao": formula_versao,
        "kit_embalagem_id": kit.id if kit else None, "volume_unidade_ml": vol_un,
        "quantidade_unidades": qtd, "volume_total_ml": round(vol_un * qtd * fator_perda, 2),
        "custo_unit_estimado_cent": int(round(custo_item_total / qtd)),
        "custo_total_cent": custo_item_total, "dias_maceracao": dias_mac,
    }
    return meta, snapshots


def criar_lote(db: Session, dados: LoteEntrada) -> LoteProducao:
    if not dados.itens:
        raise RegraNegocioError("Adicione pelo menos uma fragrância ao lote.")
    if not (0.0 <= dados.margem_perda_pct <= 25.0):
        raise RegraNegocioError("Margem de perda deve estar entre 0% e 25%.", campo="margem_perda_pct")

    data_prod = (dados.data_producao or hoje().isoformat())[:10]
    fator_perda = 1.0 + (float(dados.margem_perda_pct) / 100.0)

    with transacao(db):
        codigo = _consumir_proximo_codigo_lote(db, data_prod)
        custo_lote_total, max_dias_mac = 0, 0
        itens_construidos: list[tuple[dict[str, Any], list[LoteItemInsumoSnapshot]]] = []
        for it_in in dados.itens:
            meta, snaps = _montar_snapshots_item(db, it_in, fator_perda)
            custo_lote_total += meta["custo_total_cent"]
            max_dias_mac = max(max_dias_mac, int(meta["dias_maceracao"]))
            itens_construidos.append((meta, snaps))

        dias_final = dados.dias_maceracao if dados.dias_maceracao is not None else max_dias_mac
        lote = LoteProducao(
            codigo=codigo, data_producao=data_prod,
            data_fim_maceracao=_calcular_data_fim_maceracao(data_prod, dias_final),
            status=StatusLote.RASCUNHO.value, margem_perda_pct=float(dados.margem_perda_pct),
            baixou_insumos=0, creditou_produtos=0, custo_total_cent=custo_lote_total,
            observacoes=(dados.observacoes or "").strip() or None,
        )
        db.add(lote)
        db.flush()

        for meta, snaps in itens_construidos:
            li = LoteItem(
                lote_id=lote.id, produto_id=meta["produto_id"], fragrancia_nome=meta["fragrancia_nome"],
                produto_codigo=meta["produto_codigo"], colecao=meta["colecao"], inspiracao=meta["inspiracao"],
                genero=meta["genero"], formula_id=meta["formula_id"], formula_versao=meta["formula_versao"],
                kit_embalagem_id=meta["kit_embalagem_id"], volume_unidade_ml=meta["volume_unidade_ml"],
                quantidade_unidades=meta["quantidade_unidades"], volume_total_ml=meta["volume_total_ml"],
                custo_unit_estimado_cent=meta["custo_unit_estimado_cent"],
            )
            db.add(li)
            db.flush()
            for s in snaps:
                s.lote_item_id = li.id
                db.add(s)
        db.flush()

    db.expire_all()
    return obter_lote_detalhado(db, lote.id)["lote"]


def listar_lotes(db: Session, q: str = "", status: str = "") -> list[dict[str, Any]]:
    stmt = select(LoteProducao).options(selectinload(LoteProducao.itens))
    if status:
        stmt = stmt.where(LoteProducao.status == status.strip().upper())
    lotes = list(db.execute(stmt.order_by(LoteProducao.data_producao.desc(), LoteProducao.id.desc())).scalars())
    termo, hoje_d = (q or "").strip().lower(), hoje()
    res: list[dict[str, Any]] = []
    for lt in lotes:
        frags = [it.fragrancia_nome for it in lt.itens]
        if termo and termo not in lt.codigo.lower() and not any(termo in f.lower() for f in frags):
            continue
        dias_rest = None
        if lt.status == StatusLote.EM_MACERACAO.value and lt.data_fim_maceracao:
            dias_rest = (date.fromisoformat(lt.data_fim_maceracao[:10]) - hoje_d).days
        res.append({
            "lote": lt,
            "total_unidades": sum(it.quantidade_unidades for it in lt.itens),
            "total_ml": round(sum(it.volume_total_ml for it in lt.itens), 1),
            "fragrancias_resumo": ", ".join(frags[:4]) + (f" (+{len(frags) - 4})" if len(frags) > 4 else ""),
            "dias_restantes": dias_rest,
        })
    return res


def itens_sugeridos_pedidos(db: Session, somente_a_produzir: bool = True) -> list[dict[str, Any]]:
    dados = obter_lista_producao(db, somente_a_produzir=somente_a_produzir)
    prods_map = {p.id: p for p in db.execute(select(Produto)).scalars()}
    sug: list[dict[str, Any]] = []
    for it in dados["itens"]:
        pid = it["produto_id"]
        prod = prods_map.get(pid) if pid else None
        if prod and "HIDRATANTE" in prod.nome.upper():
            continue
        base, vol = extrair_fragrancia_e_volume(prod.nome if prod else it["nome"])
        sug.append({
            "produto_id": pid, "codigo": it["codigo"], "nome": prod.nome if prod else it["nome"],
            "fragrancia": base, "volume_ml": vol, "genero": prod.genero if prod else "MASCULINO",
            "quantidade": int(it["quantidade_total"]),
        })
    return sug


def itens_sugeridos_estoque_baixo(db: Session, limite: int = 20) -> list[dict[str, Any]]:
    prods = list(
        db.execute(
            select(Produto)
            .where(Produto.ativo == 1, Produto.estoque <= Produto.estoque_minimo)
            .order_by(Produto.estoque.asc(), func.norm(Produto.nome))
            .limit(limite)
        ).scalars()
    )
    sug: list[dict[str, Any]] = []
    for p in prods:
        if "HIDRATANTE" in p.nome.upper():
            continue
        base, vol = extrair_fragrancia_e_volume(p.nome)
        faltam = max(1, (p.estoque_minimo - p.estoque) if p.estoque_minimo > p.estoque else 2)
        sug.append({
            "produto_id": p.id, "codigo": p.codigo, "nome": p.nome, "fragrancia": base,
            "volume_ml": vol, "genero": p.genero, "quantidade": int(faltam),
        })
    return sug
