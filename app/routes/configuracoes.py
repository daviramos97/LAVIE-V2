"""Rotas do módulo Configurações (esqueleto — Parte 11)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/config", tags=["configuracoes"])


@router.get("")
def configuracoes(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Configurações",
            "icone": "bi-gear",
            "descricao": "As configurações da empresa, alteração de senha e parâmetros padrão serão entregues na Parte 11.",
        },
    )
