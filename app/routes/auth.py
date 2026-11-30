"""Rotas de autenticação: login (senha única) e logout."""

from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.db import get_db
from app.erros import RegraNegocioError
from app.routes.sistema import _solicitar_encerramento_servidor
from app.services.auth import autenticar_senha, segundos_bloqueio
from app.web import render

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])


def _chave_cliente(request: Request) -> str:
    return request.client.host if request.client else "local"


@router.get("/login")
def pagina_login(request: Request) -> Response:
    """Exibe a tela de login ou redireciona para o início se já autenticado."""
    if request.session.get("autenticado"):
        return RedirectResponse(url="/", status_code=303)
    restantes = segundos_bloqueio(_chave_cliente(request))
    erro = (
        f"Muitas tentativas incorretas. Aguarde {restantes}s para tentar novamente."
        if restantes > 0
        else None
    )
    return render(request, "auth/login.html", {"erro": erro})


@router.post("/login")
def entrar(
    request: Request,
    senha: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    """Autentica a senha única e inicia cookie de sessão."""
    chave = _chave_cliente(request)
    try:
        autenticar_senha(db, senha, chave_cliente=chave)
    except RegraNegocioError as exc:
        status = 429 if segundos_bloqueio(chave) > 0 else 401
        return render(
            request,
            "auth/login.html",
            {"erro": exc.mensagem},
            status=status,
        )

    request.session.clear()
    request.session["autenticado"] = True
    return RedirectResponse(url="/", status_code=303)


@router.get("/sair")
def sair(request: Request) -> Response:
    """Encerra a sessão do usuário e redireciona para o login."""
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@router.post("/sair-e-fechar")
def sair_e_fechar(request: Request) -> JSONResponse:
    """Encerra a sessão, sincroniza o Drive e fecha o aplicativo desktop."""
    request.session.clear()

    gerenciador = getattr(request.app.state, "sync_manager", None)
    resultado_sync: dict[str, Any] | None = None
    if gerenciador is not None:
        resultado_sync = gerenciador.encerrar()

    tem_launcher = bool(
        getattr(request.app.state, "launcher_token", "") or os.getenv("LAUNCHER_TOKEN", "").strip()
    )
    bg = BackgroundTask(_solicitar_encerramento_servidor, request.app) if tem_launcher else None
    logger.info("Saída e encerramento solicitados pelo usuário (launcher=%s).", tem_launcher)
    return JSONResponse(
        {"ok": True, "encerrando": tem_launcher, "sync": resultado_sync},
        background=bg,
    )
