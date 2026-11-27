"""Rotas do módulo PDV (esqueleto — Parte 5)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/pdv", tags=["pdv"])


@router.get("")
def pagina_pdv(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "PDV — Nova Venda",
            "icone": "bi-cart-plus",
            "descricao": "O Ponto de Venda com carrinho, atalhos F2/F4 e pagamento flexível será entregue na Parte 5.",
        },
    )
