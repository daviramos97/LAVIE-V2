"""Engenharia de Custos & Rentabilidade V2 — 100% dinâmica (N tamanhos, N canais, N fragrâncias)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.models import Produto
from app.models_producao import (
    CanalVendaCusto,
    FormatoFrasco,
    Formula,
    Insumo,
    KitEmbalagem,
)
from app.services._custos_helpers import calcular_custo_liquido_formula, mapa_formulas_ativas
from app.services.custos_config import (
    custo_quantidade_cent,
    extrair_fragrancia_e_volume,
    listar_canais,
    listar_formatos,
    mapa_custos_essencia,
)
from app.util.datas import agora
from app.util.texto import normalizar


def _custo_medio_enhancer_por_mil(ins_lista: list[Insumo]) -> int:
    """Referência genérica de custo de químicos aromáticos ativos (sem amarrar a nenhum item)."""
    ativos = [
        i.custo_por_mil_cent
        for i in ins_lista
        if i.ativo and i.tipo in ("QUIMICO_AROMATICO", "OLEO_ESSENCIAL") and i.custo_por_mil_cent > 0
    ]
    if not ativos:
        return 40000
    return int(round(sum(ativos) / len(ativos)))


def _resolver_insumos_base(ins_lista: list[Insumo]) -> dict[str, Insumo | None]:
    por_cod = {i.codigo.upper(): i for i in ins_lista if i.ativo}
    ativos = [i for i in ins_lista if i.ativo]
    return {
        "solvente": por_cod.get("ALC96") or next((i for i in ativos if i.tipo == "SOLVENTE"), None),
        "propileno": por_cod.get("PROP") or next((i for i in ativos if "PROPIL" in i.nome.upper()), None),
        "agua": por_cod.get("AGUA") or next((i for i in ativos if "AGUA" in normalizar(i.nome).upper()), None),
        "essencia": por_cod.get("ESSPAD") or next((i for i in ativos if i.tipo == "ESSENCIA"), None),
    }


def _margem_no_canal(preco_cent: int, custo_cent: int, canal: CanalVendaCusto) -> dict[str, Any]:
    taxa_cent = int(round(preco_cent * (canal.taxa_pct / 100.0)))
    com_cent = int(round(preco_cent * (canal.comissao_pct / 100.0)))
    fixa_cent = int(canal.taxa_fixa_cent or 0)
    deducoes_cent = taxa_cent + com_cent + fixa_cent
    lucro_cent = preco_cent - custo_cent - deducoes_cent
    margem_pct = round((lucro_cent / preco_cent) * 100.0, 1) if preco_cent > 0 else 0.0
    if margem_pct >= 30.0:
        saude = "success"
    elif margem_pct >= 15.0:
        saude = "warning"
    else:
        saude = "danger"
    return {
        "canal_id": canal.id,
        "canal_nome": canal.nome,
        "cor": canal.cor,
        "taxa_pct": canal.taxa_pct,
        "comissao_pct": canal.comissao_pct,
        "taxa_fixa_cent": fixa_cent,
        "deducoes_cent": deducoes_cent,
        "lucro_cent": lucro_cent,
        "margem_pct": margem_pct,
        "saude": saude,
    }


def _custo_kit_detalhado(
    kit: KitEmbalagem | None, ins_por_id: dict[int, Insumo]
) -> tuple[int, int, list[dict[str, Any]]]:
    custo_frasco = 0
    custo_emb = 0
    itens: list[dict[str, Any]] = []
    if kit is None:
        return 0, 0, itens
    for ki in kit.itens:
        ins = ins_por_id.get(ki.insumo_id)
        if not ins:
            continue
        c = custo_quantidade_cent(ins.custo_por_mil_cent, ki.quantidade)
        if ins.subgrupo == "FRASCO":
            custo_frasco += c
        else:
            custo_emb += c
        itens.append({
            "insumo_id": ins.id,
            "codigo": ins.codigo,
            "nome": ins.nome,
            "subgrupo": ins.subgrupo,
            "unidade": ins.unidade_estoque,
            "quantidade": float(ki.quantidade),
            "custo_cent": c,
        })
    return custo_frasco, custo_emb, itens


def calcular_custo_unitario_formato(
    fmt: FormatoFrasco,
    *,
    genero: str,
    base_ins: dict[str, Insumo | None],
    enh_por_mil: int,
    kits_por_id: dict[int, KitEmbalagem],
    ins_por_id: dict[int, Insumo],
    essencia_por_mil_override: int | None = None,
    formula: Formula | None = None,
) -> dict[str, Any]:
    """Calcula a composição completa de custo de 1 formato (suporta essência e fórmula ativa)."""
    gen = (genero or "MASCULINO").upper()
    kit_id = fmt.kit_feminino_id if gen == "FEMININO" else fmt.kit_masculino_id
    if not kit_id:
        kit_id = fmt.kit_masculino_id or fmt.kit_feminino_id
    kit = kits_por_id.get(kit_id) if kit_id else None

    if formula is not None:
        liq = calcular_custo_liquido_formula(
            formula, fmt.volume_ml, ins_por_id, base_ins, essencia_por_mil_override=essencia_por_mil_override
        )
        alcool_ml, ess_ml, prop_ml, agua_ml, enh_ml = liq["alc_ml"], liq["ess_ml"], liq["prop_ml"], liq["agua_ml"], liq["enh_ml"]
        c_ess, c_alc, c_prop, c_agua, c_enh = liq["c_ess"], liq["c_alc"], liq["c_prop"], liq["c_agua"], liq["c_enh"]
        c_base_outros, c_liquido = liq["c_base_outros"], liq["c_liquido"]
        ins_alc, ins_prop, ins_agua = liq["ins_alc"], liq["ins_prop"], liq["ins_agua"]
        lbl_enh = "Químicos aromáticos (fórmula)"
    else:
        ess_ml, prop_ml, agua_ml, enh_ml = fmt.essencia_ml, fmt.propileno_ml, fmt.agua_ml, fmt.enhancers_ml
        alcool_ml = max(0.0, fmt.volume_ml - (ess_ml + prop_ml + agua_ml + enh_ml))
        ins_alc, ins_prop, ins_agua, ins_ess = base_ins["solvente"], base_ins["propileno"], base_ins["agua"], base_ins["essencia"]
        ess_pm = essencia_por_mil_override if essencia_por_mil_override is not None else (ins_ess.custo_por_mil_cent if ins_ess else 280000)
        c_ess = custo_quantidade_cent(ess_pm, ess_ml)
        c_alc = custo_quantidade_cent(ins_alc.custo_por_mil_cent, alcool_ml) if ins_alc else 0
        c_prop = custo_quantidade_cent(ins_prop.custo_por_mil_cent, prop_ml) if ins_prop else 0
        c_agua = custo_quantidade_cent(ins_agua.custo_por_mil_cent, agua_ml) if ins_agua else 0
        c_enh = custo_quantidade_cent(enh_por_mil, enh_ml)
        c_base_outros = c_alc + c_prop + c_agua + c_enh
        c_liquido = c_ess + c_base_outros
        lbl_enh = "Químicos aromáticos (média)"

    c_frasco, c_emb, itens_kit = _custo_kit_detalhado(kit, ins_por_id)
    total = c_liquido + c_frasco + c_emb
    denom = max(1, total)

    return {
        "kit_id": kit.id if kit else None,
        "kit_nome": kit.nome if kit else "Sem kit vinculado",
        "alcool_ml": round(alcool_ml, 2),
        "custo_essencia_cent": c_ess,
        "custo_enhancers_cent": c_enh,
        "custo_base_outros_cent": c_base_outros,
        "custo_liquido_cent": c_liquido,
        "custo_frasco_cent": c_frasco,
        "custo_embalagem_cent": c_emb,
        "custo_total_cent": total,
        "pct_essencia": round((c_ess / denom) * 100.0, 1),
        "pct_base_outros": round((c_base_outros / denom) * 100.0, 1),
        "pct_frasco": round((c_frasco / denom) * 100.0, 1),
        "pct_embalagem": round((c_emb / denom) * 100.0, 1),
        "linhas_liquido": [
            {"nome": "Essência (referência)", "qtd": round(ess_ml, 2), "un": "ml", "custo_cent": c_ess},
            {"nome": ins_alc.nome if ins_alc else "Solvente", "qtd": round(alcool_ml, 2), "un": "ml", "custo_cent": c_alc},
            {"nome": lbl_enh, "qtd": round(enh_ml, 2), "un": "ml", "custo_cent": c_enh},
            {"nome": ins_prop.nome if ins_prop else "Propilenoglicol", "qtd": round(prop_ml, 2), "un": "ml", "custo_cent": c_prop},
            {"nome": ins_agua.nome if ins_agua else "Água Deionizada", "qtd": round(agua_ml, 2), "un": "ml", "custo_cent": c_agua},
        ],
        "itens_kit": itens_kit,
    }


def calcular_painel_formatos(
    db: Session,
    *,
    genero: str = "MASCULINO",
    canal_id: int | None = None,
    incluir_inativos: bool = False,
) -> dict[str, Any]:
    """Monta os cards executivos para TODOS os tamanhos e canais cadastrados."""
    formatos = listar_formatos(db, apenas_ativos=not incluir_inativos)
    canais = listar_canais(db, apenas_ativos=True)
    ins_lista = list(db.execute(select(Insumo)).scalars())
    ins_por_id = {i.id: i for i in ins_lista}
    kits_por_id = {
        k.id: k
        for k in db.execute(select(KitEmbalagem).options(selectinload(KitEmbalagem.itens))).scalars()
    }
    base_ins = _resolver_insumos_base(ins_lista)
    enh_pm = _custo_medio_enhancer_por_mil(ins_lista)

    canal_foco = next((c for c in canais if c.id == canal_id), None) or (canais[0] if canais else None)
    cards: list[dict[str, Any]] = []
    for fmt in formatos:
        comp = calcular_custo_unitario_formato(
            fmt, genero=genero, base_ins=base_ins, enh_por_mil=enh_pm,
            kits_por_id=kits_por_id, ins_por_id=ins_por_id,
        )
        margens = [_margem_no_canal(fmt.preco_venda_cent, comp["custo_total_cent"], c) for c in canais]
        foco = next((m for m in margens if canal_foco and m["canal_id"] == canal_foco.id), None) or (margens[0] if margens else None)
        cards.append({
            "formato": fmt,
            "comp": comp,
            "margens": margens,
            "foco": foco,
        })

    return {
        "genero": genero.upper(),
        "cards": cards,
        "canais": canais,
        "canal_foco": canal_foco,
        "essencia_padrao_por_mil": base_ins["essencia"].custo_por_mil_cent if base_ins["essencia"] else 280000,
    }


def calcular_rentabilidade_fragrancias(
    db: Session,
    *,
    formato_id: int | None = None,
    canal_id: int | None = None,
    q: str = "",
    colecao: str = "",
    ordenar: str = "nome",
) -> dict[str, Any]:
    """Calcula custo real e margem de cada fragrância com seu próprio custo de essência."""
    formatos = listar_formatos(db, apenas_ativos=True)
    canais = listar_canais(db, apenas_ativos=True)
    fmt = next((f for f in formatos if f.id == formato_id), None) or next(
        (f for f in formatos if abs(f.volume_ml - 50.0) < 0.5), (formatos[0] if formatos else None)
    )
    canal = next((c for c in canais if c.id == canal_id), None) or (canais[0] if canais else None)

    ins_lista = list(db.execute(select(Insumo)).scalars())
    ins_por_id = {i.id: i for i in ins_lista}
    kits_por_id = {
        k.id: k
        for k in db.execute(select(KitEmbalagem).options(selectinload(KitEmbalagem.itens))).scalars()
    }
    base_ins = _resolver_insumos_base(ins_lista)
    enh_pm = _custo_medio_enhancer_por_mil(ins_lista)
    ess_padrao_pm = base_ins["essencia"].custo_por_mil_cent if base_ins["essencia"] else 280000
    ess_map = mapa_custos_essencia(db)
    formulas_ativas = mapa_formulas_ativas(db)

    prods = list(db.execute(select(Produto).where(Produto.ativo == 1).order_by(func.norm(Produto.nome))).scalars())
    agrupado: dict[str, dict[str, Any]] = {}
    for p in prods:
        if "HIDRATANTE" in p.nome.upper():
            continue
        base, vol = extrair_fragrancia_e_volume(p.nome)
        ent = agrupado.get(base)
        if ent is None:
            ent = {"fragrancia": base, "colecao": p.colecao or "", "genero": p.genero, "inspiracao": p.inspiracao or "", "preco_prod": None, "custo_prod": None}
            agrupado[base] = ent
        if fmt and abs(vol - fmt.volume_ml) < 0.5:
            ent["preco_prod"] = p.preco_cent
            ent["custo_prod"] = p.custo_cent

    norm_q = normalizar(q)
    col_f = colecao.strip().upper()
    linhas: list[dict[str, Any]] = []
    if fmt and canal:
        for base, ent in agrupado.items():
            if col_f and (ent["colecao"] or "").upper() != col_f:
                continue
            if norm_q and norm_q not in normalizar(f"{base} {ent['inspiracao']} {ent['colecao']}"):
                continue
            reg_ess = ess_map.get(base)
            ess_pm = reg_ess.custo_por_mil_cent if reg_ess else ess_padrao_pm
            comp = calcular_custo_unitario_formato(
                fmt, genero=ent["genero"], base_ins=base_ins, enh_por_mil=enh_pm,
                kits_por_id=kits_por_id, ins_por_id=ins_por_id,
                essencia_por_mil_override=ess_pm,
                formula=formulas_ativas.get(base),
            )
            preco = ent["preco_prod"] if ent["preco_prod"] is not None else fmt.preco_venda_cent
            margem = _margem_no_canal(preco, comp["custo_total_cent"], canal)
            linhas.append({
                "fragrancia": base,
                "colecao": ent["colecao"],
                "genero": ent["genero"],
                "inspiracao": ent["inspiracao"],
                "tem_formula": base in formulas_ativas,
                "ess_personalizada": reg_ess is not None,
                "ess_por_10ml_cent": int(round(ess_pm / 100.0)),
                "ess_por_mil_cent": ess_pm,
                "custo_essencia_cent": comp["custo_essencia_cent"],
                "custo_total_cent": comp["custo_total_cent"],
                "custo_erp_cent": ent["custo_prod"],
                "preco_cent": preco,
                "lucro_cent": margem["lucro_cent"],
                "margem_pct": margem["margem_pct"],
                "saude": margem["saude"],
            })

    chaves_ord = {
        "margem_asc": lambda x: (x["margem_pct"], x["fragrancia"]),
        "margem_desc": lambda x: (-x["margem_pct"], x["fragrancia"]),
        "custo_desc": lambda x: (-x["custo_total_cent"], x["fragrancia"]),
        "custo_asc": lambda x: (x["custo_total_cent"], x["fragrancia"]),
        "nome": lambda x: x["fragrancia"],
    }
    linhas.sort(key=chaves_ord.get(ordenar, chaves_ord["nome"]))
    colecoes = sorted({e["colecao"] for e in agrupado.values() if e["colecao"]})
    media_margem = round(sum(x["margem_pct"] for x in linhas) / len(linhas), 1) if linhas else 0.0
    qtd_custom = sum(1 for x in linhas if x["ess_personalizada"])
    qtd_alerta = sum(1 for x in linhas if x["margem_pct"] < 15.0)

    return {
        "formatos": formatos,
        "canais": canais,
        "formato_sel": fmt,
        "canal_sel": canal,
        "linhas": linhas,
        "colecoes": colecoes,
        "media_margem_pct": media_margem,
        "qtd_custom": qtd_custom,
        "qtd_alerta": qtd_alerta,
        "essencia_padrao_10ml_cent": int(round(ess_padrao_pm / 100.0)),
    }


def sincronizar_custos_produtos(
    db: Session,
    *,
    formato_id: int | None = None,
    usar_essencia_individual: bool = True,
) -> int:
    """Atualiza produtos.custo_cent com o custo real (sem alterar venda_itens antigos)."""
    formatos = listar_formatos(db, apenas_ativos=True)
    if formato_id is not None:
        formatos = [f for f in formatos if f.id == formato_id]
    if not formatos:
        return 0
    ins_lista = list(db.execute(select(Insumo)).scalars())
    ins_por_id = {i.id: i for i in ins_lista}
    kits_por_id = {
        k.id: k
        for k in db.execute(select(KitEmbalagem).options(selectinload(KitEmbalagem.itens))).scalars()
    }
    base_ins = _resolver_insumos_base(ins_lista)
    enh_pm = _custo_medio_enhancer_por_mil(ins_lista)
    ess_map = mapa_custos_essencia(db) if usar_essencia_individual else {}
    formulas_ativas = mapa_formulas_ativas(db)

    atualizados = 0
    momento = agora()
    with transacao(db):
        prods = list(db.execute(select(Produto).where(Produto.ativo == 1)).scalars())
        for p in prods:
            if "HIDRATANTE" in p.nome.upper():
                continue
            base, vol = extrair_fragrancia_e_volume(p.nome)
            fmt = next((f for f in formatos if abs(f.volume_ml - vol) < 0.5), None)
            if fmt is None:
                continue
            reg_ess = ess_map.get(base)
            comp = calcular_custo_unitario_formato(
                fmt, genero=p.genero, base_ins=base_ins, enh_por_mil=enh_pm,
                kits_por_id=kits_por_id, ins_por_id=ins_por_id,
                essencia_por_mil_override=(reg_ess.custo_por_mil_cent if reg_ess else None),
                formula=formulas_ativas.get(base),
            )
            novo = int(comp["custo_total_cent"])
            if p.custo_cent != novo:
                p.custo_cent = novo
                p.atualizado_em = momento
                atualizados += 1
        db.flush()
    db.expire_all()
    return atualizados
