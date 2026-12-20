"""Verificação e aplicação de atualizações via Git (pull --ff-only + reinício limpo)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import RAIZ_PROJETO, Settings

logger = logging.getLogger(__name__)

_CACHE_TTL_SEG = 900.0  # 15 minutos
_TIMEOUT_FETCH_SEG = 8.0
_TIMEOUT_PULL_SEG = 45.0
_TIMEOUT_PIP_SEG = 180.0
_CREATIONFLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_lock = threading.Lock()
_estado_cache: StatusAtualizacao | None = None
_verificando_agora = False


@dataclass
class StatusAtualizacao:
    verificado: bool = False
    verificando: bool = False
    disponivel: bool = False
    quantidade: int = 0
    branch: str = "main"
    commit_atual: str = ""
    commit_remoto: str = ""
    commits: list[dict[str, str]] = field(default_factory=list)
    alteracoes_locais: bool = False
    erro: str | None = None
    verificado_em: float = 0.0


def caminho_flag_reinicio(cfg: Settings) -> Path:
    """Retorna o arquivo-sinal lido pelo launcher.pyw para relançar o sistema."""
    base = cfg.pasta_local if cfg.pasta_local.is_absolute() else (RAIZ_PROJETO / cfg.pasta_local)
    return base.resolve() / "reiniciar.flag"


def gravar_flag_reinicio(cfg: Settings) -> Path:
    flag = caminho_flag_reinicio(cfg)
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("reiniciar\n", encoding="utf-8")
    return flag


def consumir_flag_reinicio(cfg: Settings) -> bool:
    """Retorna True e remove a flag se o servidor pediu reinício automático."""
    flag = caminho_flag_reinicio(cfg)
    if not flag.is_file():
        return False
    try:
        flag.unlink()
    except OSError:
        logger.warning("Não foi possível remover %s", flag)
    return True


def _rodar_cmd(
    cmd: list[str],
    *,
    cwd: Path = RAIZ_PROJETO,
    timeout: float = 15.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=_CREATIONFLAGS,
        check=False,
    )


def _limpar_cache() -> None:
    global _estado_cache, _verificando_agora
    with _lock:
        _estado_cache = None
        _verificando_agora = False


def verificar_atualizacao_sincrono(*, repo_dir: Path = RAIZ_PROJETO) -> StatusAtualizacao:
    """Consulta origin via `git fetch` e compara HEAD com a branch remota."""
    agora_ts = time.monotonic()
    if not (repo_dir / ".git").exists():
        return StatusAtualizacao(verificado=True, erro="Repositório Git não encontrado.", verificado_em=agora_ts)
    if shutil.which("git") is None:
        return StatusAtualizacao(verificado=True, erro="Git não instalado neste computador.", verificado_em=agora_ts)

    try:
        br = _rodar_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, timeout=5.0)
        branch = (br.stdout or "").strip() or "main"
        if branch == "HEAD":
            return StatusAtualizacao(verificado=True, erro="Repositório em estado detached HEAD.", verificado_em=agora_ts)

        fetch = _rodar_cmd(["git", "fetch", "origin", branch, "--quiet"], cwd=repo_dir, timeout=_TIMEOUT_FETCH_SEG)
        if fetch.returncode != 0:
            msg = (fetch.stderr or "").strip().splitlines()
            return StatusAtualizacao(
                verificado=True,
                branch=branch,
                erro=msg[-1] if msg else "Sem acesso ao GitHub no momento.",
                verificado_em=agora_ts,
            )

        local_h = _rodar_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, timeout=5.0).stdout.strip()
        remoto_ref = f"origin/{branch}"
        remoto_h = _rodar_cmd(["git", "rev-parse", "--short", remoto_ref], cwd=repo_dir, timeout=5.0).stdout.strip()

        log = _rodar_cmd(
            ["git", "log", "--pretty=format:%h|%s", f"HEAD..{remoto_ref}", "-n", "15"],
            cwd=repo_dir,
            timeout=5.0,
        )
        commits: list[dict[str, str]] = []
        for linha in (log.stdout or "").splitlines():
            if "|" in linha:
                h, msg_c = linha.split("|", 1)
                commits.append({"hash": h.strip(), "mensagem": msg_c.strip()})

        cnt_raw = _rodar_cmd(["git", "rev-list", "--count", f"HEAD..{remoto_ref}"], cwd=repo_dir, timeout=5.0).stdout.strip()
        qtd = int(cnt_raw) if cnt_raw.isdigit() else len(commits)

        st = _rodar_cmd(["git", "status", "--porcelain", "-uno"], cwd=repo_dir, timeout=5.0)
        sujo = bool((st.stdout or "").strip())

        return StatusAtualizacao(
            verificado=True,
            verificando=False,
            disponivel=qtd > 0,
            quantidade=qtd,
            branch=branch,
            commit_atual=local_h,
            commit_remoto=remoto_h,
            commits=commits,
            alteracoes_locais=sujo,
            erro=None,
            verificado_em=agora_ts,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("Falha silenciosa ao verificar atualização: %s", exc)
        return StatusAtualizacao(
            verificado=True,
            erro="Não foi possível conectar ao GitHub (sem internet ou tempo esgotado).",
            verificado_em=agora_ts,
        )


def obter_status_atualizacao(
    *,
    forcar: bool = False,
    assincrono: bool = True,
    repo_dir: Path = RAIZ_PROJETO,
) -> StatusAtualizacao:
    """Retorna status em cache; dispara checagem em background sem bloquear a UI."""
    global _estado_cache, _verificando_agora

    if os.getenv("PYTEST_CURRENT_TEST") and not forcar and assincrono:
        with _lock:
            return _estado_cache or StatusAtualizacao(verificado=True)

    agora_ts = time.monotonic()
    with _lock:
        valido = (
            _estado_cache is not None
            and not forcar
            and (agora_ts - _estado_cache.verificado_em) < _CACHE_TTL_SEG
        )
        if valido and _estado_cache is not None:
            return _estado_cache
        if not assincrono:
            _verificando_agora = True
        else:
            if not _verificando_agora:
                _verificando_agora = True
                threading.Thread(
                    target=_executar_verificacao_bg,
                    args=(repo_dir,),
                    daemon=True,
                    name="lavie-update-check",
                ).start()
            return StatusAtualizacao(
                verificado=False,
                verificando=True,
                disponivel=bool(_estado_cache.disponivel) if _estado_cache else False,
                quantidade=int(_estado_cache.quantidade) if _estado_cache else 0,
                commits=list(_estado_cache.commits) if _estado_cache else [],
            )

    res = verificar_atualizacao_sincrono(repo_dir=repo_dir)
    with _lock:
        _estado_cache = res
        _verificando_agora = False
    return res


def _executar_verificacao_bg(repo_dir: Path) -> None:
    global _estado_cache, _verificando_agora
    try:
        res = verificar_atualizacao_sincrono(repo_dir=repo_dir)
    except Exception:
        logger.exception("Erro inesperado ao verificar atualizações em background.")
        res = StatusAtualizacao(verificado=True, erro="Erro ao verificar atualizações.", verificado_em=time.monotonic())
    with _lock:
        _estado_cache = res
        _verificando_agora = False


def aplicar_atualizacao(
    *,
    repo_dir: Path = RAIZ_PROJETO,
    python_exe: Path | None = None,
) -> dict[str, Any]:
    """Executa git pull --ff-only e atualiza requirements.txt se tiver mudado."""
    if not (repo_dir / ".git").exists() or shutil.which("git") is None:
        return {"ok": False, "mensagem": "Git não disponível nesta instalação."}

    try:
        st = _rodar_cmd(["git", "status", "--porcelain", "-uno"], cwd=repo_dir, timeout=5.0)
        if (st.stdout or "").strip():
            return {
                "ok": False,
                "mensagem": "Existem alterações locais pendentes no código. Resolva antes de atualizar automaticamente.",
            }

        br = _rodar_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, timeout=5.0)
        branch = (br.stdout or "").strip() or "main"
        head_antes = _rodar_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, timeout=5.0).stdout.strip()
        head_antes_full = _rodar_cmd(["git", "rev-parse", "HEAD"], cwd=repo_dir, timeout=5.0).stdout.strip()

        pull = _rodar_cmd(["git", "pull", "--ff-only", "origin", branch], cwd=repo_dir, timeout=_TIMEOUT_PULL_SEG)
        if pull.returncode != 0:
            detalhe = (pull.stderr or pull.stdout or "").strip().splitlines()
            return {
                "ok": False,
                "mensagem": f"Não foi possível baixar a atualização ({detalhe[-1] if detalhe else 'erro no git pull'}).",
            }

        head_depois = _rodar_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, timeout=5.0).stdout.strip()
        head_depois_full = _rodar_cmd(["git", "rev-parse", "HEAD"], cwd=repo_dir, timeout=5.0).stdout.strip()

        if head_antes_full == head_depois_full:
            _limpar_cache()
            return {"ok": True, "atualizado": False, "mensagem": "O sistema já estava na versão mais recente."}

        diff_req = _rodar_cmd(
            ["git", "diff", "--name-only", head_antes_full, head_depois_full],
            cwd=repo_dir,
            timeout=10.0,
        )
        mudou_req = "requirements.txt" in {ln.strip() for ln in (diff_req.stdout or "").splitlines()}
        deps_atualizadas = False
        if mudou_req:
            py = python_exe or Path(sys.executable)
            pip_res = _rodar_cmd(
                [str(py), "-m", "pip", "install", "-r", "requirements.txt"],
                cwd=repo_dir,
                timeout=_TIMEOUT_PIP_SEG,
            )
            if pip_res.returncode != 0:
                return {
                    "ok": False,
                    "mensagem": "Código baixado, mas falhou ao atualizar requirements.txt. Execute atualizar.bat.",
                }
            deps_atualizadas = True

        _limpar_cache()
        logger.info("Atualização aplicada: %s -> %s (deps=%s)", head_antes, head_depois, deps_atualizadas)
        return {
            "ok": True,
            "atualizado": True,
            "commit_antes": head_antes,
            "commit_depois": head_depois,
            "deps_atualizadas": deps_atualizadas,
            "mensagem": f"Sistema atualizado ({head_antes} → {head_depois}).",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "mensagem": "Tempo esgotado ao baixar atualização do GitHub. Tente novamente."}
    except OSError as exc:
        logger.exception("Erro de sistema ao atualizar:")
        return {"ok": False, "mensagem": f"Erro ao executar atualização: {exc}"}
