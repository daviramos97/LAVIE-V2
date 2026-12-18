"""Rotas da Central de Pedidos (listagem, offcanvas, parcelas, edição, cancelamento e exclusão)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import StatusEntrega, StatusVenda
from app.erros import RegraNegocioError
from app.routes._pdv_parse import ler_payload_pdv, mensagem_erro_validacao, montar_venda_edicao_entrada
from app.routes._pedidos_aux import (
    OPCOES_CANAL, OPCOES_STATUS_ENTREGA, OPCOES_STATUS_PAGAMENTO, OPCOES_STATUS_PRODUCAO,
    calcular_taxa_do_form, contexto_detalhe_inicial, erro_json_htmx, listar_vendedores_filtro,
    montar_contexto_canal_taxa, montar_contexto_edicao, parse_vendedor_filtro,
    render_detalhe_com_linha, url_proxima_pagina,
)
from app.services._validacao import LIMITE_PADRAO
from app.services.vendas import (
    VendasFiltro, alternar_entrega, atualizar_venda, cancelar_venda,
    estornar_parcela_venda, excluir_venda, listar_vendas, obter_linha_venda,
    obter_lista_producao, obter_venda_detalhada, pagar_parcela_venda,
    pagar_todas_parcelas_venda, reverter_cancelamento, vincular_canal_e_taxa,
)
from app.util.datas import formatar_pedido
from app.util.dinheiro import brl
from app.web import acao_desfazer, adicionar_hx_trigger, fechar_modal, fechar_offcanvas, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/pedidos", tags=["pedidos"])


def _filtros_da_query(
    q: str,
    busca: str,
    inicio: str,
    fim: str,
    status_pagamento: str,
    status_entrega: str,
    vendedor_id: str,
    canal: str = "TODOS",
    status_producao: str = "TODOS",
) -> VendasFiltro:
    termo = (q or busca or "").strip()
    return VendasFiltro(
        busca=termo,
        inicio=(inicio or "").strip(),
        fim=(fim or "").strip(),
        status_pagamento=(status_pagamento or "TODOS").strip().upper() or "TODOS",
        status_entrega=(status_entrega or "TODOS").strip().upper() or "TODOS",
        status_producao=(status_producao or "TODOS").strip().upper() or "TODOS",
        vendedor_id=parse_vendedor_filtro(vendedor_id),
        canal=(canal or "TODOS").strip().upper() or "TODOS",
    )


def _parse_conta_id(valor: str | None) -> int | None:
    txt = (valor or "").strip()
    if not txt:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


@router.get("")
def listar_pedidos(
    request: Request,
    q: str = Query(default=""),
    busca: str = Query(default=""),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    status_pagamento: str = Query(default="TODOS"),
    status_entrega: str = Query(default="TODOS"),
    status_producao: str = Query(default="TODOS"),
    vendedor_id: str = Query(default=""),
    canal: str = Query(default="TODOS"),
    selecionado: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _filtros_da_query(q, busca, inicio, fim, status_pagamento, status_entrega, vendedor_id, canal, status_producao)
    itens, resumo = listar_vendas(db, filtros, offset=0, limite=LIMITE_PADRAO)
    ctx_det = {"selecionado_id": parse_vendedor_filtro(selecionado)} if request.headers.get("HX-Request") == "true" else contexto_detalhe_inicial(db, itens, selecionado)
    return render(
        request,
        "pedidos/lista.html",
        {
            "titulo_pagina": "Central de Pedidos",
            "itens": itens,
            "resumo": resumo,
            "filtros": filtros,
            "vendedores": listar_vendedores_filtro(db),
            "opcoes_pagamento": OPCOES_STATUS_PAGAMENTO,
            "opcoes_entrega": OPCOES_STATUS_ENTREGA,
            "opcoes_producao": OPCOES_STATUS_PRODUCAO,
            "opcoes_canal": OPCOES_CANAL,
            "url_proxima": url_proxima_pagina(filtros, 0, resumo.total_pedidos),
            **ctx_det,
        },
        parcial="pedidos/_tabela.html",
    )


@router.get("/linhas")
def linhas_pedidos(
    request: Request,
    q: str = Query(default=""),
    busca: str = Query(default=""),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    status_pagamento: str = Query(default="TODOS"),
    status_entrega: str = Query(default="TODOS"),
    status_producao: str = Query(default="TODOS"),
    vendedor_id: str = Query(default=""),
    canal: str = Query(default="TODOS"),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _filtros_da_query(q, busca, inicio, fim, status_pagamento, status_entrega, vendedor_id, canal, status_producao)
    itens, resumo = listar_vendas(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "pedidos/_linhas.html",
        {
            "itens": itens,
            "url_proxima": url_proxima_pagina(filtros, offset, resumo.total_pedidos),
        },
    )


@router.get("/lista-producao")
def lista_producao(request: Request, somente_a_produzir: int = Query(default=0), db: Session = Depends(get_db)) -> Response:
    """Página HTML limpa para impressão da Lista de Produção (A entregar ou só A produzir)."""
    dados = obter_lista_producao(db, somente_a_produzir=bool(somente_a_produzir))
    return render(request, "pedidos/lista_producao.html", {"dados": dados})


@router.get("/{venda_id}/recibo")
def recibo_pedido(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    """Página HTML limpa e estilizada para impressão do recibo do pedido (A4 ou 80mm)."""
    detalhe = obter_venda_detalhada(db, venda_id)
    tem_desconto_item = any(it.desconto_cent > 0 for it in detalhe["itens"])
    return render(
        request,
        "pedidos/recibo.html",
        {
            "detalhe": detalhe,
            "tem_desconto_item": tem_desconto_item,
        },
    )


@router.get("/{venda_id}/editar")
def abrir_modal_edicao(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    detalhe = obter_venda_detalhada(db, venda_id)
    if detalhe["venda"].status == StatusVenda.CANCELADA.value:
        return erro_json_htmx("Venda cancelada não pode ser editada. Reverta o cancelamento antes.")
    ctx = montar_contexto_edicao(db, venda_id)
    return render(request, "pedidos/_editar_modal.html", ctx)


@router.post("/{venda_id}/editar")
async def salvar_edicao_pedido(
    venda_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    try:
        payload = await ler_payload_pdv(request)
        entrada = montar_venda_edicao_entrada(payload)
        venda = atualizar_venda(db, venda_id, entrada)
    except RegraNegocioError as exc:
        resp = render(request, "pdv/_erro_finalizar.html", {"erro": exc.mensagem}, status=422)
        return toast(resp, exc.mensagem, tipo="erro")
    except ValidationError as exc:
        msg = mensagem_erro_validacao(exc)
        resp = render(request, "pdv/_erro_finalizar.html", {"erro": msg}, status=422)
        return toast(resp, msg, tipo="erro")

    return fechar_modal(
        mensagem=f"Pedido {formatar_pedido(venda.numero)} atualizado com sucesso!",
        eventos={
            "atualizarLista": True,
            "pedidoAtualizado": {"venda_id": venda.id},
            "atualizarOffcanvas": {"url": f"/pedidos/{venda.id}"},
        },
    )


@router.post("/{venda_id}/entrega")
def alternar_entrega_pedido(
    venda_id: int,
    request: Request,
    origem: str = Form(default="linha"),
    db: Session = Depends(get_db),
) -> Response:
    try:
        venda = alternar_entrega(db, venda_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    msg = (
        f"Pedido {formatar_pedido(venda.numero)} marcado como Entregue."
        if venda.status_entrega == StatusEntrega.ENTREGUE.value
        else f"Pedido {formatar_pedido(venda.numero)} voltou para A entregar."
    )
    if origem == "detalhe":
        resp = render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=True)
    else:
        linha = obter_linha_venda(db, venda_id)
        resp = render(request, "pedidos/_linha.html", {"item": linha, "oob": False})
        adicionar_hx_trigger(resp, "pedidoAtualizado", {"venda_id": venda_id})
        adicionar_hx_trigger(resp, "atualizarOffcanvas", {"url": f"/pedidos/{venda_id}"})
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return toast(resp, msg, tipo="sucesso")


@router.post("/{venda_id}/parcelas/{parcela_id}/pagar")
def pagar_parcela_route(
    venda_id: int,
    parcela_id: int,
    request: Request,
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    try:
        parcela = pagar_parcela_venda(
            db,
            venda_id,
            parcela_id,
            pago_em=pago_em.strip() or None,
            conta_id=_parse_conta_id(conta_id),
        )
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=True)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    acao = acao_desfazer(f"/pedidos/{venda_id}/parcelas/{parcela_id}/estornar", offcanvas=f"/pedidos/{venda_id}")
    return toast(resp, f"Parcela {parcela.numero}/{parcela.total_parcelas} marcada como paga!", tipo="sucesso", acao=acao)


@router.post("/{venda_id}/parcelas/{parcela_id}/estornar")
def estornar_parcela_route(
    venda_id: int,
    parcela_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    try:
        parcela = estornar_parcela_venda(db, venda_id, parcela_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=True)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return toast(resp, f"Pagamento da parcela {parcela.numero}/{parcela.total_parcelas} estornado.", tipo="aviso")


@router.post("/{venda_id}/pagar-tudo")
def pagar_tudo_route(
    venda_id: int,
    request: Request,
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    try:
        pagas = pagar_todas_parcelas_venda(
            db,
            venda_id,
            pago_em=pago_em.strip() or None,
            conta_id=_parse_conta_id(conta_id),
        )
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=True)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    qtd = len(pagas)
    msg = "Pedido quitado!" if qtd == 1 else f"{qtd} parcelas quitadas com sucesso!"
    acao = acao_desfazer("/despesas/lote/estornar", dados={"parcela_ids": [str(p.id) for p in pagas]})
    return toast(resp, msg, tipo="sucesso", acao=acao)


@router.post("/{venda_id}/cancelar")
def cancelar_pedido_route(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    try:
        venda = cancelar_venda(db, venda_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=True)
    acao = acao_desfazer(f"/pedidos/{venda_id}/reverter", offcanvas=f"/pedidos/{venda_id}")
    toast(resp, f"Pedido {formatar_pedido(venda.numero)} cancelado e estoque estornado.", tipo="aviso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/{venda_id}/reverter")
def reverter_pedido_route(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    try:
        venda = reverter_cancelamento(db, venda_id)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=True)
    toast(resp, f"Pedido {formatar_pedido(venda.numero)} reativado com sucesso!", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/{venda_id}/excluir")
async def excluir_pedido_route(
    venda_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    payload = await ler_payload_pdv(request)
    confirmacao = str(payload.get("confirmacao_numero") or "").strip()
    try:
        detalhe = obter_venda_detalhada(db, venda_id)
        codigo = formatar_pedido(detalhe["venda"].numero)
        excluir_venda(db, venda_id, confirmacao)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    return fechar_offcanvas(
        mensagem=f"Pedido {codigo} excluído permanentemente.",
        tipo="sucesso",
        eventos={"atualizarLista": True},
    )


@router.get("/{venda_id}/canal-taxa")
def abrir_modal_canal_taxa(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    detalhe = obter_venda_detalhada(db, venda_id)
    if detalhe["venda"].status == StatusVenda.CANCELADA.value:
        return erro_json_htmx("Venda cancelada não pode receber vínculo de canal ou taxa.")
    return render(request, "pedidos/_modal_canal_taxa.html", montar_contexto_canal_taxa(db, venda_id))


@router.post("/{venda_id}/canal-taxa")
def salvar_canal_taxa(
    venda_id: int,
    request: Request,
    canal: str = Form(default="SITE"),
    pedido_externo: str = Form(default=""),
    taxa: str = Form(default=""),
    liquido: str = Form(default=""),
    modo_valor: str = Form(default="taxa"),
    quitar_pendentes: str | None = Form(default=None),
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    det = obter_venda_detalhada(db, venda_id)
    total_cent = det["venda"].total_cent
    form_dados = {
        "canal": canal,
        "pedido_externo": pedido_externo,
        "taxa": taxa,
        "liquido": liquido,
        "quitar_pendentes": bool(quitar_pendentes),
        "pago_em": pago_em,
        "conta_id": conta_id,
    }
    try:
        taxa_cent = calcular_taxa_do_form(det["venda"].total_cent, taxa, liquido, modo_valor)
        venda, qtd_quit, desp = vincular_canal_e_taxa(
            db, venda_id, canal=canal, pedido_externo=pedido_externo, taxa_cent=taxa_cent,
            quitar_pendentes=bool(quitar_pendentes), pago_em=pago_em.strip() or None, conta_id=_parse_conta_id(conta_id),
        )
    except (RegraNegocioError, ValueError) as exc:
        msg_erro = exc.mensagem if isinstance(exc, RegraNegocioError) else str(exc)
        return resposta_erro_formulario(
            request, "pedidos/_modal_canal_taxa.html",
            montar_contexto_canal_taxa(db, venda_id, form=form_dados, erro=msg_erro),
            mensagem_toast=msg_erro,
        )

    partes = [f"Pedido {formatar_pedido(venda.numero)} atualizado"]
    if qtd_quit > 0:
        partes.append("quitado")
    if desp is not None:
        partes.append(f"taxa de {brl(desp.valor_cent)} lançada")
    return fechar_modal(
        mensagem=" · ".join(partes) + "!",
        eventos={"atualizarLista": True, "atualizarOffcanvas": {"url": f"/pedidos/{venda.id}"}},
    )


@router.get("/{venda_id}")
def detalhe_pedido(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    return render_detalhe_com_linha(request, db, venda_id, incluir_linha_oob=False)
