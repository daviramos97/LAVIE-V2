"""Serviços da Matriz de Custos (BOM), Histórico de Preços e Snapshots comparáveis."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models_producao import (
    FormatoFrasco,
    FragranciaCustoEssencia,
    HistoricoPrecoCusto,
    Insumo,
    KitEmbalagem,
    KitEmbalagemItem,
    SnapshotCusto,
)
from app.services._custos_helpers import (
    custo_quantidade_cent,
    listar_insumos_ativos,
)
from app.services.custos_config import listar_formatos
from app.util.datas import agora, formatar_data
from app.util.texto import normalizar


def registrar_historico_preco(
    db: Session,
    *,
    entidade_tipo: str,
    referencia_nome: str,
    unidade: str,
    custo_anterior_mil_cent: int,
    custo_novo_mil_cent: int,
    insumo_id: int | None = None,
    motivo: str | None = None,
) -> HistoricoPrecoCusto | None:
    """Registra alteração de preço dentro da transação ativa (ignora se valor não mudou)."""
    ant = int(custo_anterior_mil_cent or 0)
    nov = int(custo_novo_mil_cent or 0)
    if ant == nov:
        return None
    var_pct = round(((nov - ant) / ant) * 100.0, 1) if ant > 0 else None
    reg = HistoricoPrecoCusto(
        entidade_tipo=entidade_tipo,
        insumo_id=insumo_id,
        referencia_nome=referencia_nome,
        unidade=unidade.upper(),
        custo_anterior_mil_cent=ant,
        custo_novo_mil_cent=nov,
        variacao_pct=var_pct,
        motivo=(motivo or "").strip() or None,
        criado_em=agora(),
    )
    db.add(reg)
    return reg


def listar_historico_precos(
    db: Session,
    *,
    insumo_id: int | None = None,
    entidade_tipo: str = "",
    limite: int = 120,
) -> list[HistoricoPrecoCusto]:
    stmt = select(HistoricoPrecoCusto)
    if insumo_id is not None:
        stmt = stmt.where(HistoricoPrecoCusto.insumo_id == insumo_id)
    if entidade_tipo in ("INSUMO", "ESSENCIA"):
        stmt = stmt.where(HistoricoPrecoCusto.entidade_tipo == entidade_tipo)
    stmt = stmt.order_by(desc(HistoricoPrecoCusto.criado_em), desc(HistoricoPrecoCusto.id)).limit(limite)
    return list(db.execute(stmt).scalars())


def _ref_preco_insumo(ins: Insumo) -> tuple[int, int]:
    """Retorna (qtd_referencia, valor_ref_cent) amigável para exibir e editar o preço."""
    if ins.unidade_estoque == "ML" and ins.tipo == "SOLVENTE":
        ref = 1000
    elif ins.unidade_estoque in ("ML", "G"):
        ref = 100
    else:
        ref = 1
    cent = int(round((ins.custo_por_mil_cent * ref) / 1000.0))
    return ref, cent


def _kits_alvo_para_escopo(fmt: FormatoFrasco, escopo: str) -> list[int]:
    esc = (escopo or "TODOS").upper()
    ids: list[int] = []
    if esc in ("TODOS", "MASCULINO") and fmt.kit_masculino_id:
        ids.append(fmt.kit_masculino_id)
    if esc in ("TODOS", "FEMININO") and fmt.kit_feminino_id and fmt.kit_feminino_id not in ids:
        ids.append(fmt.kit_feminino_id)
    return ids


def _set_qtd_no_kit(db: Session, kit_id: int, insumo_id: int, qtd: float) -> None:
    existente = db.execute(
        select(KitEmbalagemItem).where(
            KitEmbalagemItem.kit_id == kit_id, KitEmbalagemItem.insumo_id == insumo_id
        )
    ).scalar_one_or_none()
    if qtd <= 0:
        if existente is not None:
            db.delete(existente)
    else:
        val = round(float(qtd), 4)
        if existente is not None:
            existente.quantidade = val
        else:
            max_ord = db.execute(
                select(func.coalesce(func.max(KitEmbalagemItem.ordem), 0)).where(KitEmbalagemItem.kit_id == kit_id)
            ).scalar_one()
            db.add(KitEmbalagemItem(kit_id=kit_id, insumo_id=insumo_id, quantidade=val, ordem=int(max_ord) + 10))


def atualizar_celula_matriz(db: Session, insumo_id: int, formato_id: int, quantidade: float) -> None:
    ins = db.get(Insumo, insumo_id)
    fmt = db.get(FormatoFrasco, formato_id)
    if ins is None or fmt is None:
        raise NaoEncontradoError("Item ou tamanho não encontrado.")
    kits_ids = _kits_alvo_para_escopo(fmt, ins.escopo_genero)
    with transacao(db):
        for kid in kits_ids:
            _set_qtd_no_kit(db, kid, insumo_id, quantidade)
        db.flush()


def aplicar_item_todos_formatos(db: Session, insumo_id: int, quantidade: float) -> int:
    ins = db.get(Insumo, insumo_id)
    if ins is None:
        raise NaoEncontradoError("Item não encontrado.")
    formatos = listar_formatos(db, apenas_ativos=True)
    with transacao(db):
        for fmt in formatos:
            for kid in _kits_alvo_para_escopo(fmt, ins.escopo_genero):
                _set_qtd_no_kit(db, kid, insumo_id, quantidade)
        db.flush()
    return len(formatos)


def atualizar_escopo_insumo(db: Session, insumo_id: int, escopo_genero: str) -> Insumo:
    esc = (escopo_genero or "TODOS").strip().upper()
    if esc not in ("TODOS", "MASCULINO", "FEMININO"):
        raise RegraNegocioError("Escopo inválido.")
    with transacao(db):
        ins = db.get(Insumo, insumo_id)
        if ins is None:
            raise NaoEncontradoError("Item não encontrado.")
        ins.escopo_genero = esc
        ins.atualizado_em = agora()
        db.flush()
    db.expire_all()
    return db.get(Insumo, insumo_id)  # type: ignore[return-value]


def _qtd_liquido_formato(fmt: FormatoFrasco, ins: Insumo) -> float:
    cod = ins.codigo.upper()
    if cod == "ALC96" or ins.tipo == "SOLVENTE":
        return max(0.0, round(fmt.volume_ml - (fmt.essencia_ml + fmt.propileno_ml + fmt.agua_ml + fmt.enhancers_ml), 3))
    if cod == "ESSPAD" or ins.tipo == "ESSENCIA":
        return float(fmt.essencia_ml)
    if cod == "PROP" or "PROPIL" in ins.nome.upper():
        return float(fmt.propileno_ml)
    if cod == "AGUA" or "AGUA" in normalizar(ins.nome).upper():
        return float(fmt.agua_ml)
    return 0.0


def montar_matriz_bom(db: Session, *, genero: str = "MASCULINO", q: str = "") -> dict[str, Any]:
    """Monta a tabela Itens x Tamanhos (Opção A) com custos e histórico."""
    gen = (genero or "MASCULINO").upper()
    formatos = listar_formatos(db, apenas_ativos=True)
    ins_todos = listar_insumos_ativos(db)
    kits_map = {
        k.id: k
        for k in db.execute(select(KitEmbalagem).options(selectinload(KitEmbalagem.itens))).scalars()
    }
    hist_counts = dict(
        db.execute(
            select(HistoricoPrecoCusto.insumo_id, func.count(HistoricoPrecoCusto.id))
            .where(HistoricoPrecoCusto.insumo_id.is_not(None))
            .group_by(HistoricoPrecoCusto.insumo_id)
        ).all()
    )
    estruturais = {"ALC96", "PROP", "AGUA", "ESSPAD"}
    norm_q = normalizar(q)

    def _passa(ins: Insumo) -> bool:
        return not norm_q or norm_q in normalizar(f"{ins.nome} {ins.codigo}")

    totais = {f.id: {"liquido_cent": 0, "emb_cent": 0, "total_cent": 0} for f in formatos}
    linhas_base: list[dict[str, Any]] = []
    for ins in ins_todos:
        if ins.tipo not in ("SOLVENTE", "ADITIVO_BASE", "ESSENCIA"):
            continue
        ref_qtd, ref_cent = _ref_preco_insumo(ins)
        celulas: dict[int, dict[str, Any]] = {}
        for f in formatos:
            qtd = _qtd_liquido_formato(f, ins)
            c = custo_quantidade_cent(ins.custo_por_mil_cent, qtd)
            celulas[f.id] = {"qtd": qtd, "custo_cent": c}
            totais[f.id]["liquido_cent"] += c
        if _passa(ins):
            linhas_base.append({
                "ins": ins, "ref_qtd": ref_qtd, "ref_cent": ref_cent,
                "celulas": celulas, "qtd_hist": int(hist_counts.get(ins.id, 0)),
                "pode_excluir": ins.codigo.upper() not in estruturais,
            })

    # Linha média de químicos aromáticos (para bater ao centavo com os cards de Formatos)
    linha_enhancers: dict[str, Any] | None = None
    if any((f.enhancers_ml or 0) > 0 for f in formatos):
        from app.services.custos_producao import _custo_medio_enhancer_por_mil

        enh_pm = _custo_medio_enhancer_por_mil(ins_todos)
        cel_enh: dict[int, dict[str, Any]] = {}
        for f in formatos:
            q_enh = float(f.enhancers_ml or 0.0)
            c_enh = custo_quantidade_cent(enh_pm, q_enh)
            cel_enh[f.id] = {"qtd": q_enh, "custo_cent": c_enh}
            totais[f.id]["liquido_cent"] += c_enh
        if not norm_q or norm_q in normalizar("quimicos aromaticos enhancers media"):
            linha_enhancers = {"ref_qtd": 100, "ref_cent": int(round(enh_pm * 100 / 1000.0)), "celulas": cel_enh}

    embs = sorted(
        [i for i in ins_todos if i.tipo == "EMBALAGEM"],
        key=lambda i: (0 if i.subgrupo == "FRASCO" else 1, normalizar(i.nome)),
    )
    linhas_emb: list[dict[str, Any]] = []
    for ins in embs:
        ref_qtd, ref_cent = _ref_preco_insumo(ins)
        esc = (ins.escopo_genero or "TODOS").upper()
        entra_no_genero = esc in ("TODOS", gen)
        celulas = {}
        for f in formatos:
            kid_ref = (
                f.kit_feminino_id if (esc == "FEMININO" or (esc == "TODOS" and gen == "FEMININO"))
                else f.kit_masculino_id
            ) or f.kit_masculino_id or f.kit_feminino_id
            kit = kits_map.get(kid_ref) if kid_ref else None
            qtd = 0.0
            if kit:
                ki = next((x for x in kit.itens if x.insumo_id == ins.id), None)
                if ki:
                    qtd = float(ki.quantidade)
            c = custo_quantidade_cent(ins.custo_por_mil_cent, qtd) if qtd > 0 else 0
            celulas[f.id] = {"qtd": qtd, "custo_cent": c}
            if entra_no_genero:
                totais[f.id]["emb_cent"] += c
        if _passa(ins):
            linhas_emb.append({
                "ins": ins, "ref_qtd": ref_qtd, "ref_cent": ref_cent,
                "celulas": celulas, "qtd_hist": int(hist_counts.get(ins.id, 0)),
                "entra_no_genero": entra_no_genero,
                "pode_excluir": True,
            })

    for f in formatos:
        totais[f.id]["total_cent"] = totais[f.id]["liquido_cent"] + totais[f.id]["emb_cent"]

    return {
        "genero": gen,
        "formatos": formatos,
        "linhas_base": linhas_base,
        "linha_enhancers": linha_enhancers,
        "linhas_emb": linhas_emb,
        "totais": totais,
    }


# ==================== SNAPSHOTS ("FOTOS" DE CUSTO) ====================

def _gerar_payload_atual(db: Session) -> dict[str, Any]:
    from app.services.custos_producao import calcular_painel_formatos

    p_m = calcular_painel_formatos(db, genero="MASCULINO")
    p_f = calcular_painel_formatos(db, genero="FEMININO")
    formatos_snap = []
    for gen, painel in (("MASCULINO", p_m), ("FEMININO", p_f)):
        for c in painel["cards"]:
            formatos_snap.append({
                "chave": f"{c['formato'].codigo}_{gen[0]}",
                "nome": f"{c['formato'].nome} ({'Masc' if gen == 'MASCULINO' else 'Fem'})",
                "custo_total_cent": c["comp"]["custo_total_cent"],
                "custo_liquido_cent": c["comp"]["custo_liquido_cent"],
                "custo_emb_cent": c["comp"]["custo_frasco_cent"] + c["comp"]["custo_embalagem_cent"],
                "preco_cent": c["formato"].preco_venda_cent,
            })
    ins_snap = {
        i.codigo: {"nome": i.nome, "unidade": i.unidade_estoque, "custo_mil_cent": i.custo_por_mil_cent}
        for i in listar_insumos_ativos(db)
        if i.tipo in ("SOLVENTE", "ADITIVO_BASE", "ESSENCIA", "EMBALAGEM")
    }
    ess_snap = {
        e.fragrancia_nome.upper(): e.custo_por_mil_cent
        for e in db.execute(select(FragranciaCustoEssencia)).scalars()
    }
    return {"formatos": formatos_snap, "insumos": ins_snap, "essencias": ess_snap}


def criar_snapshot_custo(db: Session, titulo: str = "", observacao: str = "") -> SnapshotCusto:
    t = (titulo or "").strip() or f"Foto {formatar_data(agora()[:10])}"
    payload = _gerar_payload_atual(db)
    with transacao(db):
        snap = SnapshotCusto(
            titulo=t,
            observacao=(observacao or "").strip() or None,
            payload_json=json.dumps(payload, ensure_ascii=False),
            criado_em=agora(),
        )
        db.add(snap)
        db.flush()
        sid = snap.id
    db.expire_all()
    return db.get(SnapshotCusto, sid)  # type: ignore[return-value]


def listar_snapshots(db: Session) -> list[SnapshotCusto]:
    return list(db.execute(select(SnapshotCusto).order_by(desc(SnapshotCusto.criado_em), desc(SnapshotCusto.id))).scalars())


def excluir_snapshot(db: Session, snapshot_id: int) -> None:
    with transacao(db):
        snap = db.get(SnapshotCusto, snapshot_id)
        if snap is None:
            raise NaoEncontradoError("Foto de custo não encontrada.")
        db.delete(snap)
        db.flush()


def comparar_snapshots(db: Session, snap_a_id: int, snap_b_id: int | None = None) -> dict[str, Any]:
    snap_a = db.get(SnapshotCusto, snap_a_id)
    if snap_a is None:
        raise NaoEncontradoError("Foto de referência não encontrada.")
    pa = json.loads(snap_a.payload_json)
    if snap_b_id:
        snap_b = db.get(SnapshotCusto, snap_b_id)
        if snap_b is None:
            raise NaoEncontradoError("Foto de comparação não encontrada.")
        pb = json.loads(snap_b.payload_json)
        rotulo_b = snap_b.titulo
    else:
        pb = _gerar_payload_atual(db)
        rotulo_b = "Atual (hoje)"

    map_fa = {x["chave"]: x for x in pa.get("formatos", [])}
    map_fb = {x["chave"]: x for x in pb.get("formatos", [])}
    dif_formatos = []
    for ch in dict.fromkeys([*map_fb.keys(), *map_fa.keys()]):
        a, b = map_fa.get(ch), map_fb.get(ch)
        va = a["custo_total_cent"] if a else 0
        vb = b["custo_total_cent"] if b else 0
        delta = vb - va
        pct = round((delta / va) * 100.0, 1) if va > 0 else None
        dif_formatos.append({
            "nome": (b or a)["nome"], "antes_cent": va, "depois_cent": vb,
            "delta_cent": delta, "delta_pct": pct,
        })

    ins_a, ins_b = pa.get("insumos", {}), pb.get("insumos", {})
    dif_itens = []
    for cod in set(ins_a) | set(ins_b):
        ia, ib = ins_a.get(cod), ins_b.get(cod)
        va = ia["custo_mil_cent"] if ia else 0
        vb = ib["custo_mil_cent"] if ib else 0
        if va == vb:
            continue
        ref = 1000 if (ib or ia)["unidade"] == "ML" and cod == "ALC96" else (100 if (ib or ia)["unidade"] in ("ML", "G") else 1)
        ca, cb = int(round(va * ref / 1000)), int(round(vb * ref / 1000))
        pct = round(((vb - va) / va) * 100.0, 1) if va > 0 else None
        dif_itens.append({
            "nome": (ib or ia)["nome"], "ref_txt": f"{ref} {(ib or ia)['unidade'].lower()}",
            "antes_cent": ca, "depois_cent": cb, "delta_cent": cb - ca, "delta_pct": pct,
        })
    dif_itens.sort(key=lambda x: -abs(x["delta_cent"]))

    return {"rotulo_a": snap_a.titulo, "data_a": snap_a.criado_em, "rotulo_b": rotulo_b, "dif_formatos": dif_formatos, "dif_itens": dif_itens}
