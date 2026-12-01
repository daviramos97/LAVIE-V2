"""Rotas do módulo Fornecedores (lista, modal, detalhe com despesas em rolagem infinita)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services import fornecedores as svc
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.util.texto import formatar_telefone
from app.web import adicionar_hx_trigger, fechar_modal, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/fornecedores", tags=["fornecedores"])


def _url_proxima_pagina(filtros: svc.FornecedoresFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {"q": filtros.q, "ativo": filtros.ativo, "offset": proximo}
    return f"/fornecedores/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


def _dados_form_fornecedor(fornecedor=None) -> dict[str, object]:
    if fornecedor is None:
        return {
            "nome": "",
            "telefone": "",
            "tipo_contato": "",
            "endereco": "",
            "observacoes": "",
            "ativo": True,
        }
    return {
        "nome": fornecedor.nome,
        "telefone": formatar_telefone(fornecedor.telefone),
        "tipo_contato": fornecedor.tipo_contato or "",
        "endereco": fornecedor.endereco or "",
        "observacoes": fornecedor.observacoes or "",
        "ativo": bool(fornecedor.ativo),
    }


def _opcoes_tipo_contato(valor_atual: str = "") -> list[tuple[str, str]]:
    opcoes = list(svc.TIPOS_CONTATO_OPCOES)
    if valor_atual and all(v != valor_atual for v, _ in opcoes):
        opcoes.insert(0, (valor_atual, valor_atual))
    return opcoes


@router.get("")
def listar_fornecedores(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.FornecedoresFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    return render(
        request,
        "fornecedores/lista.html",
        {
            "titulo_pagina": "Fornecedores",
            "itens": itens,
            "total": total,
            "filtros": filtros,
            "url_proxima": _url_proxima_pagina(filtros, 0, total),
        },
        parcial="fornecedores/_tabela.html",
    )


@router.get("/linhas")
def linhas_fornecedores(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.FornecedoresFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "fornecedores/_linhas.html",
        {
            "itens": itens,
            "url_proxima": _url_proxima_pagina(filtros, offset, total),
        },
    )


@router.get("/novo")
def novo_fornecedor(request: Request) -> Response:
    return render(
        request,
        "fornecedores/_form.html",
        {
            "titulo_modal": "Novo fornecedor",
            "acao": "/fornecedores",
            "form": _dados_form_fornecedor(),
            "erros": {},
            "opcoes_tipo": _opcoes_tipo_contato(),
        },
    )


@router.post("")
def criar_fornecedor(
    request: Request,
    nome: str = Form(default=""),
    telefone: str = Form(default=""),
    tipo_contato: str = Form(default=""),
    endereco: str = Form(default=""),
    observacoes: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "nome": nome,
        "telefone": telefone,
        "tipo_contato": tipo_contato,
        "endereco": endereco,
        "observacoes": observacoes,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.FornecedorEntrada(**form_dados)
        fornecedor = svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "fornecedores/_form.html",
            {
                "titulo_modal": "Novo fornecedor",
                "acao": "/fornecedores",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                "opcoes_tipo": _opcoes_tipo_contato(tipo_contato),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "fornecedores/_form.html",
            {
                "titulo_modal": "Novo fornecedor",
                "acao": "/fornecedores",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                "opcoes_tipo": _opcoes_tipo_contato(tipo_contato),
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Fornecedor '{fornecedor.nome}' cadastrado!",
        eventos={"atualizarLista": True},
    )


@router.get("/{fornecedor_id}/editar")
def editar_fornecedor(request: Request, fornecedor_id: int, db: Session = Depends(get_db)) -> Response:
    fornecedor = svc.obter(db, fornecedor_id)
    return render(
        request,
        "fornecedores/_form.html",
        {
            "titulo_modal": f"Editar fornecedor — {fornecedor.nome}",
            "acao": f"/fornecedores/{fornecedor.id}",
            "form": _dados_form_fornecedor(fornecedor),
            "erros": {},
            "opcoes_tipo": _opcoes_tipo_contato(fornecedor.tipo_contato or ""),
        },
    )


@router.post("/{fornecedor_id}")
def atualizar_fornecedor(
    request: Request,
    fornecedor_id: int,
    nome: str = Form(default=""),
    telefone: str = Form(default=""),
    tipo_contato: str = Form(default=""),
    endereco: str = Form(default=""),
    observacoes: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    atual = svc.obter(db, fornecedor_id)
    form_dados = {
        "nome": nome,
        "telefone": telefone,
        "tipo_contato": tipo_contato,
        "endereco": endereco,
        "observacoes": observacoes,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.FornecedorEntrada(**form_dados)
        fornecedor = svc.atualizar(db, fornecedor_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "fornecedores/_form.html",
            {
                "titulo_modal": f"Editar fornecedor — {atual.nome}",
                "acao": f"/fornecedores/{fornecedor_id}",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                "opcoes_tipo": _opcoes_tipo_contato(tipo_contato),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "fornecedores/_form.html",
            {
                "titulo_modal": f"Editar fornecedor — {atual.nome}",
                "acao": f"/fornecedores/{fornecedor_id}",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                "opcoes_tipo": _opcoes_tipo_contato(tipo_contato),
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Fornecedor '{fornecedor.nome}' atualizado!",
        eventos={"atualizarLista": True, "atualizarOffcanvas": {"url": f"/fornecedores/{fornecedor.id}"}},
    )


@router.post("/{fornecedor_id}/alternar-ativo")
def alternar_ativo_fornecedor(fornecedor_id: int, db: Session = Depends(get_db)) -> Response:
    fornecedor = svc.alternar_ativo(db, fornecedor_id)
    acao = "reativado" if fornecedor.ativo else "desativado"
    resp = Response(status_code=200)
    toast(resp, f"Fornecedor '{fornecedor.nome}' {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", {"url": f"/fornecedores/{fornecedor.id}"})
    return resp


@router.post("/{fornecedor_id}/excluir")
def excluir_fornecedor(fornecedor_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, fornecedor_id)
    resp = Response(status_code=200)
    toast(resp, "Fornecedor excluído com sucesso.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    return resp


@router.get("/{fornecedor_id}/despesas")
def despesas_fornecedor(
    request: Request,
    fornecedor_id: int,
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    despesas, total = svc.listar_despesas_fornecedor(
        db, fornecedor_id, offset=offset, limite=svc.LIMITE_DESPESAS_DETALHE
    )
    proximo = offset + svc.LIMITE_DESPESAS_DETALHE
    url_proxima = (
        f"/fornecedores/{fornecedor_id}/despesas?offset={proximo}" if proximo < total else None
    )
    return render(
        request,
        "fornecedores/_despesas_linhas.html",
        {"despesas": despesas, "url_proxima": url_proxima},
    )


@router.get("/{fornecedor_id}")
def detalhe_fornecedor(request: Request, fornecedor_id: int, db: Session = Depends(get_db)) -> Response:
    return render(request, "fornecedores/_detalhe.html", svc.obter_detalhe(db, fornecedor_id))
