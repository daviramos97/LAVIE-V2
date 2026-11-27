"""Rotas do módulo Custos Fixos (esqueleto — Parte 7)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.web import render

router = APIRouter(prefix="/custos-fixos", tags=["custos_fixos"])


@router.get("")
def listar_custos_fixos(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Custos Fixos",
            "icone": "bi-calendar-repeat",
            "descricao": "O controle de custos fixos mensais e geração automática de despesas será entregue na Parte 7.",
        },
    )
