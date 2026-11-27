"""Testes das rotas de sincronização, /sistema/encerrar, atalho e subprocesso Uvicorn."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

import app.config
from app.sync import SyncManager, ler_metadados_sync, ler_sync_seq
from scripts.criar_atalho import criar_atalho


def _porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _carregar_launcher():
    raiz = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_loader(
        "launcher_mod",
        importlib.machinery.SourceFileLoader("launcher_mod", str(raiz / "launcher.pyw")),
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rotas_sync_status_agora_e_encerrar_token(
    client_autenticado: TestClient,
    db_path: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    # Em modo dev: badge cinza
    r_dev = client_autenticado.get("/sistema/sync/status")
    assert r_dev.status_code == 200
    assert "Modo Dev (local)" in r_dev.text

    # Em modo prod com SyncManager ativo
    drive_dir = tmp_path / "drive_http"
    drive_dir.mkdir()
    mgr = SyncManager(db_path, drive_dir, debounce_segundos=60.0, maquina="PC-WEB")
    monkeypatch.setattr(app.config, "settings", replace(app.config.settings, modo="prod", data_dir=drive_dir))
    client_autenticado.app.state.sync_manager = mgr
    try:
        r_prod = client_autenticado.get("/sistema/sync/status")
        assert r_prod.status_code == 200
        assert "Sincronizado" in r_prod.text
        assert "Sincronizar agora" in r_prod.text

        r_agora = client_autenticado.post("/sistema/sync/agora")
        assert r_agora.status_code == 200
        assert ler_sync_seq(drive_dir / "lavie.db") == 1
        payload = json.loads(r_agora.headers["HX-Trigger"])
        assert payload["mostrarToast"]["tipo"] == "sucesso"

        # Drive indisponível exibe pílula vermelha e toast de erro
        mgr.drive_dir = tmp_path / "drive_removido"
        r_off = client_autenticado.post("/sistema/sync/agora")
        assert r_off.status_code == 200
        assert "Pendente (Drive indisponível)" in r_off.text
        mgr.drive_dir = drive_dir

        # /sistema/encerrar rejeita sem token ou token errado
        client_autenticado.app.state.launcher_token = "segredo-teste-123"
        encerrado_flag = {"chamado": False}
        client_autenticado.app.state.encerrar_servidor = lambda: encerrado_flag.__setitem__("chamado", True)

        assert client_autenticado.post("/sistema/encerrar").status_code == 403
        assert client_autenticado.post("/sistema/encerrar", headers={"X-Launcher-Token": "errado"}).status_code == 403

        mgr.marcar_sujo()
        r_enc = client_autenticado.post(
            "/sistema/encerrar",
            headers={"X-Launcher-Token": "segredo-teste-123"},
        )
        assert r_enc.status_code == 200
        assert r_enc.json()["ok"] is True
        assert encerrado_flag["chamado"] is True
        assert ler_sync_seq(drive_dir / "lavie.db") == 2
        assert not (drive_dir / "lavie.lock").exists()
    finally:
        mgr.encerrar()
        for attr in ("sync_manager", "launcher_token", "encerrar_servidor"):
            if hasattr(client_autenticado.app.state, attr):
                delattr(client_autenticado.app.state, attr)


def test_encerramento_limpo_uvicorn_subprocesso_e_atalho(tmp_path: Path) -> None:
    atalho = criar_atalho(destino_dir=tmp_path)
    assert atalho.is_file() and atalho.name == "La Vie en Parfum.lnk"

    launcher_mod = _carregar_launcher()
    porta = _porta_livre()
    cmd_full = launcher_mod.montar_comando_navegador(Path("chrome.exe"), porta, tmp_path / "nav", "tela_cheia")
    assert f"--app=http://127.0.0.1:{porta}" in cmd_full
    assert "--start-fullscreen" in cmd_full
    cmd_max = launcher_mod.montar_comando_navegador(Path("msedge.exe"), porta, tmp_path / "nav", "maximizada")
    assert "--start-maximized" in cmd_max

    drive_dir = tmp_path / "drive_e2e"
    drive_dir.mkdir()
    local_db = tmp_path / "local_e2e" / "trabalho" / "lavie.db"
    local_app = tmp_path / "local_appdata"
    token = secrets.token_urlsafe(24)

    env = os.environ.copy()
    env.pop("PYTEST_CURRENT_TEST", None)
    env.update(
        {
            "MODO": "prod",
            "DATA_DIR": str(drive_dir),
            "LAVIE_DB_PATH": str(local_db),
            "LOCALAPPDATA": str(local_app),
            "LAUNCHER_TOKEN": token,
            "GERAR_CUSTOS_FIXOS_INICIO": "0",
        }
    )

    raiz = Path(__file__).resolve().parent.parent
    proc = subprocess.Popen(
        [sys.executable, "-c", f"from app.main import executar_servidor; executar_servidor({porta})"],
        cwd=str(raiz),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        assert launcher_mod.aguardar_saude(porta, proc, timeout=12.0), (
            f"Falhou ao subir: {proc.stderr.read().decode(errors='ignore')}"
        )
        assert (drive_dir / "lavie.lock").is_file()

        # Faz uma escrita real via HTTP antes do debounce (15s) para validar flush no encerramento
        base_url = f"http://127.0.0.1:{porta}"
        with httpx.Client(base_url=base_url, follow_redirects=False, timeout=5.0) as cli:
            r_login = cli.post("/login", data={"senha": "lavie123"})
            assert r_login.status_code == 303
            r_cat = cli.post("/financeiro/categorias", data={"nome": "Categoria Sync E2E"})
            assert r_cat.status_code == 200
            r_status = cli.get("/sistema/sync/status")
            assert r_status.status_code == 200
            assert "Salvando no Drive" in r_status.text

        assert launcher_mod.solicitar_encerramento(porta, token, timeout=10.0) is True
        codigo = proc.wait(timeout=10.0)
        assert codigo == 0
        assert not (drive_dir / "lavie.lock").exists()

        # Snapshot consistente enviado ao Drive com a escrita real + backup diário
        drive_db = drive_dir / "lavie.db"
        assert drive_db.is_file()
        assert ler_sync_seq(drive_db) == 1
        assert list((drive_dir / "backups").glob("lavie_*.db"))
        conn = sqlite3.connect(drive_db)
        try:
            assert conn.execute(
                "SELECT nome FROM categorias_despesa WHERE nome = 'Categoria Sync E2E'"
            ).fetchone() == ("Categoria Sync E2E",)
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].upper() == "DELETE"
        finally:
            conn.close()

        # Nenhum log, cache ou .venv dentro do Google Drive
        itens_drive = {p.name for p in drive_dir.iterdir()}
        assert itens_drive == {"lavie.db", "backups"}
        assert ler_metadados_sync(local_db).existe is True
        assert (local_app / "LaVie" / "logs" / "lavie.log").is_file()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5.0)
