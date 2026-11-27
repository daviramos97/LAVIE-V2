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
from app.services.auth import SENHA_INICIAL, limpar_tentativas_login


@pytest.fixture(autouse=True)
def _limpar_bloqueio_login() -> Generator[None, None, None]:
    limpar_tentativas_login()
    yield
    limpar_tentativas_login()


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
        if hasattr(app.state, "secret_key"):
            delattr(app.state, "secret_key")
        engine.dispose()


@pytest.fixture()
def client_autenticado(client: TestClient) -> TestClient:
    """TestClient já autenticado com a senha inicial padrão."""
    resp = client.post("/login", data={"senha": SENHA_INICIAL}, follow_redirects=False)
    assert resp.status_code == 303
    return client
