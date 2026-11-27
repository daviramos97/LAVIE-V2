"""Ponto de entrada da aplicação FastAPI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.erros import NaoEncontradoError, RegraNegocioError
from app.migrar import aplicar_migracoes
from app.web import eh_htmx, toast

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"


def configurar_logging() -> None:
    """Configura log rotativo em arquivo e console em modo dev."""
    raiz = logging.getLogger()
    if getattr(raiz, "_lavie_configurado", False):
        return

    settings.pasta_logs.mkdir(parents=True, exist_ok=True)
    formato = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    arquivo_handler = RotatingFileHandler(
        settings.pasta_logs / "lavie.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    arquivo_handler.setFormatter(formato)
    raiz.addHandler(arquivo_handler)

    if settings.modo == "dev":
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formato)
        raiz.addHandler(console_handler)

    raiz.setLevel(logging.INFO)
    raiz._lavie_configurado = True  # type: ignore[attr-defined]


@asynccontextmanager
async def lifespan(app: FastAPI):
    configurar_logging()
    db_path = getattr(app.state, "db_path", settings.db_path)
    versao = aplicar_migracoes(db_path)
    app.state.versao_schema = versao
    logger.info("Aplicação iniciada (modo=%s, schema=v%d, banco=%s)", settings.modo, versao, db_path)
    yield


app = FastAPI(title="ERP La Vie en Parfum", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.exception_handler(RegraNegocioError)
async def _erro_regra_negocio(request: Request, exc: RegraNegocioError) -> JSONResponse:
    resposta = JSONResponse(
        status_code=422,
        content={"erro": exc.mensagem, "campo": exc.campo},
    )
    if eh_htmx(request):
        toast(resposta, exc.mensagem, tipo="erro")
    return resposta


@app.exception_handler(NaoEncontradoError)
async def _erro_nao_encontrado(request: Request, exc: NaoEncontradoError) -> JSONResponse:
    resposta = JSONResponse(
        status_code=404,
        content={"erro": exc.mensagem},
    )
    if eh_htmx(request):
        toast(resposta, exc.mensagem, tipo="erro")
    return resposta


@app.exception_handler(Exception)
async def _erro_inesperado(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Erro inesperado em %s %s", request.method, request.url.path)
    mensagem = "Erro inesperado. Detalhes no log."
    resposta = JSONResponse(
        status_code=500,
        content={"erro": mensagem},
    )
    if eh_htmx(request):
        toast(resposta, mensagem, tipo="erro")
    return resposta


@app.get("/saude")
def saude(db: Session = Depends(get_db)) -> dict[str, object]:
    """Verifica saúde da aplicação e retorna versão do schema e caminho do banco."""
    versao = int(db.execute(text("PRAGMA user_version")).scalar_one())
    banco = str(db.get_bind().url.database or settings.db_path)
    return {
        "ok": True,
        "versao_schema": versao,
        "banco": banco,
        "modo": settings.modo,
    }
