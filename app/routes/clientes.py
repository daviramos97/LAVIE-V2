"""Rotas do módulo Clientes (lista infinita, modal, duplicados e detalhe offcanvas)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services import clientes as svc
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.util.texto import formatar_cpf, formatar_telefone
from app.web import adicionar_hx_trigger, fechar_modal, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/clientes", tags=["clientes"])


def _url_proxima_pagina(filtros: svc.ClientesFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {"q": filtros.q, "offset": proximo}
    return f"/clientes/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


def _dados_form_cliente(cliente=None) -> dict[str, object]:
    if cliente is None:
        return {
            "nome": "",
            "telefone": "",
            "cpf": "",
            "data_nascimento": "",
            "cep": "",
            "endereco": "",
            "bairro": "",
            "cidade": "",
            "estado": "",
            "observacoes": "",
        }
    return {
        "nome": cliente.nome,
        "telefone": formatar_telefone(cliente.telefone),
        "cpf": formatar_cpf(cliente.cpf),
        "data_nascimento": cliente.data_nascimento or "",
        "cep": cliente.cep or "",
        "endereco": cliente.endereco or "",
        "bairro": cliente.bairro or "",
        "cidade": cliente.cidade or "",
        "estado": cliente.estado or "",
        "observacoes": cliente.observacoes or "",
    }


@router.get("")
def listar_clientes(
    request: Request,
    q: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.ClientesFiltro(q=q)
    itens, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    return render(
        request,
        "clientes/lista.html",
        {
            "titulo_pagina": "Clientes",
            "itens": itens,
            "total": total,
            "filtros": filtros,
            "url_proxima": _url_proxima_pagina(filtros, 0, total),
        },
        parcial="clientes/_tabela.html",
    )


@router.get("/linhas")
def linhas_clientes(
    request: Request,
    q: str = Query(default=""),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.ClientesFiltro(q=q)
    itens, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "clientes/_linhas.html",
        {
            "itens": itens,
            "url_proxima": _url_proxima_pagina(filtros, offset, total),
        },
    )


@router.get("/verificar-duplicado")
def verificar_duplicado(
    request: Request,
    telefone: str = Query(default=""),
    cpf: str = Query(default=""),
    ignorar_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    duplicados = svc.buscar_possiveis_duplicados(
        db, telefone=telefone, cpf=cpf, ignorar_id=ignorar_id
    )
    return render(request, "clientes/_aviso_duplicado.html", {"duplicados": duplicados})


@router.get("/novo")
def novo_cliente(request: Request) -> Response:
    return render(
        request,
        "clientes/_form.html",
        {
            "titulo_modal": "Novo cliente",
            "acao": "/clientes",
            "cliente_id": None,
            "form": _dados_form_cliente(),
            "erros": {},
            "duplicados": [],
        },
    )


@router.post("")
def criar_cliente(
    request: Request,
    nome: str = Form(default=""),
    telefone: str = Form(default=""),
    cpf: str = Form(default=""),
    data_nascimento: str = Form(default=""),
    cep: str = Form(default=""),
    endereco: str = Form(default=""),
    bairro: str = Form(default=""),
    cidade: str = Form(default=""),
    estado: str = Form(default=""),
    observacoes: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "nome": nome,
        "telefone": telefone,
        "cpf": cpf,
        "data_nascimento": data_nascimento,
        "cep": cep,
        "endereco": endereco,
        "bairro": bairro,
        "cidade": cidade,
        "estado": estado,
        "observacoes": observacoes,
    }
    try:
        entrada = svc.ClienteEntrada(**form_dados)
        duplicados = svc.buscar_possiveis_duplicados(db, telefone=entrada.telefone, cpf=entrada.cpf)
        cliente = svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "clientes/_form.html",
            {
                "titulo_modal": "Novo cliente",
                "acao": "/clientes",
                "cliente_id": None,
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                "duplicados": svc.buscar_possiveis_duplicados(db, telefone=telefone, cpf=cpf),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "clientes/_form.html",
            {
                "titulo_modal": "Novo cliente",
                "acao": "/clientes",
                "cliente_id": None,
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                "duplicados": [],
            },
            mensagem_toast=exc.mensagem,
        )

    msg = f"Cliente '{cliente.nome}' cadastrado!"
    tipo_toast = "sucesso"
    if duplicados:
        msg = f"Cliente '{cliente.nome}' cadastrado (atenção: já existe outro cadastro com mesmo telefone/CPF)."
        tipo_toast = "aviso"
    return fechar_modal(mensagem=msg, tipo=tipo_toast, eventos={"atualizarLista": True})


@router.get("/{cliente_id}/editar")
def editar_cliente(request: Request, cliente_id: int, db: Session = Depends(get_db)) -> Response:
    cliente = svc.obter(db, cliente_id)
    return render(
        request,
        "clientes/_form.html",
        {
            "titulo_modal": f"Editar cliente — {cliente.nome}",
            "acao": f"/clientes/{cliente.id}",
            "cliente_id": cliente.id,
            "form": _dados_form_cliente(cliente),
            "erros": {},
            "duplicados": svc.buscar_possiveis_duplicados(
                db, telefone=cliente.telefone, cpf=cliente.cpf, ignorar_id=cliente.id
            ),
        },
    )


@router.post("/{cliente_id}")
def atualizar_cliente(
    request: Request,
    cliente_id: int,
    nome: str = Form(default=""),
    telefone: str = Form(default=""),
    cpf: str = Form(default=""),
    data_nascimento: str = Form(default=""),
    cep: str = Form(default=""),
    endereco: str = Form(default=""),
    bairro: str = Form(default=""),
    cidade: str = Form(default=""),
    estado: str = Form(default=""),
    observacoes: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    cliente_atual = svc.obter(db, cliente_id)
    form_dados = {
        "nome": nome,
        "telefone": telefone,
        "cpf": cpf,
        "data_nascimento": data_nascimento,
        "cep": cep,
        "endereco": endereco,
        "bairro": bairro,
        "cidade": cidade,
        "estado": estado,
        "observacoes": observacoes,
    }
    try:
        entrada = svc.ClienteEntrada(**form_dados)
        cliente = svc.atualizar(db, cliente_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "clientes/_form.html",
            {
                "titulo_modal": f"Editar cliente — {cliente_atual.nome}",
                "acao": f"/clientes/{cliente_id}",
                "cliente_id": cliente_id,
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                "duplicados": svc.buscar_possiveis_duplicados(
                    db, telefone=telefone, cpf=cpf, ignorar_id=cliente_id
                ),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "clientes/_form.html",
            {
                "titulo_modal": f"Editar cliente — {cliente_atual.nome}",
                "acao": f"/clientes/{cliente_id}",
                "cliente_id": cliente_id,
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                "duplicados": [],
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Cliente '{cliente.nome}' atualizado!",
        eventos={"atualizarLista": True, "atualizarOffcanvas": {"url": f"/clientes/{cliente.id}"}},
    )


@router.post("/{cliente_id}/excluir")
def excluir_cliente(cliente_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, cliente_id)
    resp = Response(status_code=200)
    toast(resp, "Cliente excluído com sucesso.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    return resp


@router.get("/{cliente_id}")
def detalhe_cliente(request: Request, cliente_id: int, db: Session = Depends(get_db)) -> Response:
    return render(request, "clientes/_detalhe.html", svc.obter_detalhe(db, cliente_id))
