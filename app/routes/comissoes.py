"""Rotas do módulo Comissões (esqueleto — Parte 8)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/comissoes", tags=["comissoes"])


@router.get("")
def listar_comissoes(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Comissões",
            "icone": "bi-percent",
            "descricao": "A prévia, fechamento e reabertura de comissões por vendedor serão entregues na Parte 8.",
        },
    )
