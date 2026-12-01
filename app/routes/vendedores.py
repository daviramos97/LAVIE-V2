"""Rotas do módulo Vendedores (lista, modal, ativar/desativar, detalhe e link de comissões)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services import vendedores as svc
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.util.datas import competencia, hoje
from app.util.texto import formatar_cpf, formatar_telefone
from app.web import adicionar_hx_trigger, fechar_modal, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/vendedores", tags=["vendedores"])


def _url_proxima_pagina(filtros: svc.VendedoresFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {"q": filtros.q, "ativo": filtros.ativo, "offset": proximo}
    return f"/vendedores/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


def _dados_form_vendedor(db: Session, vendedor=None) -> dict[str, object]:
    if vendedor is None:
        return {
            "nome": "",
            "percentual_comissao": svc.comissao_padrao_config(db),
            "telefone": "",
            "cpf": "",
            "data_nascimento": "",
            "cep": "",
            "endereco": "",
            "bairro": "",
            "cidade": "",
            "estado": "",
            "ativo": True,
        }
    return {
        "nome": vendedor.nome,
        "percentual_comissao": f"{vendedor.percentual_comissao:g}".replace(".", ","),
        "telefone": formatar_telefone(vendedor.telefone),
        "cpf": formatar_cpf(vendedor.cpf),
        "data_nascimento": vendedor.data_nascimento or "",
        "cep": vendedor.cep or "",
        "endereco": vendedor.endereco or "",
        "bairro": vendedor.bairro or "",
        "cidade": vendedor.cidade or "",
        "estado": vendedor.estado or "",
        "ativo": bool(vendedor.ativo),
    }


@router.get("")
def listar_vendedores(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.VendedoresFiltro(q=q, ativo=ativo)
    comp = competencia(hoje())
    itens, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO, competencia_ref=comp)
    return render(
        request,
        "vendedores/lista.html",
        {
            "titulo_pagina": "Vendedores",
            "itens": itens,
            "total": total,
            "filtros": filtros,
            "competencia_atual": comp,
            "url_proxima": _url_proxima_pagina(filtros, 0, total),
        },
        parcial="vendedores/_tabela.html",
    )


@router.get("/linhas")
def linhas_vendedores(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.VendedoresFiltro(q=q, ativo=ativo)
    itens, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "vendedores/_linhas.html",
        {
            "itens": itens,
            "url_proxima": _url_proxima_pagina(filtros, offset, total),
        },
    )


@router.get("/novo")
def novo_vendedor(request: Request, db: Session = Depends(get_db)) -> Response:
    return render(
        request,
        "vendedores/_form.html",
        {
            "titulo_modal": "Novo vendedor",
            "acao": "/vendedores",
            "form": _dados_form_vendedor(db),
            "erros": {},
        },
    )


@router.post("")
def criar_vendedor(
    request: Request,
    nome: str = Form(default=""),
    percentual_comissao: str = Form(default="31,25"),
    telefone: str = Form(default=""),
    cpf: str = Form(default=""),
    data_nascimento: str = Form(default=""),
    cep: str = Form(default=""),
    endereco: str = Form(default=""),
    bairro: str = Form(default=""),
    cidade: str = Form(default=""),
    estado: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "nome": nome,
        "percentual_comissao": percentual_comissao,
        "telefone": telefone,
        "cpf": cpf,
        "data_nascimento": data_nascimento,
        "cep": cep,
        "endereco": endereco,
        "bairro": bairro,
        "cidade": cidade,
        "estado": estado,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.VendedorEntrada(**form_dados)
        vendedor = svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "vendedores/_form.html",
            {
                "titulo_modal": "Novo vendedor",
                "acao": "/vendedores",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "vendedores/_form.html",
            {
                "titulo_modal": "Novo vendedor",
                "acao": "/vendedores",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Vendedor '{vendedor.nome}' cadastrado!",
        eventos={"atualizarLista": True},
    )


@router.get("/{vendedor_id}/editar")
def editar_vendedor(request: Request, vendedor_id: int, db: Session = Depends(get_db)) -> Response:
    vendedor = svc.obter(db, vendedor_id)
    return render(
        request,
        "vendedores/_form.html",
        {
            "titulo_modal": f"Editar vendedor — {vendedor.nome}",
            "acao": f"/vendedores/{vendedor.id}",
            "form": _dados_form_vendedor(db, vendedor),
            "erros": {},
        },
    )


@router.post("/{vendedor_id}")
def atualizar_vendedor(
    request: Request,
    vendedor_id: int,
    nome: str = Form(default=""),
    percentual_comissao: str = Form(default="31,25"),
    telefone: str = Form(default=""),
    cpf: str = Form(default=""),
    data_nascimento: str = Form(default=""),
    cep: str = Form(default=""),
    endereco: str = Form(default=""),
    bairro: str = Form(default=""),
    cidade: str = Form(default=""),
    estado: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    atual = svc.obter(db, vendedor_id)
    form_dados = {
        "nome": nome,
        "percentual_comissao": percentual_comissao,
        "telefone": telefone,
        "cpf": cpf,
        "data_nascimento": data_nascimento,
        "cep": cep,
        "endereco": endereco,
        "bairro": bairro,
        "cidade": cidade,
        "estado": estado,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.VendedorEntrada(**form_dados)
        vendedor = svc.atualizar(db, vendedor_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "vendedores/_form.html",
            {
                "titulo_modal": f"Editar vendedor — {atual.nome}",
                "acao": f"/vendedores/{vendedor_id}",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "vendedores/_form.html",
            {
                "titulo_modal": f"Editar vendedor — {atual.nome}",
                "acao": f"/vendedores/{vendedor_id}",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Vendedor '{vendedor.nome}' atualizado!",
        eventos={"atualizarLista": True, "atualizarOffcanvas": {"url": f"/vendedores/{vendedor.id}"}},
    )


@router.post("/{vendedor_id}/alternar-ativo")
def alternar_ativo_vendedor(vendedor_id: int, db: Session = Depends(get_db)) -> Response:
    vendedor = svc.alternar_ativo(db, vendedor_id)
    acao = "reativado" if vendedor.ativo else "desativado"
    resp = Response(status_code=200)
    toast(resp, f"Vendedor '{vendedor.nome}' {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", {"url": f"/vendedores/{vendedor.id}"})
    return resp


@router.post("/{vendedor_id}/excluir")
def excluir_vendedor(vendedor_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, vendedor_id)
    resp = Response(status_code=200)
    toast(resp, "Vendedor excluído com sucesso.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    return resp


@router.get("/{vendedor_id}")
def detalhe_vendedor(request: Request, vendedor_id: int, db: Session = Depends(get_db)) -> Response:
    return render(request, "vendedores/_detalhe.html", svc.obter_detalhe(db, vendedor_id))
