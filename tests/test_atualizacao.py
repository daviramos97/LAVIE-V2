"""Testes da verificação e aplicação automática de atualizações via Git + reinício."""

from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

import app.config
import app.routes.sistema as rotas_sistema
from app.services.atualizacao import (
    StatusAtualizacao,
    aplicar_atualizacao,
    consumir_flag_reinicio,
    gravar_flag_reinicio,
    verificar_atualizacao_sincrono,
)


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _criar_par_repos(tmp_path: Path) -> tuple[Path, Path]:
    """Cria origin.git bare + clone_dev + clone_cliente totalmente offline."""
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git(origin, "init", "--bare", "-b", "main")

    dev = tmp_path / "dev"
    _git(tmp_path, "clone", str(origin), str(dev))
    _git(dev, "config", "user.email", "dev@lavie.local")
    _git(dev, "config", "user.name", "Dev LaVie")
    (dev / "arquivo.txt").write_text("v1\n", encoding="utf-8")
    _git(dev, "add", "arquivo.txt")
    _git(dev, "commit", "-m", "chore: versao inicial")
    _git(dev, "push", "-u", "origin", "main")

    cliente = tmp_path / "cliente"
    _git(tmp_path, "clone", str(origin), str(cliente))
    _git(cliente, "config", "user.email", "cli@lavie.local")
    _git(cliente, "config", "user.name", "Cliente LaVie")
    return dev, cliente


def test_detecta_e_aplica_atualizacao_git_offline(tmp_path: Path) -> None:
    dev, cliente = _criar_par_repos(tmp_path)

    st0 = verificar_atualizacao_sincrono(repo_dir=cliente)
    assert st0.verificado is True
    assert st0.disponivel is False
    assert st0.quantidade == 0

    # Simula novo push no GitHub
    (dev / "arquivo.txt").write_text("v2\n", encoding="utf-8")
    _git(dev, "add", "arquivo.txt")
    _git(dev, "commit", "-m", "feat: melhoria no dashboard")
    _git(dev, "push", "origin", "main")

    st1 = verificar_atualizacao_sincrono(repo_dir=cliente)
    assert st1.disponivel is True
    assert st1.quantidade == 1
    assert st1.alteracoes_locais is False
    assert any("melhoria no dashboard" in c["mensagem"] for c in st1.commits)

    res = aplicar_atualizacao(repo_dir=cliente)
    assert res["ok"] is True
    assert res["atualizado"] is True
    assert (cliente / "arquivo.txt").read_text(encoding="utf-8") == "v2\n"

    st2 = verificar_atualizacao_sincrono(repo_dir=cliente)
    assert st2.disponivel is False
    assert st2.quantidade == 0


def test_bloqueia_atualizacao_com_alteracao_local(tmp_path: Path) -> None:
    dev, cliente = _criar_par_repos(tmp_path)

    (dev / "arquivo.txt").write_text("remoto\n", encoding="utf-8")
    _git(dev, "add", "arquivo.txt")
    _git(dev, "commit", "-m", "feat: remoto")
    _git(dev, "push", "origin", "main")

    # Suja arquivo rastreado no cliente
    (cliente / "arquivo.txt").write_text("local nao commitado\n", encoding="utf-8")

    st = verificar_atualizacao_sincrono(repo_dir=cliente)
    assert st.disponivel is True
    assert st.alteracoes_locais is True

    res = aplicar_atualizacao(repo_dir=cliente)
    assert res["ok"] is False
    assert "alterações locais" in res["mensagem"].lower()


def test_flag_reinicio_e_rotas_atualizacao(
    client_autenticado: TestClient,
    tmp_path: Path,
    monkeypatch,
) -> None:
    cfg_orig = app.config.settings
    cfg_tmp = app.config.Settings(
        modo="dev",
        data_dir=tmp_path,
        legado_db=cfg_orig.legado_db,
        porta=cfg_orig.porta,
        janela=cfg_orig.janela,
        db_path=cfg_orig.db_path,
        pasta_local=tmp_path,
        pasta_logs=tmp_path / "logs",
        gerar_custos_fixos_inicio=False,
    )
    monkeypatch.setattr(app.config, "settings", cfg_tmp)

    # Flag de reinício consome apenas uma vez
    gravar_flag_reinicio(cfg_tmp)
    assert consumir_flag_reinicio(cfg_tmp) is True
    assert consumir_flag_reinicio(cfg_tmp) is False

    # Status com atualização disponível renderiza botão no topo
    st_disp = StatusAtualizacao(
        verificado=True,
        disponivel=True,
        quantidade=2,
        commit_atual="1111111",
        commit_remoto="2222222",
        commits=[{"hash": "2222222", "mensagem": "feat: auto-update"}],
    )
    monkeypatch.setattr(rotas_sistema, "obter_status_atualizacao", lambda **_: st_disp)

    r_st = client_autenticado.get("/sistema/atualizacao/status")
    assert r_st.status_code == 200
    assert "Atualização disponível" in r_st.text

    r_mod = client_autenticado.get("/sistema/atualizacao/modal")
    assert r_mod.status_code == 200
    assert "feat: auto-update" in r_mod.text
    assert "Atualizar e reiniciar" in r_mod.text

    # Aplicar sob launcher grava flag de reinício e aciona encerramento limpo
    encerrado = {"chamado": False}
    client_autenticado.app.state.launcher_token = "tok-teste"
    client_autenticado.app.state.encerrar_servidor = lambda: encerrado.__setitem__("chamado", True)
    monkeypatch.setattr(
        rotas_sistema,
        "aplicar_atualizacao",
        lambda: {"ok": True, "atualizado": True, "mensagem": "Sistema atualizado (1111111 → 2222222).", "deps_atualizadas": False},
    )

    r_ap = client_autenticado.post("/sistema/atualizacao/aplicar")
    assert r_ap.status_code == 200
    assert "Reiniciando o sistema automaticamente" in r_ap.text
    assert encerrado["chamado"] is True
    assert consumir_flag_reinicio(cfg_tmp) is True
