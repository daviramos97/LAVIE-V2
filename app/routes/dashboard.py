"""Rotas do módulo Dashboard (esqueleto — Parte 9)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(tags=["dashboard"])


@router.get("/")
def dashboard(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Dashboard",
            "icone": "bi-speedometer2",
            "descricao": "Os indicadores de faturamento, despesas, lucro e gráficos interativos serão entregues na Parte 9.",
        },
    )
