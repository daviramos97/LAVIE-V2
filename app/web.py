"""Helpers da camada web: Jinja2, filtros de formatação, HTMX e toasts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from fastapi.templating import Jinja2Templates

from app.enums import rotulo
from app.util.datas import formatar_data, formatar_data_hora, formatar_pedido
from app.util.dinheiro import brl

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["brl"] = brl
templates.env.filters["data"] = formatar_data
templates.env.filters["data_hora"] = formatar_data_hora
templates.env.filters["pedido"] = formatar_pedido
templates.env.filters["rotulo"] = rotulo


def eh_htmx(request: Request) -> bool:
    """Retorna True se a requisição veio do HTMX (header HX-Request)."""
    return request.headers.get("HX-Request", "").lower() == "true"


def render(
    request: Request,
    nome_template: str,
    contexto: dict[str, Any] | None = None,
    status: int = 200,
) -> Response:
    """Renderiza um template Jinja2 com o contexto fornecido."""
    dados = dict(contexto) if contexto else {}
    return templates.TemplateResponse(
        request=request,
        name=nome_template,
        context=dados,
        status_code=status,
    )


def toast(response: Response, mensagem: str, tipo: str = "sucesso") -> Response:
    """Adiciona evento de toast no header HX-Trigger (preservando eventos existentes)."""
    atual = response.headers.get("HX-Trigger")
    payload: dict[str, Any] = {}
    if atual:
        try:
            carregado = json.loads(atual)
            if isinstance(carregado, dict):
                payload = carregado
        except json.JSONDecodeError:
            payload = {atual: True}

    payload["mostrarToast"] = {"mensagem": mensagem, "tipo": tipo}
    response.headers["HX-Trigger"] = json.dumps(payload, ensure_ascii=False)
    return response
