"""Rotas do módulo Dashboard Executivo (GET / e GET /dashboard/conteudo)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import dashboard as svc_dash
from app.web import render

router = APIRouter(tags=["dashboard"])

COOKIE_FILTROS_DASHBOARD = "lavie_dashboard_filtros"
_COOKIE_MAX_AGE = 365 * 24 * 60 * 60
_CHAVES_COOKIE = ("preset", "inicio", "fim", "regime", "aba")


def _ler_filtros_cookie(request: Request) -> dict[str, str]:
    """Lê os últimos filtros do dashboard salvos em cookie."""
    bruto = request.cookies.get(COOKIE_FILTROS_DASHBOARD, "")
    if not bruto:
        return {}
    pares = parse_qs(bruto, keep_blank_values=False)
    return {
        chave: valores[0]
        for chave in _CHAVES_COOKIE
        if (valores := pares.get(chave)) and valores[0]
    }


def _resolver_filtros(
    request: Request,
    *,
    preset: str | None,
    inicio: str | None,
    fim: str | None,
    regime: str | None,
    aba: str | None,
) -> tuple[str, str | None, str | None, str, str, bool]:
    """Combina parâmetros explícitos da URL com o último filtro salvo em cookie."""
    tem_explicitos = any(v is not None for v in (preset, inicio, fim, regime, aba))
    salvos = _ler_filtros_cookie(request)

    preset_efetivo = svc_dash.normalizar_preset(
        preset if preset is not None else salvos.get("preset")
    )
    regime_efetivo = svc_dash.normalizar_regime(
        regime if regime is not None else salvos.get("regime")
    )
    aba_efetivo = svc_dash.normalizar_aba(
        aba if aba is not None else salvos.get("aba")
    )

    if preset_efetivo == "personalizado":
        inicio_efetivo = inicio if inicio is not None else salvos.get("inicio")
        fim_efetivo = fim if fim is not None else salvos.get("fim")
    else:
        inicio_efetivo = None
        fim_efetivo = None

    return (
        preset_efetivo,
        inicio_efetivo,
        fim_efetivo,
        regime_efetivo,
        aba_efetivo,
        tem_explicitos,
    )


def _salvar_filtros_cookie(response: Response, contexto: dict[str, Any]) -> None:
    """Persiste os filtros ativos do dashboard em cookie para futuras visitas."""
    preset = str(contexto["preset"])
    params: dict[str, str] = {
        "preset": preset,
        "regime": str(contexto["regime"]),
        "aba": str(contexto["aba"]),
    }
    if preset == "personalizado":
        periodo = contexto["periodo"]
        if periodo.get("inicio"):
            params["inicio"] = str(periodo["inicio"])
        if periodo.get("fim"):
            params["fim"] = str(periodo["fim"])

    response.set_cookie(
        key=COOKIE_FILTROS_DASHBOARD,
        value=urlencode(params),
        max_age=_COOKIE_MAX_AGE,
        path="/",
        samesite="lax",
        httponly=True,
    )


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
) -> tuple[dict[str, Any], str]:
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
    contexto: dict[str, Any] = {
        "titulo_pagina": "Dashboard",
        "url_conteudo": _url_conteudo,
        "url_sync": url_sync,
        **dados,
    }
    return contexto, url_sync


@router.get("/")
def dashboard_pagina(
    request: Request,
    preset: str | None = Query(default=None),
    inicio: str | None = Query(default=None),
    fim: str | None = Query(default=None),
    regime: str | None = Query(default=None),
    aba: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza o dashboard executivo completo."""
    preset_ef, inicio_ef, fim_ef, regime_ef, aba_ef, tem_explicitos = _resolver_filtros(
        request,
        preset=preset,
        inicio=inicio,
        fim=fim,
        regime=regime,
        aba=aba,
    )
    contexto, _ = _montar_contexto(
        db,
        preset=preset_ef,
        inicio=inicio_ef,
        fim=fim_ef,
        regime=regime_ef,
        aba=aba_ef,
    )
    resp = render(
        request,
        "dashboard/pagina.html",
        contexto,
        parcial="dashboard/_conteudo.html",
    )
    if tem_explicitos:
        _salvar_filtros_cookie(resp, contexto)
    return resp


@router.get("/dashboard/conteudo")
def dashboard_conteudo(
    request: Request,
    preset: str | None = Query(default=None),
    inicio: str | None = Query(default=None),
    fim: str | None = Query(default=None),
    regime: str | None = Query(default=None),
    aba: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Parcial HTMX do dashboard sincronizada com a URL principal."""
    preset_ef, inicio_ef, fim_ef, regime_ef, aba_ef, tem_explicitos = _resolver_filtros(
        request,
        preset=preset,
        inicio=inicio,
        fim=fim,
        regime=regime,
        aba=aba,
    )
    contexto, url_sync = _montar_contexto(
        db,
        preset=preset_ef,
        inicio=inicio_ef,
        fim=fim_ef,
        regime=regime_ef,
        aba=aba_ef,
    )
    resp = render(request, "dashboard/_conteudo.html", contexto)
    resp.headers["HX-Push-Url"] = url_sync
    if tem_explicitos:
        _salvar_filtros_cookie(resp, contexto)
    return resp
