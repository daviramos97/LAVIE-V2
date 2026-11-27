"""Rotas do cadastro de Categorias de Despesa (/financeiro/categorias)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services import categorias as svc
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.web import adicionar_hx_trigger, fechar_modal, render, resposta_erro_formulario, toast

router = APIRouter(tags=["categorias"])


def _url_proxima(filtros: svc.CategoriasFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {"q": filtros.q, "ativo": filtros.ativo, "offset": proximo}
    return f"/financeiro/categorias/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


@router.get("/cadastros/financeiros")
def atalho_cadastros_financeiros() -> RedirectResponse:
    return RedirectResponse(url="/financeiro/contas", status_code=303)


@router.get("/financeiro/categorias")
def listar_categorias(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.CategoriasFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    return render(
        request,
        "categorias/lista.html",
        {
            "titulo_pagina": "Categorias de Despesa",
            "itens": itens,
            "total": total,
            "filtros": filtros,
            "url_proxima": _url_proxima(filtros, 0, total),
        },
        parcial="categorias/_tabela.html",
    )


@router.get("/financeiro/categorias/linhas")
def linhas_categorias(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.CategoriasFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "categorias/_linhas.html",
        {"itens": itens, "url_proxima": _url_proxima(filtros, offset, total)},
    )


@router.get("/financeiro/categorias/novo")
def nova_categoria(request: Request) -> Response:
    return render(
        request,
        "categorias/_form.html",
        {
            "titulo_modal": "Nova categoria de despesa",
            "acao": "/financeiro/categorias",
            "form": {"nome": "", "ativo": True},
            "erros": {},
        },
    )


@router.post("/financeiro/categorias")
def criar_categoria(
    request: Request,
    nome: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {"nome": nome, "ativo": bool(ativo)}
    try:
        entrada = svc.CategoriaDespesaEntrada(**form_dados)
        cat = svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "categorias/_form.html",
            {
                "titulo_modal": "Nova categoria de despesa",
                "acao": "/financeiro/categorias",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "categorias/_form.html",
            {
                "titulo_modal": "Nova categoria de despesa",
                "acao": "/financeiro/categorias",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Categoria '{cat.nome}' cadastrada!",
        eventos={"atualizarLista": True},
    )


@router.get("/financeiro/categorias/{categoria_id}/editar")
def editar_categoria(request: Request, categoria_id: int, db: Session = Depends(get_db)) -> Response:
    cat = svc.obter(db, categoria_id)
    return render(
        request,
        "categorias/_form.html",
        {
            "titulo_modal": f"Editar categoria — {cat.nome}",
            "acao": f"/financeiro/categorias/{cat.id}",
            "form": {"nome": cat.nome, "ativo": bool(cat.ativo)},
            "erros": {},
        },
    )


@router.post("/financeiro/categorias/{categoria_id}")
def atualizar_categoria(
    request: Request,
    categoria_id: int,
    nome: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    atual = svc.obter(db, categoria_id)
    form_dados = {"nome": nome, "ativo": bool(ativo)}
    try:
        entrada = svc.CategoriaDespesaEntrada(**form_dados)
        cat = svc.atualizar(db, categoria_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "categorias/_form.html",
            {
                "titulo_modal": f"Editar categoria — {atual.nome}",
                "acao": f"/financeiro/categorias/{categoria_id}",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "categorias/_form.html",
            {
                "titulo_modal": f"Editar categoria — {atual.nome}",
                "acao": f"/financeiro/categorias/{categoria_id}",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Categoria '{cat.nome}' atualizada!",
        eventos={"atualizarLista": True},
    )


@router.post("/financeiro/categorias/{categoria_id}/alternar-ativo")
def alternar_ativo_categoria(categoria_id: int, db: Session = Depends(get_db)) -> Response:
    cat = svc.alternar_ativo(db, categoria_id)
    acao = "reativada" if cat.ativo else "desativada"
    resp = Response(status_code=200)
    toast(resp, f"Categoria '{cat.nome}' {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/financeiro/categorias/{categoria_id}/excluir")
def excluir_categoria(categoria_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, categoria_id)
    resp = Response(status_code=200)
    toast(resp, "Categoria excluída.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp
