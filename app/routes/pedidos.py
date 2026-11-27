"""Rotas do módulo Central de Pedidos (esqueleto — Parte 6)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/pedidos", tags=["pedidos"])


@router.get("")
def listar_pedidos(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Pedidos",
            "icone": "bi-receipt-cutoff",
            "descricao": "A central de pedidos com edição, entregas, cancelamento e recibo imprimível será entregue na Parte 6.",
        },
    )
