"""Rotas do módulo Central de Pedidos (listagem na Parte 6; recibo na Parte 5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.vendas import obter_venda_detalhada
from app.web import render

router = APIRouter(prefix="/pedidos", tags=["pedidos"])


@router.get("")
def listar_pedidos(request: Request) -> Response:
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Pedidos",
            "icone": "bi-receipt-cutoff",
            "descricao": "A central de pedidos com edição, entregas, cancelamento e filtros será entregue na Parte 6.",
        },
    )


@router.get("/{venda_id}/recibo")
def recibo_pedido(venda_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    """Página HTML limpa e estilizada para impressão do recibo do pedido (A4 ou 80mm)."""
    detalhe = obter_venda_detalhada(db, venda_id)
    tem_desconto_item = any(it.desconto_cent > 0 for it in detalhe["itens"])
    return render(
        request,
        "pedidos/recibo.html",
        {
            "detalhe": detalhe,
            "tem_desconto_item": tem_desconto_item,
        },
    )
