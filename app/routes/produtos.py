"""Rotas do módulo Produtos (esqueleto — Parte 4)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/produtos", tags=["produtos"])


@router.get("")
def listar_produtos(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Produtos",
            "icone": "bi-box-seam",
            "descricao": "O cadastro de fragrâncias, preços e reajuste em massa será entregue na Parte 4.",
        },
    )
