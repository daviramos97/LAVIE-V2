"""Rotas do módulo Vendedores (esqueleto — Parte 4)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/vendedores", tags=["vendedores"])


@router.get("")
def listar_vendedores(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Vendedores",
            "icone": "bi-person-badge",
            "descricao": "O cadastro de vendedores e percentuais de comissão será entregue na Parte 4.",
        },
    )
