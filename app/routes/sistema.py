"""Rotas do módulo Sistema: sincronização Drive, encerramento limpo e integridade."""

from __future__ import annotations

import hmac
import logging
import os
import signal
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

import app.config
from app.db import get_db
from app.routes._sistema_demo import demo_router
from app.services.atualizacao import (
    aplicar_atualizacao,
    gravar_flag_reinicio,
    obter_status_atualizacao,
)
from app.services.integridade import ler_logs_recentes, verificar_integridade
from app.sync import EstadoSync, ler_metadados_sync
from app.web import eh_htmx, render, toast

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


def _resolver_banco_e_log(request: Request, db: Session) -> tuple[Path, Path]:
    cfg = app.config.settings
    db_state = getattr(request.app.state, "db_path", None)
    db_url = getattr(db.get_bind().url, "database", None)
    db_path = Path(db_state or db_url or cfg.db_path)

    log_state = getattr(request.app.state, "log_path", None)
    log_path = Path(log_state) if log_state else (cfg.pasta_logs / "lavie.log")
    return db_path, log_path


@router.get("/integridade")
def integridade(
    request: Request,
    executar: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Executa a verificação completa de integridade (somente leitura) e exibe logs recentes."""
    db_path, log_path = _resolver_banco_e_log(request, db)
    relatorio = verificar_integridade(db_path)
    logs = ler_logs_recentes(log_path, linhas=50)
    contexto = {
        "titulo_pagina": "Integridade do Banco",
        "rel": relatorio,
        "logs": logs,
    }
    resp = render(
        request,
        "sistema/integridade.html",
        contexto,
        parcial="sistema/_integridade_conteudo.html",
    )
    if executar and eh_htmx(request):
        if relatorio.ok:
            toast(resp, "Verificação concluída: todas as invariantes estão válidas.", tipo="sucesso")
        else:
            toast(
                resp,
                f"Atenção: {relatorio.total_falhas} verificação(ões) de integridade falharam.",
                tipo="erro",
            )
    return resp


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


def _eh_sessao_launcher(request: Request) -> bool:
    return bool(
        str(getattr(request.app.state, "launcher_token", "") or os.getenv("LAUNCHER_TOKEN", "")).strip()
    )


def _encerrar_para_reinicio(fastapi_app: Any) -> None:
    gerenciador = getattr(fastapi_app.state, "sync_manager", None)
    if gerenciador is not None:
        try:
            gerenciador.encerrar()
        except Exception:
            logger.exception("Falha ao encerrar SyncManager antes do reinício.")
    _solicitar_encerramento_servidor(fastapi_app)


@router.get("/atualizacao/status")
def atualizacao_status(request: Request) -> Response:
    """Retorna o botão discreto no topo quando houver atualização no GitHub."""
    att = obter_status_atualizacao(forcar=False, assincrono=True)
    return render(request, "sistema/_atualizacao_status.html", {"att": att})


@router.get("/atualizacao/modal")
def atualizacao_modal(
    request: Request,
    forcar: bool = Query(default=False),
) -> Response:
    """Exibe detalhes da atualização disponível e o botão de aplicar."""
    att = obter_status_atualizacao(forcar=forcar, assincrono=False)
    return render(
        request,
        "sistema/_atualizacao_modal.html",
        {"att": att, "resultado": None, "reiniciando": False, "sob_launcher": _eh_sessao_launcher(request)},
    )


@router.post("/atualizacao/aplicar")
def atualizacao_aplicar(request: Request) -> Response:
    """Sincroniza Drive, aplica git pull --ff-only e agenda reinício automático."""
    gerenciador = getattr(request.app.state, "sync_manager", None)
    if app.config.settings.modo == "prod" and gerenciador is not None:
        res_sync = gerenciador.sincronizar_agora()
        if not res_sync.get("ok"):
            att = obter_status_atualizacao(forcar=False, assincrono=False)
            return render(
                request,
                "sistema/_atualizacao_modal.html",
                {
                    "att": att,
                    "resultado": {
                        "ok": False,
                        "atualizado": False,
                        "mensagem": f"Atualização cancelada: não foi possível sincronizar o banco no Drive ({res_sync.get('mensagem') or 'erro'}).",
                    },
                    "reiniciando": False,
                    "sob_launcher": _eh_sessao_launcher(request),
                },
            )

    resultado = aplicar_atualizacao()
    sob_launcher = _eh_sessao_launcher(request)
    reiniciando = bool(resultado.get("ok") and resultado.get("atualizado") and sob_launcher)

    if reiniciando:
        gravar_flag_reinicio(app.config.settings)
        resp = render(
            request,
            "sistema/_atualizacao_modal.html",
            {"att": None, "resultado": resultado, "reiniciando": True, "sob_launcher": True},
        )
        resp.background = BackgroundTask(_encerrar_para_reinicio, request.app)
        return resp

    att = obter_status_atualizacao(forcar=False, assincrono=False)
    return render(
        request,
        "sistema/_atualizacao_modal.html",
        {"att": att, "resultado": resultado, "reiniciando": False, "sob_launcher": sob_launcher},
    )
