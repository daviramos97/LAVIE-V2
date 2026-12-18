"""Rotas do módulo Despesas (/despesas — PROJETO §8.5)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import FormaPagamento, StatusDespesa, TipoDespesa
from app.erros import RegraNegocioError
from app.models import Parcela
from app.routes._despesas_acoes import acoes_router
from app.routes._despesas_aux import (
    OPCOES_STATUS_PAGAMENTO,
    OPCOES_TIPO_DESPESA,
    contexto_detalhe_inicial,
    erro_json_htmx,
    listar_opcoes_filtros,
    parse_int_opcional,
    render_detalhe_com_linha,
    url_proxima_pagina,
)
from app.routes._despesas_form import (
    contexto_form_edicao,
    contexto_form_nova,
    extrair_parcelas_customizadas,
    mapear_erro_validacao,
    montar_entrada_criacao,
    montar_entrada_edicao,
    montar_previa_parcelas,
)
from app.services._validacao import LIMITE_PADRAO
from app.services.cartoes import sugerir_primeiro_vencimento
from app.services.despesas import (
    DespesasFiltro,
    atualizar_despesa,
    criar_despesa,
    estornar_parcela_despesa,
    excluir_despesa,
    listar_despesas,
    obter_despesa_detalhada,
    pagar_parcela_despesa,
    pagar_todas_parcelas_despesa,
)
from app.services.parcelas import parse_valor_pago_opcional
from app.util.datas import hoje
from app.util.dinheiro import brl
from app.web import (
    acao_desfazer,
    adicionar_hx_trigger,
    fechar_modal,
    fechar_offcanvas,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/despesas", tags=["despesas"])


def _filtros_da_query(
    q: str,
    busca: str,
    inicio: str,
    fim: str,
    status_pagamento: str,
    tipo: str,
    categoria_id: str,
    fornecedor_id: str,
    cartao_id: str,
) -> DespesasFiltro:
    return DespesasFiltro(
        busca=(q or busca or "").strip(),
        inicio=(inicio or "").strip(),
        fim=(fim or "").strip(),
        status_pagamento=(status_pagamento or "TODOS").strip().upper() or "TODOS",
        tipo=(tipo or "TODOS").strip().upper() or "TODOS",
        categoria_id=parse_int_opcional(categoria_id),
        fornecedor_id=parse_int_opcional(fornecedor_id),
        cartao_id=parse_int_opcional(cartao_id),
    )


@router.get("")
def pagina_despesas(
    request: Request,
    q: str = Query(default=""),
    busca: str = Query(default=""),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    status_pagamento: str = Query(default="TODOS"),
    tipo: str = Query(default="TODOS"),
    categoria_id: str = Query(default=""),
    fornecedor_id: str = Query(default=""),
    cartao_id: str = Query(default=""),
    selecionado: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _filtros_da_query(
        q, busca, inicio, fim, status_pagamento, tipo, categoria_id, fornecedor_id, cartao_id
    )
    itens, resumo = listar_despesas(db, filtros, offset=0, limite=LIMITE_PADRAO)
    ctx_det = {"selecionado_id": parse_int_opcional(selecionado)} if request.headers.get("HX-Request") == "true" else contexto_detalhe_inicial(db, itens, selecionado)
    return render(
        request,
        "despesas/lista.html",
        {
            "titulo_pagina": "Despesas",
            "itens": itens,
            "resumo": resumo,
            "filtros": filtros,
            "opcoes_pagamento": OPCOES_STATUS_PAGAMENTO,
            "opcoes_tipo": OPCOES_TIPO_DESPESA,
            "hoje_iso": hoje().isoformat(),
            "url_proxima": url_proxima_pagina(filtros, 0, resumo.total_despesas),
            **listar_opcoes_filtros(db),
            **ctx_det,
        },
        parcial="despesas/_tabela.html",
    )


@router.get("/linhas")
def linhas_despesas(
    request: Request,
    q: str = Query(default=""),
    busca: str = Query(default=""),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    status_pagamento: str = Query(default="TODOS"),
    tipo: str = Query(default="TODOS"),
    categoria_id: str = Query(default=""),
    fornecedor_id: str = Query(default=""),
    cartao_id: str = Query(default=""),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _filtros_da_query(
        q, busca, inicio, fim, status_pagamento, tipo, categoria_id, fornecedor_id, cartao_id
    )
    itens, resumo = listar_despesas(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "despesas/_linhas.html",
        {
            "itens": itens,
            "url_proxima": url_proxima_pagina(filtros, offset, resumo.total_despesas),
        },
    )


@router.get("/nova")
def nova_despesa_modal(request: Request, db: Session = Depends(get_db)) -> Response:
    return render(request, "despesas/_form.html", contexto_form_nova(db))


@router.get("/sugerir-vencimento")
def sugerir_vencimento_route(
    request: Request,
    data_compra: str = Query(default=""),
    cartao_id: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    """Recalcula o 1º vencimento sugerido ao selecionar um cartão ou alterar a data da compra."""
    try:
        compra = date.fromisoformat(data_compra.strip()[:10]) if data_compra.strip() else hoje()
    except ValueError:
        compra = hoje()
    cid = parse_int_opcional(cartao_id)
    venc, info = sugerir_primeiro_vencimento(db, compra, cid)
    resp = render(
        request,
        "despesas/_vencimento_campo.html",
        {
            "valor_vencimento": venc.isoformat(),
            "info_cartao": info,
            "erro": "",
        },
    )
    adicionar_hx_trigger(resp, "vencimentoSugerido", {"vencimento": venc.isoformat()})
    return resp


@router.post("/calcular-parcelas")
async def calcular_parcelas_route(request: Request) -> Response:
    """Calcula/valida a lista de parcelas no servidor para o editor de despesa parcelada."""
    form_multi = await request.form()
    valor = str(form_multi.get("valor") or "")
    qtd_txt = str(form_multi.get("qtd_parcelas") or "2").strip()
    try:
        qtd = int(qtd_txt)
    except ValueError:
        qtd = 2
    primeiro_venc = str(form_multi.get("primeiro_vencimento") or "")
    forma = str(form_multi.get("forma_pagamento") or FormaPagamento.PIX.value)
    ja_pago_txt = str(form_multi.get("valor_ja_pago_cent") or "0").strip()
    try:
        ja_pago = int(ja_pago_txt)
    except ValueError:
        ja_pago = 0
    modo = str(form_multi.get("modo_calculo") or "gerar").strip()

    custom = None
    if modo == "validar":
        try:
            custom = extrair_parcelas_customizadas(form_multi)
        except RegraNegocioError as exc:
            return render(
                request,
                "despesas/_parcelas_editor.html",
                {
                    "previa": {
                        "parcelas": [],
                        "erro_parcelas": exc.mensagem,
                        "soma_cent": 0,
                        "esperado_cent": 0,
                        "diferenca_cent": 0,
                        "opcoes_formas": [],
                    }
                },
            )

    previa = montar_previa_parcelas(
        valor_str=valor,
        qtd_parcelas=qtd,
        primeiro_vencimento=primeiro_venc,
        forma_pagamento=forma,
        valor_ja_pago_cent=ja_pago,
        parcelas_customizadas=custom,
    )
    return render(request, "despesas/_parcelas_editor.html", {"previa": previa})


@router.post("")
async def criar_despesa_route(request: Request, db: Session = Depends(get_db)) -> Response:
    form_multi = await request.form()
    form_dict: dict[str, object] = {}
    try:
        entrada, form_dict = montar_entrada_criacao(form_multi)
        despesa = criar_despesa(db, entrada)
    except ValidationError as exc:
        ctx = contexto_form_nova(db, form=form_dict or None, erros=mapear_erro_validacao(exc))
        return resposta_erro_formulario(request, "despesas/_form.html", ctx, mensagem_toast="Verifique os campos destacados.")
    except RegraNegocioError as exc:
        campo = "valor" if exc.campo == "valor_cent" else (exc.campo or "_geral")
        ctx = contexto_form_nova(db, form=form_dict or None, erros={campo: exc.mensagem})
        return resposta_erro_formulario(request, "despesas/_form.html", ctx, mensagem_toast=exc.mensagem)

    msg = (
        "Custo fixo cadastrado e despesa do mês gerada!"
        if despesa.tipo == TipoDespesa.FIXA.value
        else "Despesa lançada com sucesso!"
    )
    return fechar_modal(mensagem=msg, eventos={"atualizarLista": True})


router.include_router(acoes_router)


@router.get("/{despesa_id}/editar")
def editar_despesa_modal(despesa_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    det = obter_despesa_detalhada(db, despesa_id)
    if det["despesa"].status == StatusDespesa.CANCELADA.value:
        return erro_json_htmx("Despesa cancelada não pode ser editada. Reverta o cancelamento antes.")
    return render(request, "despesas/_form.html", contexto_form_edicao(db, despesa_id))


@router.post("/{despesa_id}/editar")
async def salvar_edicao_despesa(despesa_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    det = obter_despesa_detalhada(db, despesa_id)
    eh_comissao = det["despesa"].tipo == TipoDespesa.COMISSAO.value
    form_multi = await request.form()
    form_dict: dict[str, object] = {}
    try:
        entrada, form_dict = montar_entrada_edicao(form_multi, eh_comissao=eh_comissao)
        atualizar_despesa(db, despesa_id, entrada)
    except ValidationError as exc:
        ctx = contexto_form_edicao(db, despesa_id, form=form_dict or None, erros=mapear_erro_validacao(exc))
        return resposta_erro_formulario(request, "despesas/_form.html", ctx, mensagem_toast="Verifique os campos destacados.")
    except RegraNegocioError as exc:
        campo = "valor" if exc.campo == "valor_cent" else (exc.campo or "_geral")
        ctx = contexto_form_edicao(db, despesa_id, form=form_dict or None, erros={campo: exc.mensagem})
        return resposta_erro_formulario(request, "despesas/_form.html", ctx, mensagem_toast=exc.mensagem)

    return fechar_modal(
        mensagem="Despesa atualizada com sucesso!",
        eventos={"atualizarLista": True, "despesaAtualizada": {"despesa_id": despesa_id}, "atualizarOffcanvas": {"url": f"/despesas/{despesa_id}"}},
    )


@router.post("/{despesa_id}/excluir")
def excluir_despesa_route(despesa_id: int, db: Session = Depends(get_db)) -> Response:
    det = obter_despesa_detalhada(db, despesa_id)
    era_comissao = det["despesa"].tipo == TipoDespesa.COMISSAO.value
    excluir_despesa(db, despesa_id)
    msg = (
        "Despesa de comissão excluída e fechamento reaberto (vendas liberadas)."
        if era_comissao
        else "Despesa excluída com sucesso."
    )
    return fechar_offcanvas(mensagem=msg, tipo="sucesso", eventos={"atualizarLista": True})


@router.post("/{despesa_id}/parcelas/{parcela_id}/pagar")
def pagar_parcela_route(
    despesa_id: int,
    parcela_id: int,
    request: Request,
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    valor_pago: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    antes = db.get(Parcela, parcela_id)
    valor_anterior = int(antes.valor_cent) if antes is not None else None
    try:
        valor_cent = parse_valor_pago_opcional(valor_pago)
        parcela = pagar_parcela_despesa(
            db, despesa_id, parcela_id, pago_em=pago_em.strip() or None,
            conta_id=parse_int_opcional(conta_id), valor_cent=valor_cent,
        )
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, despesa_id, incluir_linha_oob=True)
    dados_undo = {"valor_anterior_cent": str(valor_anterior)} if valor_anterior is not None and valor_anterior != parcela.valor_cent else None
    acao = acao_desfazer(f"/despesas/{despesa_id}/parcelas/{parcela_id}/estornar", dados=dados_undo, offcanvas=f"/despesas/{despesa_id}")
    toast(resp, f"Parcela {parcela.numero}/{parcela.total_parcelas} paga ({brl(parcela.valor_cent)})!", tipo="sucesso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/{despesa_id}/parcelas/{parcela_id}/estornar")
def estornar_parcela_route(
    despesa_id: int,
    parcela_id: int,
    request: Request,
    valor_anterior_cent: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    val_ant = int(valor_anterior_cent) if valor_anterior_cent.strip().isdigit() else None
    try:
        parcela = estornar_parcela_despesa(db, despesa_id, parcela_id, valor_cent=val_ant)
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, despesa_id, incluir_linha_oob=True)
    toast(resp, f"Pagamento da parcela {parcela.numero}/{parcela.total_parcelas} estornado.", tipo="aviso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/{despesa_id}/pagar-tudo")
def pagar_tudo_route(
    despesa_id: int,
    request: Request,
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    try:
        pagas = pagar_todas_parcelas_despesa(
            db, despesa_id, pago_em=pago_em.strip() or None, conta_id=parse_int_opcional(conta_id)
        )
    except RegraNegocioError as exc:
        return erro_json_htmx(exc.mensagem)

    resp = render_detalhe_com_linha(request, db, despesa_id, incluir_linha_oob=True)
    qtd = len(pagas)
    msg = "Despesa quitada!" if qtd == 1 else f"{qtd} parcelas quitadas com sucesso!"
    acao = acao_desfazer("/despesas/lote/estornar", dados={"parcela_ids": [str(p.id) for p in pagas]})
    toast(resp, msg, tipo="sucesso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.get("/{despesa_id}")
def detalhe_despesa(despesa_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    return render_detalhe_com_linha(request, db, despesa_id, incluir_linha_oob=False)
