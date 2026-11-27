"""Rotas do módulo Financeiro (esqueleto — Parte 8)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/financeiro", tags=["financeiro"])


@router.get("/pagar")
def contas_pagar(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Contas a Pagar",
            "icone": "bi-arrow-up-right-circle",
            "descricao": "O controle de parcelas a pagar e baixa em lote será entregue na Parte 8.",
        },
    )


@router.get("/receber")
def contas_receber(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Contas a Receber",
            "icone": "bi-arrow-down-left-circle",
            "descricao": "O controle de recebimentos de clientes e cobranças será entregue na Parte 8.",
        },
    )


@router.get("/fluxo")
def fluxo_caixa(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Fluxo de Caixa",
            "icone": "bi-cash-stack",
            "descricao": "O fluxo de caixa realizado e projetado será entregue na Parte 8.",
        },
    )
