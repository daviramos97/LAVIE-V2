"""Testes de autenticação: hash scrypt, config auth, login, sessão, bloqueio e middleware."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.erros import RegraNegocioError
from app.models import Config
from app.services.auth import (
    BLOQUEIO_LOGIN_SEGUNDOS,
    MAX_TENTATIVAS_LOGIN,
    SENHA_INICIAL,
    autenticar_senha,
    garantir_config_auth,
    gerar_hash,
    verificar_senha,
)


def test_hash_senha_scrypt_salt_aleatorio_e_verificacao() -> None:
    h1 = gerar_hash("segredo-lavie")
    h2 = gerar_hash("segredo-lavie")
    assert h1.startswith("scrypt$")
    assert h1 != h2
    assert verificar_senha("segredo-lavie", h1) is True
    assert verificar_senha("segredo-lavie", h2) is True
    assert verificar_senha("errada", h1) is False
    assert verificar_senha("", h1) is False
    assert verificar_senha("segredo-lavie", "formato-invalido") is False


def test_garantir_config_auth_cria_e_preserva_chaves(db: Session) -> None:
    assert db.get(Config, "secret_key") is None
    assert db.get(Config, "senha_hash") is None

    chave1 = garantir_config_auth(db)
    assert len(chave1) >= 32
    cfg_senha = db.get(Config, "senha_hash")
    assert cfg_senha is not None
    assert verificar_senha(SENHA_INICIAL, cfg_senha.valor) is True

    # Chamar novamente não sobrescreve nem secret_key nem senha_hash
    hash_original = cfg_senha.valor
    chave2 = garantir_config_auth(db)
    assert chave2 == chave1
    assert db.get(Config, "senha_hash").valor == hash_original  # type: ignore[union-attr]


def test_bloqueio_30s_apos_5_erros_no_service(db: Session) -> None:
    garantir_config_auth(db)
    relogio = [1000.0]
    agora = lambda: relogio[0]

    for _ in range(MAX_TENTATIVAS_LOGIN):
        with pytest.raises(RegraNegocioError):
            autenticar_senha(db, "senha-errada", chave_cliente="teste", agora_fn=agora)

    # Mesmo com a senha certa, bloqueia enquanto durar os 30s
    with pytest.raises(RegraNegocioError, match="Aguarde"):
        autenticar_senha(db, SENHA_INICIAL, chave_cliente="teste", agora_fn=agora)

    # Após 30 segundos, libera normalmente
    relogio[0] += BLOQUEIO_LOGIN_SEGUNDOS + 0.1
    autenticar_senha(db, SENHA_INICIAL, chave_cliente="teste", agora_fn=agora)


def test_rotas_protegidas_redirecionam_sem_login(client: TestClient) -> None:
    for rota in ("/", "/pdv", "/pedidos", "/produtos", "/despesas", "/config"):
        resp = client.get(rota, follow_redirects=False)
        assert resp.status_code == 303
        assert resp.headers["location"] == "/login"


def test_htmx_sem_login_recebe_hx_redirect(client: TestClient) -> None:
    resp = client.get("/produtos", headers={"HX-Request": "true"}, follow_redirects=False)
    assert resp.status_code == 401
    assert resp.headers.get("HX-Redirect") == "/login"


def test_rotas_publicas_acessiveis_sem_login(client: TestClient) -> None:
    assert client.get("/saude").status_code == 200
    assert client.get("/login").status_code == 200
    assert client.get("/static/css/app.css").status_code == 200


def test_login_ok_cookie_sessao_e_sair(client: TestClient) -> None:
    resp = client.post("/login", data={"senha": SENHA_INICIAL}, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"

    set_cookie = resp.headers.get("set-cookie", "").lower()
    assert "lavie_sessao=" in set_cookie
    assert "samesite=strict" in set_cookie
    assert "max-age=" not in set_cookie
    assert "expires=" not in set_cookie

    # Acessa página protegida com sessão ativa
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 200
    assert "Dashboard" in home.text

    # /login autenticado redireciona para /
    login_logado = client.get("/login", follow_redirects=False)
    assert login_logado.status_code == 303
    assert login_logado.headers["location"] == "/"

    # Sair encerra a sessão
    sair = client.get("/sair", follow_redirects=False)
    assert sair.status_code == 303
    assert sair.headers["location"] == "/login"

    # Depois de sair, rota protegida volta a redirecionar
    pos_sair = client.get("/", follow_redirects=False)
    assert pos_sair.status_code == 303
    assert pos_sair.headers["location"] == "/login"


def test_login_errado_e_bloqueio_http(client: TestClient) -> None:
    for tentativa in range(1, MAX_TENTATIVAS_LOGIN + 1):
        resp = client.post("/login", data={"senha": "incorreta"}, follow_redirects=False)
        esperado = 429 if tentativa == MAX_TENTATIVAS_LOGIN else 401
        assert resp.status_code == esperado
        assert "Senha incorreta" in resp.text

    # Tentativa seguinte durante bloqueio retorna 429 mesmo com senha correta
    bloqueada = client.post("/login", data={"senha": SENHA_INICIAL}, follow_redirects=False)
    assert bloqueada.status_code == 429
    assert "Aguarde" in bloqueada.text
