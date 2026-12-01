"""Rotas de Contas Bancárias (/financeiro/contas) com saldo atual e extrato."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services import contas as svc
from app.services import financeiro as svc_fin
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.web import (
    adicionar_hx_trigger,
    centavos_input,
    fechar_modal,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/financeiro/contas", tags=["contas"])


def _url_proxima(filtros: svc.ContasFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {"q": filtros.q, "ativo": filtros.ativo, "offset": proximo}
    return f"/financeiro/contas/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


def _enriquecer_saldos(db: Session, contas_lista: list) -> tuple[list[dict[str, object]], int]:
    resumos = svc_fin.resumo_contas_bancarias(db, incluir_inativas=True)
    mapa = {r["id"]: r for r in resumos}
    total_ativas = sum(r["saldo_atual_cent"] for r in resumos if r["ativo"])
    itens = [
        {
            "conta": c,
            "saldo_atual_cent": mapa[c.id]["saldo_atual_cent"] if c.id in mapa else c.saldo_inicial_cent,
            "entradas_cent": mapa[c.id]["entradas_cent"] if c.id in mapa else 0,
            "saidas_cent": mapa[c.id]["saidas_cent"] if c.id in mapa else 0,
            "qtd_movimentos": mapa[c.id]["qtd_movimentos"] if c.id in mapa else 0,
        }
        for c in contas_lista
    ]
    return itens, total_ativas


def _dados_form(conta=None) -> dict[str, object]:
    if conta is None:
        return {
            "nome": "",
            "banco": "",
            "titular": "",
            "chave_pix": "",
            "saldo_inicial_cent": "0,00",
            "saldo_inicial_em": "",
            "ativo": True,
        }
    return {
        "nome": conta.nome,
        "banco": conta.banco or "",
        "titular": conta.titular or "",
        "chave_pix": conta.chave_pix or "",
        "saldo_inicial_cent": centavos_input(conta.saldo_inicial_cent),
        "saldo_inicial_em": conta.saldo_inicial_em or "",
        "ativo": bool(conta.ativo),
    }


@router.get("")
def listar_contas(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.ContasFiltro(q=q, ativo=ativo)
    contas_lista, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    itens, saldo_total_ativas = _enriquecer_saldos(db, contas_lista)
    return render(
        request,
        "contas/lista.html",
        {
            "titulo_pagina": "Contas Bancárias",
            "itens": itens,
            "total": total,
            "saldo_total_ativas_cent": saldo_total_ativas,
            "filtros": filtros,
            "url_proxima": _url_proxima(filtros, 0, total),
        },
        parcial="contas/_tabela.html",
    )


@router.get("/linhas")
def linhas_contas(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.ContasFiltro(q=q, ativo=ativo)
    contas_lista, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    itens, _ = _enriquecer_saldos(db, contas_lista)
    return render(
        request,
        "contas/_linhas.html",
        {"itens": itens, "url_proxima": _url_proxima(filtros, offset, total)},
    )


@router.get("/novo")
def nova_conta(request: Request) -> Response:
    return render(
        request,
        "contas/_form.html",
        {
            "titulo_modal": "Nova conta bancária",
            "acao": "/financeiro/contas",
            "form": _dados_form(),
            "erros": {},
        },
    )


@router.post("")
def criar_conta(
    request: Request,
    nome: str = Form(default=""),
    banco: str = Form(default=""),
    titular: str = Form(default=""),
    chave_pix: str = Form(default=""),
    saldo_inicial_cent: str = Form(default="0,00"),
    saldo_inicial_em: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "nome": nome,
        "banco": banco,
        "titular": titular,
        "chave_pix": chave_pix,
        "saldo_inicial_cent": saldo_inicial_cent,
        "saldo_inicial_em": saldo_inicial_em,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.ContaBancariaEntrada(**form_dados)
        conta = svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "contas/_form.html",
            {
                "titulo_modal": "Nova conta bancária",
                "acao": "/financeiro/contas",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "contas/_form.html",
            {
                "titulo_modal": "Nova conta bancária",
                "acao": "/financeiro/contas",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Conta '{conta.nome}' cadastrada!",
        eventos={"atualizarLista": True},
    )


@router.get("/{conta_id}/editar")
def editar_conta(request: Request, conta_id: int, db: Session = Depends(get_db)) -> Response:
    conta = svc.obter(db, conta_id)
    return render(
        request,
        "contas/_form.html",
        {
            "titulo_modal": f"Editar conta — {conta.nome}",
            "acao": f"/financeiro/contas/{conta.id}",
            "form": _dados_form(conta),
            "erros": {},
        },
    )


@router.get("/{conta_id}/extrato")
def extrato_conta_route(
    request: Request,
    conta_id: int,
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    dados = svc_fin.extrato_conta(db, conta_id, inicio=inicio or None, fim=fim or None)
    return render(
        request,
        "contas/extrato.html",
        {
            "titulo_pagina": f"Extrato — {dados['conta'].nome}",
            "extrato": dados,
        },
        parcial="contas/_extrato_conteudo.html",
    )


@router.post("/{conta_id}")
def atualizar_conta(
    request: Request,
    conta_id: int,
    nome: str = Form(default=""),
    banco: str = Form(default=""),
    titular: str = Form(default=""),
    chave_pix: str = Form(default=""),
    saldo_inicial_cent: str = Form(default="0,00"),
    saldo_inicial_em: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    atual = svc.obter(db, conta_id)
    form_dados = {
        "nome": nome,
        "banco": banco,
        "titular": titular,
        "chave_pix": chave_pix,
        "saldo_inicial_cent": saldo_inicial_cent,
        "saldo_inicial_em": saldo_inicial_em,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.ContaBancariaEntrada(**form_dados)
        conta = svc.atualizar(db, conta_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "contas/_form.html",
            {
                "titulo_modal": f"Editar conta — {atual.nome}",
                "acao": f"/financeiro/contas/{conta_id}",
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "contas/_form.html",
            {
                "titulo_modal": f"Editar conta — {atual.nome}",
                "acao": f"/financeiro/contas/{conta_id}",
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Conta '{conta.nome}' atualizada!",
        eventos={"atualizarLista": True, "atualizarOffcanvas": {"url": f"/financeiro/contas/{conta.id}"}},
    )


@router.post("/{conta_id}/alternar-ativo")
def alternar_ativo_conta(conta_id: int, db: Session = Depends(get_db)) -> Response:
    conta = svc.alternar_ativo(db, conta_id)
    acao = "reativada" if conta.ativo else "desativada"
    resp = Response(status_code=200)
    toast(resp, f"Conta '{conta.nome}' {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", {"url": f"/financeiro/contas/{conta.id}"})
    return resp


@router.post("/{conta_id}/excluir")
def excluir_conta(conta_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, conta_id)
    resp = Response(status_code=200)
    toast(resp, "Conta bancária excluída.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    return resp


@router.get("/{conta_id}")
def detalhe_conta(
    request: Request,
    conta_id: int,
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    detalhe = svc.obter_detalhe(db, conta_id)
    detalhe["extrato"] = svc_fin.extrato_conta(db, conta_id, inicio=inicio or None, fim=fim or None)
    return render(request, "contas/_detalhe.html", detalhe)
