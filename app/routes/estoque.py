"""Rotas do módulo Estoque (esqueleto — Parte 4)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/estoque", tags=["estoque"])


@router.get("")
def listar_estoque(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Estoque",
            "icone": "bi-boxes",
            "descricao": "As entradas, ajustes e histórico de movimentações de estoque serão entregues na Parte 4.",
        },
    )
