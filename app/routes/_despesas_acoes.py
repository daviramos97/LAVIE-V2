"""Sub-rotas de ações em lote e cancelamento/reversão de Despesas."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import StatusDespesa, StatusParcela, TipoDespesa
from app.erros import RegraNegocioError
from app.models import Despesa, Parcela
from app.routes._despesas_aux import (
    erro_json_htmx,
    parse_int_opcional,
    render_detalhe_com_linha,
)
from app.services.despesas import (
    cancelar_despesa,
    cancelar_despesas_em_lote,
    excluir_despesas_em_lote,
    pagar_despesas_em_lote,
    reverter_cancelamento_despesa,
    reverter_despesas_em_lote,
)
from app.services.parcelas import estornar_em_lote
from app.web import acao_desfazer, adicionar_hx_trigger, toast

acoes_router = APIRouter()


@acoes_router.post("/lote/pagar")
async def pagar_lote_route(request: Request, db: Session = Depends(get_db)) -> Response:
    form_multi = await request.form()
    ids_raw = form_multi.getlist("despesa_ids")
    ids = [int(x) for x in ids_raw if str(x).strip().isdigit()]
    pago_em = str(form_multi.get("pago_em") or "").strip() or None
    conta_id = parse_int_opcional(str(form_multi.get("conta_id") or ""))
    pendentes_ids = list(
        db.execute(
            select(Parcela.id).where(
                Parcela.despesa_id.in_(ids),
                Parcela.status == StatusParcela.PENDENTE.value,
            )
        ).scalars()
    ) if ids else []
    try:
        qtd_parcelas = pagar_despesas_em_lote(db, ids, pago_em=pago_em, conta_id=conta_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = Response(status_code=200)
    palavra = "parcela quitada" if qtd_parcelas == 1 else "parcelas quitadas"
    acao = acao_desfazer("/despesas/lote/estornar", dados={"parcela_ids": [str(i) for i in pendentes_ids]})
    toast(resp, f"{qtd_parcelas} {palavra} em lote com sucesso!", tipo="sucesso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarPrevisao", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", True)
    adicionar_hx_trigger(resp, "limparSelecaoDespesas", True)
    adicionar_hx_trigger(resp, "limparSelecaoParcelas", True)
    return resp


@acoes_router.post("/lote/cancelar")
async def cancelar_lote_route(request: Request, db: Session = Depends(get_db)) -> Response:
    form_multi = await request.form()
    ids_raw = form_multi.getlist("despesa_ids")
    ids = [int(x) for x in ids_raw if str(x).strip().isdigit()]
    ativas_ids = list(
        db.execute(
            select(Despesa.id).where(
                Despesa.id.in_(ids),
                Despesa.status != StatusDespesa.CANCELADA.value,
            )
        ).scalars()
    ) if ids else []
    try:
        qtd = cancelar_despesas_em_lote(db, ids)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = Response(status_code=200)
    palavra = "despesa cancelada" if qtd == 1 else "despesas canceladas"
    acao = acao_desfazer("/despesas/lote/reverter", dados={"despesa_ids": [str(i) for i in ativas_ids]})
    toast(resp, f"{qtd} {palavra}. Os valores foram isentados e os registros mantidos.", tipo="aviso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarPrevisao", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", True)
    adicionar_hx_trigger(resp, "limparSelecaoDespesas", True)
    adicionar_hx_trigger(resp, "limparSelecaoParcelas", True)
    return resp


@acoes_router.post("/lote/estornar")
async def estornar_lote_route(request: Request, db: Session = Depends(get_db)) -> Response:
    form_multi = await request.form()
    ids = [int(x) for x in form_multi.getlist("parcela_ids") if str(x).strip().isdigit()]
    try:
        qtd = estornar_em_lote(db, ids)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = Response(status_code=200)
    palavra = "pagamento estornado" if qtd == 1 else "pagamentos estornados"
    toast(resp, f"Desfeito: {qtd} {palavra}.", tipo="aviso")
    for ev in ("atualizarLista", "atualizarPrevisao", "atualizarFaturas", "atualizarOffcanvas"):
        adicionar_hx_trigger(resp, ev, True)
    return resp


@acoes_router.post("/lote/reverter")
async def reverter_lote_route(request: Request, db: Session = Depends(get_db)) -> Response:
    form_multi = await request.form()
    ids = [int(x) for x in form_multi.getlist("despesa_ids") if str(x).strip().isdigit()]
    try:
        qtd = reverter_despesas_em_lote(db, ids)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = Response(status_code=200)
    palavra = "despesa reativada" if qtd == 1 else "despesas reativadas"
    toast(resp, f"Desfeito: {qtd} {palavra}.", tipo="sucesso")
    for ev in ("atualizarLista", "atualizarPrevisao", "atualizarOffcanvas"):
        adicionar_hx_trigger(resp, ev, True)
    return resp


@acoes_router.post("/lote/excluir")
async def excluir_lote_route(request: Request, db: Session = Depends(get_db)) -> Response:
    form_multi = await request.form()
    ids_raw = form_multi.getlist("despesa_ids")
    ids = [int(x) for x in ids_raw if str(x).strip().isdigit()]
    try:
        qtd = excluir_despesas_em_lote(db, ids)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = Response(status_code=200)
    palavra = "despesa excluída" if qtd == 1 else "despesas excluídas"
    toast(resp, f"{qtd} {palavra} com sucesso.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarPrevisao", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", True)
    adicionar_hx_trigger(resp, "limparSelecaoDespesas", True)
    adicionar_hx_trigger(resp, "limparSelecaoParcelas", True)
    return resp


@acoes_router.post("/{despesa_id}/cancelar")
def cancelar_despesa_route(despesa_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    try:
        despesa = cancelar_despesa(db, despesa_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, despesa_id, incluir_linha_oob=True)
    extra = " Não será relançada automaticamente." if despesa.tipo == TipoDespesa.FIXA.value else ""
    acao = acao_desfazer(f"/despesas/{despesa_id}/reverter", offcanvas=f"/despesas/{despesa_id}")
    toast(resp, f"Despesa #{despesa.id} cancelada e valor isentado.{extra}", tipo="aviso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@acoes_router.post("/{despesa_id}/reverter")
def reverter_despesa_route(despesa_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    try:
        despesa = reverter_cancelamento_despesa(db, despesa_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, despesa_id, incluir_linha_oob=True)
    toast(resp, f"Despesa #{despesa.id} reativada com sucesso!", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp
