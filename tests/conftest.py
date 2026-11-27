"""Fixtures compartilhadas da suíte de testes."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db import criar_engine, get_db
from app.main import app
from app.migrar import aplicar_migracoes


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    """Cria um banco SQLite temporário com todas as migrações aplicadas."""
    caminho = tmp_path / "lavie_teste.db"
    aplicar_migracoes(caminho)
    return caminho


@pytest.fixture()
def db(db_path: Path) -> Generator[Session, None, None]:
    """Fornece uma sessão SQLAlchemy conectada ao banco temporário."""
    engine = criar_engine(db_path)
    Sessao = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    sessao = Sessao()
    try:
        yield sessao
    finally:
        sessao.close()
        engine.dispose()


@pytest.fixture()
def client(db_path: Path) -> Generator[TestClient, None, None]:
    """TestClient apontando integralmente para o banco temporário da fixture."""
    engine = criar_engine(db_path)
    Sessao = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    def _override_get_db() -> Generator[Session, None, None]:
        sessao = Sessao()
        try:
            yield sessao
        finally:
            sessao.close()

    app.state.db_path = db_path
    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        if hasattr(app.state, "db_path"):
            delattr(app.state, "db_path")
        engine.dispose()
