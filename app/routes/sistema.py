"""Rotas do módulo Sistema: sincronização Drive, encerramento limpo e integridade."""

from __future__ import annotations

import hmac
import logging
import os
import signal
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask

import app.config
from app.routes._sistema_demo import demo_router
from app.sync import EstadoSync, ler_metadados_sync
from app.web import render, toast

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sistema", tags=["sistema"])
router.include_router(demo_router)


def _obter_contexto_sync(request: Request) -> dict[str, Any]:
    cfg = app.config.settings
    if cfg.modo != "prod":
        return {
            "modo": "dev",
            "estado": EstadoSync.DEV.value,
            "sujo": False,
            "enviando": False,
            "sync_seq": 0,
            "ultimo_envio": None,
            "hora_ultimo_envio": "",
            "ultima_maquina": "",
            "mensagem_erro": None,
            "drive_dir": str(cfg.data_dir),
        }

    gerenciador = getattr(request.app.state, "sync_manager", None)
    if gerenciador is not None:
        return gerenciador.obter_status()

    db_path = Path(getattr(request.app.state, "db_path", cfg.db_path))
    meta = ler_metadados_sync(db_path)
    ultimo = meta.sync_ultimo_envio or None
    hora = ultimo[11:16] if ultimo and len(ultimo) >= 16 else ""
    return {
        "modo": "prod",
        "estado": EstadoSync.SINCRONIZADO.value,
        "sujo": False,
        "enviando": False,
        "sync_seq": meta.sync_seq,
        "ultimo_envio": ultimo,
        "hora_ultimo_envio": hora,
        "ultima_maquina": meta.sync_ultima_maquina,
        "mensagem_erro": None,
        "drive_dir": str(cfg.data_dir),
    }


def _solicitar_encerramento_servidor(fastapi_app: Any) -> None:
    gancho = getattr(fastapi_app.state, "encerrar_servidor", None)
    if callable(gancho):
        gancho()
        return

    servidor = getattr(fastapi_app.state, "uvicorn_server", None)

    def _disparar() -> None:
        if servidor is not None:
            servidor.should_exit = True
            return
        try:
            signal.raise_signal(signal.SIGINT)
        except Exception:
            logger.exception("Falha ao enviar sinal de encerramento limpo ao Uvicorn.")

    timer = threading.Timer(0.15, _disparar)
    timer.daemon = True
    timer.start()


@router.get("/integridade")
def integridade(request: Request) -> Response:
    """Página-esqueleto da verificação de integridade (Parte 11)."""
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Integridade do Banco",
            "icone": "bi-shield-check",
            "descricao": "A verificação completa de invariantes, backup e diagnósticos será entregue na Parte 11.",
        },
    )


@router.get("/sync/status")
def sync_status(request: Request) -> Response:
    """Retorna a pílula de status da sincronização para a barra superior (HTMX)."""
    return render(request, "sistema/_sync_status.html", {"sync": _obter_contexto_sync(request)})


@router.post("/sync/agora")
def sync_agora(request: Request) -> Response:
    """Força envio imediato do snapshot local para o Google Drive (MODO=prod)."""
    if app.config.settings.modo != "prod":
        resp = render(request, "sistema/_sync_status.html", {"sync": _obter_contexto_sync(request)})
        return toast(resp, "Sincronização com o Drive só é ativa em modo produção.", tipo="info")

    gerenciador = getattr(request.app.state, "sync_manager", None)
    if gerenciador is None:
        resp = render(request, "sistema/_sync_status.html", {"sync": _obter_contexto_sync(request)})
        return toast(resp, "Gerenciador de sincronização não está ativo nesta sessão.", tipo="aviso")

    resultado = gerenciador.sincronizar_agora()
    resp = render(request, "sistema/_sync_status.html", {"sync": gerenciador.obter_status()})
    tipo_toast = "sucesso" if resultado.get("ok") else "erro"
    return toast(resp, str(resultado.get("mensagem") or "Sincronização concluída."), tipo=tipo_toast)


@router.post("/encerrar")
def encerrar_sistema(request: Request) -> JSONResponse:
    """Endpoint interno do launcher: sincroniza pendências, libera trava e encerra Uvicorn."""
    esperado = str(
        getattr(request.app.state, "launcher_token", "") or os.getenv("LAUNCHER_TOKEN", "")
    ).strip()
    recebido = (request.headers.get("X-Launcher-Token") or "").strip()

    if not esperado or not recebido or not hmac.compare_digest(recebido, esperado):
        raise HTTPException(status_code=403, detail="Token do launcher inválido ou ausente.")

    gerenciador = getattr(request.app.state, "sync_manager", None)
    resultado_sync: dict[str, Any] | None = None
    if gerenciador is not None:
        resultado_sync = gerenciador.encerrar()

    logger.info("Encerramento limpo solicitado pelo launcher desktop.")
    return JSONResponse(
        {"ok": True, "sync": resultado_sync},
        background=BackgroundTask(_solicitar_encerramento_servidor, request.app),
    )
