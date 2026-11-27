"""Gerenciamento da trava de uso compartilhada (lavie.lock) no Google Drive."""

from __future__ import annotations

import ctypes
import getpass
import json
import os
import socket
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.util.datas import FUSO_BRASILIA, agora

NOME_ARQUIVO_TRAVA = "lavie.lock"
TTL_TRAVA_SEGUNDOS = 300  # 5 minutos

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5


@dataclass(frozen=True)
class StatusTrava:
    """Resultado da inspeção do arquivo lavie.lock."""

    ativa: bool
    mesma_maquina: bool = False
    maquina: str = ""
    usuario: str = ""
    pid: int | None = None
    iniciado_em: str = ""
    heartbeat_em: str = ""
    idade_segundos: float = 0.0

    @property
    def minutos_desde_heartbeat(self) -> int:
        """Retorna minutos inteiros desde o último heartbeat."""
        return max(0, int(self.idade_segundos // 60))


def pid_esta_vivo(pid: int | None) -> bool:
    """Verifica se um PID está em execução no sistema operacional atual."""
    if pid is None or pid <= 0:
        return False

    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            exit_code = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _caminho_trava(drive_dir: str | Path) -> Path:
    return Path(drive_dir) / NOME_ARQUIVO_TRAVA


def ler_trava(drive_dir: str | Path) -> dict[str, Any] | None:
    """Lê o conteúdo JSON de lavie.lock (retorna None se ausente ou inválido)."""
    arquivo = _caminho_trava(drive_dir)
    if not arquivo.is_file():
        return None
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _parse_momento(texto: str) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.strptime(texto.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=FUSO_BRASILIA)
    except ValueError:
        return None


def verificar_trava(
    drive_dir: str | Path,
    *,
    maquina_atual: str | None = None,
    pid_atual: int | None = None,
    ttl_segundos: int = TTL_TRAVA_SEGUNDOS,
    agora_dt: datetime | None = None,
) -> StatusTrava:
    """Verifica se existe trava ativa em lavie.lock.

    Considera ativa se:
    - outra máquina gravou heartbeat há menos de `ttl_segundos` (padrão 5 min); ou
    - a mesma máquina gravou um PID diferente que ainda está em execução.
    """
    dados = ler_trava(drive_dir)
    if not dados:
        return StatusTrava(ativa=False)

    maquina_ref = (maquina_atual or socket.gethostname()).strip()
    pid_ref = os.getpid() if pid_atual is None else int(pid_atual)

    maquina_trava = str(dados.get("maquina") or "").strip()
    usuario_trava = str(dados.get("usuario") or "").strip()
    iniciado_em = str(dados.get("iniciado_em") or "").strip()
    heartbeat_em = str(dados.get("heartbeat_em") or iniciado_em).strip()

    pid_bruto = dados.get("pid")
    try:
        pid_trava = int(pid_bruto) if pid_bruto is not None else None
    except (TypeError, ValueError):
        pid_trava = None

    agora_ref = agora_dt or datetime.now(FUSO_BRASILIA)
    hb_dt = _parse_momento(heartbeat_em)
    idade = max(0.0, (agora_ref - hb_dt).total_seconds()) if hb_dt else float(ttl_segundos + 1)

    mesma_maquina = bool(maquina_trava) and maquina_trava.lower() == maquina_ref.lower()
    if mesma_maquina:
        ativa = (pid_trava is not None) and (pid_trava != pid_ref) and pid_esta_vivo(pid_trava)
    else:
        ativa = hb_dt is not None and idade < ttl_segundos

    return StatusTrava(
        ativa=ativa,
        mesma_maquina=mesma_maquina,
        maquina=maquina_trava,
        usuario=usuario_trava,
        pid=pid_trava,
        iniciado_em=iniciado_em,
        heartbeat_em=heartbeat_em,
        idade_segundos=idade,
    )


def adquirir_trava(
    drive_dir: str | Path,
    *,
    maquina: str | None = None,
    usuario: str | None = None,
    pid: int | None = None,
    iniciado_em: str | None = None,
) -> dict[str, Any]:
    """Cria ou atualiza lavie.lock de forma atômica para a máquina atual."""
    pasta = Path(drive_dir)
    pasta.mkdir(parents=True, exist_ok=True)
    momento = agora()
    dados = {
        "maquina": (maquina or socket.gethostname()).strip(),
        "usuario": (usuario or getpass.getuser()).strip(),
        "pid": os.getpid() if pid is None else int(pid),
        "iniciado_em": iniciado_em or momento,
        "heartbeat_em": momento,
    }
    destino = _caminho_trava(pasta)
    tmp = pasta / f"{NOME_ARQUIVO_TRAVA}.{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, destino)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return dados


def atualizar_heartbeat(
    drive_dir: str | Path,
    *,
    maquina: str | None = None,
    usuario: str | None = None,
    pid: int | None = None,
) -> dict[str, Any]:
    """Atualiza heartbeat_em em lavie.lock preservando iniciado_em da sessão atual."""
    maquina_ref = (maquina or socket.gethostname()).strip()
    atual = ler_trava(drive_dir)
    iniciado_em: str | None = None
    if atual and str(atual.get("maquina") or "").strip().lower() == maquina_ref.lower():
        iniciado_em = str(atual.get("iniciado_em") or "").strip() or None
    return adquirir_trava(
        drive_dir,
        maquina=maquina_ref,
        usuario=usuario,
        pid=pid,
        iniciado_em=iniciado_em,
    )


def liberar_trava(drive_dir: str | Path, *, maquina: str | None = None) -> bool:
    """Remove lavie.lock somente se pertencer à máquina atual."""
    arquivo = _caminho_trava(drive_dir)
    dados = ler_trava(drive_dir)
    if not dados:
        return False

    maquina_ref = (maquina or socket.gethostname()).strip()
    maquina_trava = str(dados.get("maquina") or "").strip()
    if maquina_trava.lower() != maquina_ref.lower():
        return False

    try:
        arquivo.unlink()
        return True
    except FileNotFoundError:
        return False
