"""Rotas do módulo Dashboard Executivo (GET / e GET /dashboard/conteudo)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import dashboard as svc_dash
from app.web import render

router = APIRouter(tags=["dashboard"])


def _url_sincronizada(
    preset: str,
    inicio: str,
    fim: str,
    regime: str,
    aba: str,
) -> str:
    """Monta URL limpa de `/` refletindo os filtros ativos do dashboard."""
    params: dict[str, str] = {}
    if preset != "mes_atual":
        params["preset"] = preset
    if preset == "personalizado":
        if inicio:
            params["inicio"] = inicio
        if fim:
            params["fim"] = fim
    if regime != "competencia":
        params["regime"] = regime
    if aba != "vendas":
        params["aba"] = aba
    if not params:
        return "/"
    return f"/?{urlencode(params)}"


def _url_conteudo(
    preset: str,
    inicio: str,
    fim: str,
    regime: str,
    aba: str,
) -> str:
    params: dict[str, str] = {
        "preset": preset,
        "regime": regime,
        "aba": aba,
    }
    if preset == "personalizado":
        if inicio:
            params["inicio"] = inicio
        if fim:
            params["fim"] = fim
    return f"/dashboard/conteudo?{urlencode(params)}"


def _montar_contexto(
    db: Session,
    *,
    preset: str,
    inicio: str | None,
    fim: str | None,
    regime: str,
    aba: str,
) -> tuple[dict[str, object], str]:
    dados = svc_dash.carregar_dashboard(
        db,
        preset=preset,
        inicio=inicio,
        fim=fim,
        regime=regime,
        aba=aba,
    )
    periodo = dados["periodo"]
    url_sync = _url_sincronizada(
        dados["preset"],
        periodo["inicio"],
        periodo["fim"],
        dados["regime"],
        dados["aba"],
    )
    contexto: dict[str, object] = {
        "titulo_pagina": "Dashboard",
        "url_conteudo": _url_conteudo,
        "url_sync": url_sync,
        **dados,
    }
    return contexto, url_sync


@router.get("/")
def dashboard_pagina(
    request: Request,
    preset: str = Query(default="mes_atual"),
    inicio: str | None = Query(default=None),
    fim: str | None = Query(default=None),
    regime: str = Query(default="competencia"),
    aba: str = Query(default="vendas"),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza o dashboard executivo completo."""
    contexto, _ = _montar_contexto(
        db,
        preset=preset,
        inicio=inicio,
        fim=fim,
        regime=regime,
        aba=aba,
    )
    return render(
        request,
        "dashboard/pagina.html",
        contexto,
        parcial="dashboard/_conteudo.html",
    )


@router.get("/dashboard/conteudo")
def dashboard_conteudo(
    request: Request,
    preset: str = Query(default="mes_atual"),
    inicio: str | None = Query(default=None),
    fim: str | None = Query(default=None),
    regime: str = Query(default="competencia"),
    aba: str = Query(default="vendas"),
    db: Session = Depends(get_db),
) -> Response:
    """Parcial HTMX do dashboard sincronizada com a URL principal."""
    contexto, url_sync = _montar_contexto(
        db,
        preset=preset,
        inicio=inicio,
        fim=fim,
        regime=regime,
        aba=aba,
    )
    resp = render(request, "dashboard/_conteudo.html", contexto)
    resp.headers["HX-Push-Url"] = url_sync
    return resp
