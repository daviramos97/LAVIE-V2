"""Ciclo de vida de Lotes (maceração, conclusão, estorno, consolidação e status de pedidos)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.enums import MotivoEstoque, MotivoMovInsumo, StatusLote, StatusProducaoPedido, StatusVenda
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import MovimentoEstoque, Produto, Venda
from app.models_producao import Insumo, LoteItem, LoteProducao, MovimentoInsumo
from app.services.estoque_ambar import movimentar_ambar
from app.util.datas import agora, hoje


def consolidar_insumos_lote(db: Session, lote: LoteProducao) -> dict[str, list[dict[str, Any]]]:
    """Agrega todos os insumos (líquidos e embalagens) do lote e cruza com saldo da bancada."""
    ins_map = {i.id: i for i in db.execute(select(Insumo)).scalars()}
    agg: dict[tuple[int | None, str], dict[str, Any]] = {}

    for item in lote.itens:
        for s in item.snapshots:
            chave = (s.insumo_id, s.insumo_nome)
            ent = agg.get(chave)
            if ent is None:
                ins = ins_map.get(s.insumo_id) if s.insumo_id else None
                ent = {
                    "insumo_id": s.insumo_id,
                    "nome": s.insumo_nome,
                    "tipo": s.tipo,
                    "unidade": s.unidade_estoque,
                    "ordem": s.ordem_mistura,
                    "ml": 0.0,
                    "g": 0.0,
                    "gotas": 0.0,
                    "un": 0.0,
                    "custo_cent": 0,
                    "saldo_atual": float(ins.estoque_atual) if ins else 0.0,
                }
                agg[chave] = ent
            ent["ml"] = round(ent["ml"] + s.quantidade_ml, 2)
            ent["g"] = round(ent["g"] + s.quantidade_g, 2)
            ent["gotas"] = round(ent["gotas"] + s.quantidade_gotas, 1)
            ent["un"] = round(ent["un"] + s.quantidade_un, 2)
            ent["custo_cent"] += int(s.custo_cent)

    liquidos, embalagens = [], []
    for ent in sorted(agg.values(), key=lambda x: (x["ordem"], x["nome"])):
        necessario = ent["un"] if ent["unidade"] == "UN" else (ent["g"] if ent["unidade"] == "G" else ent["ml"])
        ent["necessario"] = round(necessario, 2)
        ent["suficiente"] = ent["saldo_atual"] + 1e-6 >= necessario
        ent["faltante"] = round(max(0.0, necessario - ent["saldo_atual"]), 2)
        if ent["tipo"] == "EMBALAGEM":
            embalagens.append(ent)
        else:
            liquidos.append(ent)
    return {"liquidos": liquidos, "embalagens": embalagens}


def obter_lote_detalhado(db: Session, lote_id: int) -> dict[str, Any]:
    lote = db.execute(
        select(LoteProducao)
        .options(selectinload(LoteProducao.itens).selectinload(LoteItem.snapshots))
        .where(LoteProducao.id == lote_id)
    ).scalar_one_or_none()
    if lote is None:
        raise NaoEncontradoError("Lote de produção não encontrado.")
    consolidado = consolidar_insumos_lote(db, lote)
    total_unidades = sum(it.quantidade_unidades for it in lote.itens)
    total_ml = round(sum(it.volume_total_ml for it in lote.itens), 1)
    dias_restantes = None
    if lote.status == StatusLote.EM_MACERACAO.value and lote.data_fim_maceracao:
        dias_restantes = (date.fromisoformat(lote.data_fim_maceracao[:10]) - hoje()).days
    return {
        "lote": lote,
        "consolidado": consolidado,
        "total_unidades": total_unidades,
        "total_ml": total_ml,
        "dias_restantes": dias_restantes,
    }


def _baixar_insumos_do_lote(db: Session, lote: LoteProducao, *, incluir_embalagens: bool = True) -> None:
    if lote.baixou_insumos:
        return
    cons = consolidar_insumos_lote(db, lote)
    grupos = (cons["liquidos"], cons["embalagens"]) if incluir_embalagens else (cons["liquidos"],)
    for grupo in grupos:
        for ent in grupo:
            if ent["insumo_id"] and ent["necessario"] > 0:
                db.add(
                    MovimentoInsumo(
                        insumo_id=ent["insumo_id"],
                        quantidade=-round(float(ent["necessario"]), 4),
                        motivo=MotivoMovInsumo.CONSUMO_LOTE.value,
                        custo_total_cent=int(ent["custo_cent"]),
                        lote_id=lote.id,
                        observacao=f"Consumo Lote {lote.codigo}",
                    )
                )
    lote.baixou_insumos = 1


def _regularizar_pedidos_a_produzir(db: Session, produto_ids: set[int], frags_creditadas: set[str] | None = None) -> int:
    if not produto_ids and not frags_creditadas:
        return 0
    vendas_pend = list(
        db.execute(
            select(Venda)
            .options(selectinload(Venda.itens))
            .where(
                Venda.status == StatusVenda.ATIVA.value,
                Venda.status_producao.in_((StatusProducaoPedido.A_PRODUZIR.value, StatusProducaoPedido.EM_PRODUCAO.value)),
            )
        ).scalars()
    )
    if not vendas_pend:
        return 0
    from app.services.estoque_ambar import info_ambar_produto, mapa_saldos_ambar

    prods_est = {p.id: p.estoque for p in db.execute(select(Produto)).scalars()}
    mapa_amb = mapa_saldos_ambar(db)
    frags = {f.upper() for f in (frags_creditadas or set())}
    atualizadas = 0
    for v in vendas_pend:
        toca = any(
            it.produto_id in produto_ids or info_ambar_produto(it.produto_nome, mapa_amb)[0] in frags
            for it in v.itens
        )
        if not toca:
            continue
        ok = True
        for it in v.itens:
            base, vol, saldo_ml, _ = info_ambar_produto(it.produto_nome, mapa_amb)
            if base and vol > 0 and base in frags:
                if saldo_ml < -0.01:
                    ok = False
                    break
            elif prods_est.get(it.produto_id, 0) < 0:
                ok = False
                break
        if ok:
            v.status_producao = StatusProducaoPedido.PRONTO.value
            v.atualizado_em = agora()
            atualizadas += 1
    return atualizadas


def iniciar_maceracao(db: Session, lote_id: int, baixar_insumos: bool = True) -> LoteProducao:
    det = obter_lote_detalhado(db, lote_id)
    lote: LoteProducao = det["lote"]
    if lote.status != StatusLote.RASCUNHO.value:
        raise RegraNegocioError("Somente lotes em Rascunho podem iniciar maceração.")
    with transacao(db):
        lote.status = StatusLote.EM_MACERACAO.value
        if baixar_insumos:
            _baixar_insumos_do_lote(db, lote, incluir_embalagens=False)
        db.flush()
    db.expire_all()
    return obter_lote_detalhado(db, lote_id)["lote"]


def concluir_lote(
    db: Session,
    lote_id: int,
    creditar_produtos: bool = True,
    baixar_insumos: bool = True,
    baixar_embalagens: bool = True,
) -> dict[str, Any]:
    det = obter_lote_detalhado(db, lote_id)
    lote: LoteProducao = det["lote"]
    if lote.status in (StatusLote.CONCLUIDO.value, StatusLote.CANCELADO.value):
        raise RegraNegocioError("Este lote já foi finalizado ou cancelado.")

    prods_creditados: set[int] = set()
    frags_creditadas: set[str] = set()
    pedidos_liberados = 0
    with transacao(db):
        if baixar_insumos or baixar_embalagens:
            _baixar_insumos_do_lote(db, lote, incluir_embalagens=baixar_embalagens)
        if creditar_produtos and not lote.creditou_produtos:
            for it in lote.itens:
                if it.produto_id:
                    obs = f"Produção Lote {lote.codigo}" + (f" (Fórmula v{it.formula_versao})" if it.formula_versao else "")
                    db.add(
                        MovimentoEstoque(
                            produto_id=it.produto_id,
                            quantidade=int(it.quantidade_unidades),
                            motivo=MotivoEstoque.ENTRADA.value,
                            observacao=obs,
                        )
                    )
                    prods_creditados.add(it.produto_id)
                if it.fragrancia_nome and it.volume_total_ml > 0:
                    movimentar_ambar(db, it.fragrancia_nome, it.volume_total_ml, "PRODUCAO", lote_id=lote.id, observacao=f"Lote {lote.codigo}", commit=False)
                    frags_creditadas.add(it.fragrancia_nome.strip().upper())
            lote.creditou_produtos = 1
        lote.status = StatusLote.CONCLUIDO.value
        lote.concluido_em = agora()
        db.flush()
        db.expire_all()
        if prods_creditados or frags_creditadas:
            pedidos_liberados = _regularizar_pedidos_a_produzir(db, prods_creditados, frags_creditadas)
            db.flush()

    db.expire_all()
    return {"lote": obter_lote_detalhado(db, lote_id)["lote"], "pedidos_liberados": pedidos_liberados}


def cancelar_lote(db: Session, lote_id: int) -> LoteProducao:
    det = obter_lote_detalhado(db, lote_id)
    lote: LoteProducao = det["lote"]
    if lote.status == StatusLote.CANCELADO.value:
        raise RegraNegocioError("Lote já está cancelado.")
    with transacao(db):
        if lote.baixou_insumos:
            movs = list(db.execute(select(MovimentoInsumo).where(MovimentoInsumo.lote_id == lote.id)).scalars())
            for m in movs:
                if m.quantidade < 0:
                    db.add(
                        MovimentoInsumo(
                            insumo_id=m.insumo_id,
                            quantidade=round(-m.quantidade, 4),
                            motivo=MotivoMovInsumo.ESTORNO_LOTE.value,
                            lote_id=lote.id,
                            observacao=f"Estorno cancelamento Lote {lote.codigo}",
                        )
                    )
            lote.baixou_insumos = 0
        if lote.creditou_produtos:
            for it in lote.itens:
                if it.produto_id:
                    db.add(
                        MovimentoEstoque(
                            produto_id=it.produto_id,
                            quantidade=-int(it.quantidade_unidades),
                            motivo=MotivoEstoque.AJUSTE.value,
                            observacao=f"Estorno cancelamento Lote {lote.codigo}",
                        )
                    )
                if it.fragrancia_nome and it.volume_total_ml > 0:
                    movimentar_ambar(db, it.fragrancia_nome, -it.volume_total_ml, "AJUSTE", lote_id=lote.id, observacao=f"Estorno Lote {lote.codigo}", commit=False)
            lote.creditou_produtos = 0
        lote.status = StatusLote.CANCELADO.value
        db.flush()
    db.expire_all()
    return obter_lote_detalhado(db, lote_id)["lote"]


def alternar_status_producao_pedido(db: Session, venda_id: int) -> Venda:
    venda = db.get(Venda, venda_id)
    if venda is None:
        raise NaoEncontradoError("Pedido não encontrado.")
    if venda.status == StatusVenda.CANCELADA.value:
        raise RegraNegocioError("Não é possível alterar produção de venda cancelada.")
    with transacao(db):
        eh_a_prod = venda.status_producao == StatusProducaoPedido.A_PRODUZIR.value
        venda.status_producao = StatusProducaoPedido.PRONTO.value if eh_a_prod else StatusProducaoPedido.A_PRODUZIR.value
        venda.atualizado_em = agora()
        db.flush()
    db.expire_all()
    db.refresh(venda)
    return venda
