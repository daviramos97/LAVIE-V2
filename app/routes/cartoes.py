"""Rotas do cadastro de Cartões de Crédito (/financeiro/cartoes)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services import cartoes as svc
from app.services import contas as svc_contas
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.web import adicionar_hx_trigger, fechar_modal, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/financeiro/cartoes", tags=["cartoes"])


def _url_proxima(filtros: svc.CartoesFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {"q": filtros.q, "ativo": filtros.ativo, "offset": proximo}
    return f"/financeiro/cartoes/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


def _dados_form(cartao=None) -> dict[str, object]:
    if cartao is None:
        return {
            "nome": "",
            "banco": "",
            "titular": "",
            "dia_fechamento": "",
            "dia_vencimento": "",
            "conta_pagamento_id": "",
            "ativo": True,
        }
    return {
        "nome": cartao.nome,
        "banco": cartao.banco or "",
        "titular": cartao.titular or "",
        "dia_fechamento": str(cartao.dia_fechamento) if cartao.dia_fechamento else "",
        "dia_vencimento": str(cartao.dia_vencimento) if cartao.dia_vencimento else "",
        "conta_pagamento_id": str(cartao.conta_pagamento_id) if cartao.conta_pagamento_id else "",
        "ativo": bool(cartao.ativo),
    }


@router.get("")
def listar_cartoes(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.CartoesFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    return render(
        request,
        "cartoes/lista.html",
        {
            "titulo_pagina": "Cartões de Crédito",
            "itens": itens,
            "total": total,
            "filtros": filtros,
            "url_proxima": _url_proxima(filtros, 0, total),
        },
        parcial="cartoes/_tabela.html",
    )


@router.get("/linhas")
def linhas_cartoes(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.CartoesFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "cartoes/_linhas.html",
        {"itens": itens, "url_proxima": _url_proxima(filtros, offset, total)},
    )


@router.get("/novo")
def novo_cartao(request: Request, db: Session = Depends(get_db)) -> Response:
    return render(
        request,
        "cartoes/_form.html",
        {
            "titulo_modal": "Novo cartão de crédito",
            "acao": "/financeiro/cartoes",
            "form": _dados_form(),
            "erros": {},
            "opcoes_contas": svc_contas.listar_ativas_opcoes(db),
        },
    )


@router.post("")
def criar_cartao(
    request: Request,
    nome: str = Form(default=""),
    banco: str = Form(default=""),
    titular: str = Form(default=""),
    dia_fechamento: str = Form(default=""),
    dia_vencimento: str = Form(default=""),
    conta_pagamento_id: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "nome": nome,
        "banco": banco,
        "titular": titular,
        "dia_fechamento": dia_fechamento,
        "dia_vencimento": dia_vencimento,
        "conta_pagamento_id": conta_pagamento_id,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.CartaoCreditoEntrada(**form_dados)
        cartao = svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "cartoes/_form.html",
            {
                "titulo_modal": "Novo cartão de crédito",
                "acao": "/financeiro/cartoes",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                "opcoes_contas": svc_contas.listar_ativas_opcoes(db),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "cartoes/_form.html",
            {
                "titulo_modal": "Novo cartão de crédito",
                "acao": "/financeiro/cartoes",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                "opcoes_contas": svc_contas.listar_ativas_opcoes(db),
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Cartão '{cartao.nome}' cadastrado!",
        eventos={"atualizarLista": True},
    )


@router.get("/{cartao_id}/editar")
def editar_cartao(request: Request, cartao_id: int, db: Session = Depends(get_db)) -> Response:
    cartao = svc.obter(db, cartao_id)
    return render(
        request,
        "cartoes/_form.html",
        {
            "titulo_modal": f"Editar cartão — {cartao.nome}",
            "acao": f"/financeiro/cartoes/{cartao.id}",
            "form": _dados_form(cartao),
            "erros": {},
            "opcoes_contas": svc_contas.listar_ativas_opcoes(db),
        },
    )


@router.post("/{cartao_id}")
def atualizar_cartao(
    request: Request,
    cartao_id: int,
    nome: str = Form(default=""),
    banco: str = Form(default=""),
    titular: str = Form(default=""),
    dia_fechamento: str = Form(default=""),
    dia_vencimento: str = Form(default=""),
    conta_pagamento_id: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    atual = svc.obter(db, cartao_id)
    form_dados = {
        "nome": nome,
        "banco": banco,
        "titular": titular,
        "dia_fechamento": dia_fechamento,
        "dia_vencimento": dia_vencimento,
        "conta_pagamento_id": conta_pagamento_id,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.CartaoCreditoEntrada(**form_dados)
        cartao = svc.atualizar(db, cartao_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "cartoes/_form.html",
            {
                "titulo_modal": f"Editar cartão — {atual.nome}",
                "acao": f"/financeiro/cartoes/{cartao_id}",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                "opcoes_contas": svc_contas.listar_ativas_opcoes(db),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "cartoes/_form.html",
            {
                "titulo_modal": f"Editar cartão — {atual.nome}",
                "acao": f"/financeiro/cartoes/{cartao_id}",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                "opcoes_contas": svc_contas.listar_ativas_opcoes(db),
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Cartão '{cartao.nome}' atualizado!",
        eventos={"atualizarLista": True},
    )


@router.post("/{cartao_id}/alternar-ativo")
def alternar_ativo_cartao(cartao_id: int, db: Session = Depends(get_db)) -> Response:
    cartao = svc.alternar_ativo(db, cartao_id)
    acao = "reativado" if cartao.ativo else "desativado"
    resp = Response(status_code=200)
    toast(resp, f"Cartão '{cartao.nome}' {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/{cartao_id}/excluir")
def excluir_cartao(cartao_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, cartao_id)
    resp = Response(status_code=200)
    toast(resp, "Cartão de crédito excluído.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    return resp


@router.get("/{cartao_id}")
def detalhe_cartao(request: Request, cartao_id: int, db: Session = Depends(get_db)) -> Response:
    return render(request, "cartoes/_detalhe.html", svc.obter_detalhe(db, cartao_id))
