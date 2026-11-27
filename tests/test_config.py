"""Testes do serviço e das rotas de Configurações (/config)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.services import config_service as svc
from app.services.auth import SENHA_INICIAL


def test_pagina_config_e_atualizacao_geral(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    resp = client_autenticado.get("/config")
    assert resp.status_code == 200
    assert "Configurações" in resp.text
    assert "La Vie en Parfum" in resp.text
    assert "PED-0001" in resp.text
    assert "Dados &amp; Backups" in resp.text

    # Erro 422 com campos inválidos
    r_erro = client_autenticado.post(
        "/config/geral",
        data={
            "empresa_nome": "   ",
            "comissao_padrao": "150",
            "estoque_minimo_padrao": "-3",
        },
        headers={"HX-Request": "true"},
    )
    assert r_erro.status_code == 422
    assert "Nome da empresa é obrigatório" in r_erro.text

    # Atualização válida
    r_ok = client_autenticado.post(
        "/config/geral",
        data={
            "empresa_nome": "La Vie Atelier",
            "comissao_padrao": "25,5",
            "estoque_minimo_padrao": "8",
        },
        headers={"HX-Request": "true"},
    )
    assert r_ok.status_code == 200
    payload = json.loads(r_ok.headers["HX-Trigger"])
    assert payload["mostrarToast"]["tipo"] == "sucesso"

    db.expire_all()
    cfg = svc.obter_configuracoes(db)
    assert cfg["empresa_nome"] == "La Vie Atelier"
    assert cfg["comissao_padrao"] == 25.5
    assert cfg["estoque_minimo_padrao"] == 8

    # Novo produto já nasce sugerindo o estoque mínimo padrão atualizado
    r_prod = client_autenticado.get("/produtos/novo")
    assert r_prod.status_code == 200
    assert 'value="8"' in r_prod.text


def test_alterar_senha_validacoes_e_encerrar_sessao(client_autenticado: TestClient) -> None:
    # Senha atual incorreta
    r_err1 = client_autenticado.post(
        "/config/senha",
        data={
            "senha_atual": "errada",
            "nova_senha": "nova1234",
            "confirmacao_senha": "nova1234",
        },
        headers={"HX-Request": "true"},
    )
    assert r_err1.status_code == 422
    assert "Senha atual incorreta" in r_err1.text

    # Confirmação divergente
    r_err2 = client_autenticado.post(
        "/config/senha",
        data={
            "senha_atual": SENHA_INICIAL,
            "nova_senha": "nova1234",
            "confirmacao_senha": "outra999",
        },
        headers={"HX-Request": "true"},
    )
    assert r_err2.status_code == 422
    assert "confirmação não confere" in r_err2.text.lower()

    # Troca mantendo sessão
    r_ok = client_autenticado.post(
        "/config/senha",
        data={
            "senha_atual": SENHA_INICIAL,
            "nova_senha": "nova1234",
            "confirmacao_senha": "nova1234",
        },
        headers={"HX-Request": "true"},
    )
    assert r_ok.status_code == 200
    assert json.loads(r_ok.headers["HX-Trigger"])["mostrarToast"]["tipo"] == "sucesso"
    assert client_autenticado.get("/config").status_code == 200

    # Troca encerrando sessão (HTMX redireciona para /login e invalida cookie)
    r_sair = client_autenticado.post(
        "/config/senha",
        data={
            "senha_atual": "nova1234",
            "nova_senha": "final5678",
            "confirmacao_senha": "final5678",
            "encerrar_sessao": "1",
        },
        headers={"HX-Request": "true"},
    )
    assert r_sair.status_code == 200
    assert r_sair.headers["HX-Redirect"] == "/login"

    # Sessão foi invalidada
    r_bloq = client_autenticado.get("/config", follow_redirects=False)
    assert r_bloq.status_code == 303
    assert r_bloq.headers["location"] == "/login"

    # Login com senha antiga falha; com a nova entra
    r_antiga = client_autenticado.post("/login", data={"senha": "nova1234"}, follow_redirects=False)
    assert r_antiga.status_code == 401

    r_nova = client_autenticado.post("/login", data={"senha": "final5678"}, follow_redirects=False)
    assert r_nova.status_code == 303


def test_backup_manual_e_download_do_banco(
    client_autenticado: TestClient,
    tmp_path: Path,
) -> None:
    backups_dir = tmp_path / "meus_backups"
    app.state.backups_dir = backups_dir
    try:
        r_bk = client_autenticado.post("/config/backup", headers={"HX-Request": "true"})
        assert r_bk.status_code == 200
        assert "lavie_manual_" in r_bk.text
        arquivos = list(backups_dir.glob("lavie_manual_*.db"))
        assert len(arquivos) == 1

        # Snapshot gerado deve ser SQLite íntegro em journal_mode=DELETE
        conn = sqlite3.connect(arquivos[0])
        try:
            assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].upper() == "DELETE"
        finally:
            conn.close()

        # Download da cópia consistente
        r_dl = client_autenticado.get("/config/baixar-banco")
        assert r_dl.status_code == 200
        assert r_dl.content.startswith(b"SQLite format 3\x00")
        assert "lavie_copia_" in r_dl.headers.get("content-disposition", "")

        baixado = tmp_path / "baixado.db"
        baixado.write_bytes(r_dl.content)
        conn2 = sqlite3.connect(baixado)
        try:
            assert conn2.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        finally:
            conn2.close()
    finally:
        if hasattr(app.state, "backups_dir"):
            delattr(app.state, "backups_dir")
