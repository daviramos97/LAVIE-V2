"""Rotas do módulo Clientes (esqueleto — Parte 4)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/clientes", tags=["clientes"])


@router.get("")
def listar_clientes(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Clientes",
            "icone": "bi-people",
            "descricao": "O cadastro e histórico de compras dos clientes será entregue na Parte 4.",
        },
    )
