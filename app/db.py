"""Conexão SQLite, PRAGMAs, função SQL norm() e gerenciamento de sessões."""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
import logging
from pathlib import Path
import threading

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.util.texto import normalizar

logger = logging.getLogger(__name__)

_lock_callbacks = threading.Lock()
_callbacks_escrita: list[Callable[[Session], None]] = []


def registrar_callback_escrita(callback: Callable[[Session], None]) -> None:
    """Registra função chamada após qualquer commit SQLAlchemy (ex.: SyncManager)."""
    with _lock_callbacks:
        if callback not in _callbacks_escrita:
            _callbacks_escrita.append(callback)


def remover_callback_escrita(callback: Callable[[Session], None]) -> None:
    """Remove um callback previamente registrado em registrar_callback_escrita."""
    with _lock_callbacks:
        if callback in _callbacks_escrita:
            _callbacks_escrita.remove(callback)


@event.listens_for(Session, "after_commit")
def _notificar_escrita(session: Session) -> None:
    with _lock_callbacks:
        callbacks = tuple(_callbacks_escrita)
    for fn in callbacks:
        try:
            fn(session)
        except Exception:
            logger.exception("Erro ao executar callback pós-commit de sincronização.")


def criar_engine(caminho: str | Path) -> Engine:
    """Cria um Engine SQLite com PRAGMAs de integridade e função norm()."""
    if str(caminho) == ":memory:":
        url = "sqlite:///:memory:"
        caminho_arquivo: Path | None = None
    else:
        caminho_arquivo = Path(caminho).resolve()
        url = f"sqlite:///{caminho_arquivo.as_posix()}"

    engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _configurar_conexao(dbapi_connection, _connection_record) -> None:
        if caminho_arquivo is not None:
            caminho_arquivo.parent.mkdir(parents=True, exist_ok=True)
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.execute("PRAGMA cache_size=-16000")
        finally:
            cursor.close()
        dbapi_connection.create_function("norm", 1, normalizar, deterministic=True)

    return engine


engine = criar_engine(settings.db_path)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Dependência FastAPI que abre e fecha uma sessão por requisição."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def transacao(db: Session) -> Generator[Session, None, None]:
    """Garante commit no sucesso e rollback relançando exceção em caso de erro."""
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
