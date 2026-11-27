"""Rotas do módulo Fornecedores (esqueleto — Parte 4)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/fornecedores", tags=["fornecedores"])


@router.get("")
def listar_fornecedores(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Fornecedores",
            "icone": "bi-truck",
            "descricao": "O cadastro de fornecedores e contatos será entregue na Parte 4.",
        },
    )
