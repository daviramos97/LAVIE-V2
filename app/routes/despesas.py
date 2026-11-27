"""Rotas do módulo Despesas (esqueleto — Parte 7)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/despesas", tags=["despesas"])


@router.get("")
def listar_despesas(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Despesas",
            "icone": "bi-wallet2",
            "descricao": "O lançamento e gestão de despesas únicas, parceladas e fixas será entregue na Parte 7.",
        },
    )
