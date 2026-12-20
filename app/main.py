"""Ponto de entrada da aplicação FastAPI: lifespan, middlewares, erros e routers."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.db import SessionLocal, criar_engine, get_db
from app.erros import NaoEncontradoError, RegraNegocioError
from app.migrar import aplicar_migracoes
from app.routes import (
    auth,
    busca,
    cartoes,
    categorias,
    clientes,
    comissoes,
    config,
    contas,
    custos_fixos,
    dashboard,
    despesas,
    estoque,
    financeiro,
    fornecedores,
    pdv,
    pedidos,
    producao_custos,
    producao_formulas,
    producao_insumos,
    producao_lotes,
    produtos,
    sistema,
    vendedores,
)
from app.services.auth import garantir_config_auth
from app.services.custos_fixos import gerar_custos_fixos
from app.sync import SyncManager
from app.web import eh_htmx, toast

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

_CAMINHOS_PUBLICOS = ("/login", "/saude", "/sistema/encerrar")


def _eh_rota_publica(caminho: str) -> bool:
    return caminho in _CAMINHOS_PUBLICOS or caminho == "/static" or caminho.startswith("/static/")


class _SessaoBancoMiddleware:
    """Envolve SessionMiddleware (itsdangerous) usando a secret_key do banco de dados."""

    def __init__(self, app_asgi: ASGIApp, fastapi_app: FastAPI) -> None:
        self._app_asgi = app_asgi
        self._fastapi_app = fastapi_app
        self._chave_cache: str | None = None
        self._middleware: SessionMiddleware | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app_asgi(scope, receive, send)
            return

        chave = getattr(self._fastapi_app.state, "secret_key", None)
        if not chave:
            raise RuntimeError("secret_key não inicializada no startup da aplicação.")

        if self._middleware is None or self._chave_cache != chave:
            self._chave_cache = chave
            self._middleware = SessionMiddleware(
                self._app_asgi,
                secret_key=chave,
                session_cookie="lavie_sessao",
                max_age=None,
                same_site="strict",
                https_only=False,
            )

        await self._middleware(scope, receive, send)


class _AutenticacaoMiddleware:
    """Exige sessão autenticada em todas as rotas, exceto /login, /static e /saude."""

    def __init__(self, app_asgi: ASGIApp) -> None:
        self._app_asgi = app_asgi

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app_asgi(scope, receive, send)
            return

        caminho = scope.get("path", "")
        if _eh_rota_publica(caminho):
            await self._app_asgi(scope, receive, send)
            return

        sessao = scope.get("session") or {}
        if sessao.get("autenticado") is True:
            await self._app_asgi(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        if eh_htmx(request):
            resposta: Response = Response(status_code=401, headers={"HX-Redirect": "/login"})
        else:
            resposta = RedirectResponse(url="/login", status_code=303)
        await resposta(scope, receive, send)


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


def _executar_no_banco_ativo(db_path: Path, fn):
    """Executa uma função recebendo uma sessão conectada ao banco ativo (prod, dev ou teste)."""
    if Path(db_path).resolve() == Path(settings.db_path).resolve():
        sessao = SessionLocal()
        try:
            return fn(sessao)
        finally:
            sessao.close()

    eng_temp = criar_engine(db_path)
    SessaoTemp = sessionmaker(bind=eng_temp, autoflush=False, autocommit=False, expire_on_commit=False)
    sessao = SessaoTemp()
    try:
        return fn(sessao)
    finally:
        sessao.close()
        eng_temp.dispose()


def _inicializar_config_auth(db_path: Path) -> str:
    """Garante secret_key e senha_hash no banco ativo (inclusive bancos de teste)."""
    return _executar_no_banco_ativo(db_path, garantir_config_auth)


def _deve_gerar_custos_fixos_startup(fastapi_app: FastAPI) -> bool:
    flag_state = getattr(fastapi_app.state, "gerar_custos_fixos_no_startup", None)
    if flag_state is not None:
        return bool(flag_state)
    if "PYTEST_CURRENT_TEST" in os.environ:
        return False
    return settings.gerar_custos_fixos_inicio


def _deve_iniciar_sync(fastapi_app: FastAPI) -> bool:
    flag_state = getattr(fastapi_app.state, "habilitar_sync_no_startup", None)
    if flag_state is not None:
        return bool(flag_state)
    if "PYTEST_CURRENT_TEST" in os.environ:
        return False
    from app import config as app_config

    return app_config.settings.modo == "prod"


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    from app import config as app_config

    cfg = app_config.settings
    configurar_logging()
    db_path = Path(getattr(fastapi_app.state, "db_path", cfg.db_path))
    versao = aplicar_migracoes(db_path)
    fastapi_app.state.versao_schema = versao
    fastapi_app.state.secret_key = _inicializar_config_auth(db_path)

    gerenciador_criado: SyncManager | None = None
    if _deve_iniciar_sync(fastapi_app) and getattr(fastapi_app.state, "sync_manager", None) is None:
        gerenciador_criado = SyncManager(local_db=db_path, drive_dir=cfg.data_dir)
        gerenciador_criado.iniciar()
        fastapi_app.state.sync_manager = gerenciador_criado

    geradas = 0
    if _deve_gerar_custos_fixos_startup(fastapi_app):
        geradas = int(_executar_no_banco_ativo(db_path, gerar_custos_fixos))
        if geradas:
            logger.info("Custos fixos gerados no startup: %d despesa(s).", geradas)
            if gerenciador_criado is not None:
                gerenciador_criado.marcar_sujo()
    fastapi_app.state.custos_fixos_gerados_startup = geradas
    logger.info("Aplicação iniciada (modo=%s, schema=v%d, banco=%s)", cfg.modo, versao, db_path)
    try:
        yield
    finally:
        if gerenciador_criado is not None:
            gerenciador_criado.encerrar()
            if getattr(fastapi_app.state, "sync_manager", None) is gerenciador_criado:
                fastapi_app.state.sync_manager = None


app = FastAPI(title="ERP La Vie en Parfum", lifespan=lifespan)

# Ordem: Autenticação (interno) -> Sessão (externo, executa primeiro)
app.add_middleware(_AutenticacaoMiddleware)
app.add_middleware(_SessaoBancoMiddleware, fastapi_app=app)

class _StaticFilesAtualizados(StaticFiles):
    """Cache agressivo para vendor e assets versionados (?v=mtime); sem cache nos demais."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        resp = await super().get_response(path, scope)
        norm = path.replace("\\", "/").lstrip("/")
        qs = (scope.get("query_string") or b"").decode("ascii", errors="ignore")
        if norm.startswith("vendor/") or "v=" in qs:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/static", _StaticFilesAtualizados(directory=str(STATIC_DIR)), name="static")

for _router in (
    auth.router,
    busca.router,
    dashboard.router,
    pdv.router,
    pedidos.router,
    producao_insumos.router,
    producao_custos.router,
    producao_formulas.router,
    producao_lotes.router,
    produtos.router,
    estoque.router,
    clientes.router,
    vendedores.router,
    fornecedores.router,
    despesas.router,
    custos_fixos.router,
    contas.router,
    cartoes.router,
    categorias.router,
    financeiro.router,
    comissoes.router,
    config.router,
    sistema.router,
):
    app.include_router(_router)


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


def executar_servidor(porta: int | None = None, host: str = "127.0.0.1") -> None:
    """Inicia o servidor Uvicorn registrando a instância para saída limpa via /sistema/encerrar."""
    import uvicorn

    from app import config as app_config

    porta_final = porta if porta is not None else app_config.settings.porta
    config = uvicorn.Config(
        app,
        host=host,
        port=porta_final,
        log_config=None,
        access_log=False,
    )
    servidor = uvicorn.Server(config)
    app.state.uvicorn_server = servidor
    servidor.run()
