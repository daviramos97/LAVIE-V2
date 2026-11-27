"""Núcleo de snapshot consistente, download, upload, conflito e rotação de backups."""

from __future__ import annotations

import logging
import os
import re
import socket
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from app._sync_trava import atualizar_heartbeat
from app.util.datas import FUSO_BRASILIA, agora, hoje

logger = logging.getLogger(__name__)

NOME_BANCO_DRIVE = "lavie.db"
MAX_BACKUPS_DIARIOS = 30
_PADRAO_BACKUP_DIARIO = re.compile(r"^lavie_(\d{4}-\d{2}-\d{2})\.db$")


class StatusInicio(StrEnum):
    """Resultado da comparação Drive vs banco local na inicialização."""

    BAIXADO = "BAIXADO"
    ATUALIZADO = "ATUALIZADO"
    CONFLITO_LOCAL_MAIS_NOVO = "CONFLITO_LOCAL_MAIS_NOVO"


class EstadoSync(StrEnum):
    """Estados exibidos no indicador de sincronização da barra superior."""

    DEV = "DEV"
    SINCRONIZADO = "SINCRONIZADO"
    SALVANDO = "SALVANDO"
    PENDENTE_ENVIO = "PENDENTE_ENVIO"


@dataclass(frozen=True)
class InfoBanco:
    """Metadados de sincronização lidos de um arquivo SQLite."""

    caminho: Path
    existe: bool
    sync_seq: int = 0
    sync_ultima_maquina: str = ""
    sync_ultimo_envio: str = ""
    modificado_em: str = ""


@dataclass(frozen=True)
class ResultadoInicio:
    """Resultado detalhado de baixar_do_drive(), comparável diretamente a StatusInicio."""

    status: StatusInicio
    local: InfoBanco
    drive: InfoBanco
    backup_local: Path | None = None

    def __eq__(self, other: object) -> bool:
        if isinstance(other, StatusInicio):
            return self.status == other
        if isinstance(other, str):
            return self.status.value == other
        if isinstance(other, ResultadoInicio):
            return (
                self.status == other.status
                and self.local == other.local
                and self.drive == other.drive
                and self.backup_local == other.backup_local
            )
        return NotImplemented


def _abrir_somente_leitura(caminho: Path) -> sqlite3.Connection:
    uri = f"{caminho.resolve().as_uri()}?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=5.0)


def _remover_auxiliares_wal(caminho_db: Path) -> None:
    for sufixo in ("-wal", "-shm"):
        aux = Path(f"{caminho_db}{sufixo}")
        if aux.exists():
            try:
                aux.unlink()
            except OSError:
                pass


def ler_metadados_sync(caminho_db: str | Path) -> InfoBanco:
    """Lê metadados de sincronização da tabela config em modo somente leitura."""
    caminho = Path(caminho_db)
    if not caminho.is_file():
        return InfoBanco(caminho=caminho, existe=False)

    modificado_em = ""
    try:
        dt_mod = datetime.fromtimestamp(caminho.stat().st_mtime, tz=FUSO_BRASILIA)
        modificado_em = dt_mod.strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        pass

    chaves: dict[str, str] = {}
    conn: sqlite3.Connection | None = None
    try:
        conn = _abrir_somente_leitura(caminho)
        linhas = conn.execute(
            "SELECT chave, valor FROM config "
            "WHERE chave IN ('sync_seq', 'sync_ultima_maquina', 'sync_ultimo_envio')"
        ).fetchall()
        chaves = {str(k): str(v) for k, v in linhas}
    except sqlite3.Error:
        pass
    finally:
        if conn is not None:
            conn.close()

    try:
        seq = int(chaves.get("sync_seq", "0") or 0)
    except ValueError:
        seq = 0

    return InfoBanco(
        caminho=caminho,
        existe=True,
        sync_seq=seq,
        sync_ultima_maquina=chaves.get("sync_ultima_maquina", ""),
        sync_ultimo_envio=chaves.get("sync_ultimo_envio", ""),
        modificado_em=modificado_em,
    )


def ler_sync_seq(caminho_db: str | Path) -> int:
    """Lê config.sync_seq em modo somente leitura (retorna 0 se não existir)."""
    return ler_metadados_sync(caminho_db).sync_seq


def gerar_snapshot_consistente(origem_db: str | Path, destino_tmp: str | Path) -> Path:
    """Gera snapshot consistente via SQLite Online Backup API em journal_mode=DELETE."""
    origem = Path(origem_db)
    destino = Path(destino_tmp)
    if not origem.is_file():
        raise FileNotFoundError(f"Banco de origem não encontrado: {origem}")

    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino.unlink()
    _remover_auxiliares_wal(destino)

    src: sqlite3.Connection | None = None
    dst: sqlite3.Connection | None = None
    try:
        src = sqlite3.connect(origem, timeout=15.0)
        dst = sqlite3.connect(destino, timeout=15.0)
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
        dst.commit()
    except Exception:
        if dst is not None:
            dst.close()
            dst = None
        if destino.exists():
            try:
                destino.unlink()
            except OSError:
                pass
        _remover_auxiliares_wal(destino)
        raise
    finally:
        if dst is not None:
            dst.close()
        if src is not None:
            src.close()

    _remover_auxiliares_wal(destino)
    verif = _abrir_somente_leitura(destino)
    try:
        resultado = verif.execute("PRAGMA quick_check").fetchall()
        modo = str(verif.execute("PRAGMA journal_mode").fetchone()[0]).upper()
    finally:
        verif.close()

    if resultado != [("ok",)]:
        destino.unlink(missing_ok=True)
        raise RuntimeError(f"Snapshot falhou no PRAGMA quick_check: {resultado}")
    if modo != "DELETE":
        destino.unlink(missing_ok=True)
        raise RuntimeError(f"Snapshot ficou em journal_mode inesperado: {modo}")
    return destino


def _substituir_banco_com_snapshot(origem_db: Path, destino_db: Path) -> None:
    destino_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino_db.parent / f"{destino_db.name}.{os.getpid()}.tmp"
    gerar_snapshot_consistente(origem_db, tmp)
    _remover_auxiliares_wal(destino_db)
    os.replace(tmp, destino_db)
    _remover_auxiliares_wal(destino_db)


def baixar_do_drive(drive_dir: str | Path, local_db: str | Path) -> ResultadoInicio:
    """Compara sync_seq entre Drive e cópia local e baixa se necessário."""
    pasta_drive = Path(drive_dir)
    drive_db = pasta_drive / NOME_BANCO_DRIVE
    local = Path(local_db)

    info_local = ler_metadados_sync(local)
    info_drive = ler_metadados_sync(drive_db)

    if not info_drive.existe:
        if info_local.existe and info_local.sync_seq > 0:
            return ResultadoInicio(StatusInicio.CONFLITO_LOCAL_MAIS_NOVO, info_local, info_drive)
        return ResultadoInicio(StatusInicio.ATUALIZADO, info_local, info_drive)

    if not info_local.existe or info_drive.sync_seq > info_local.sync_seq:
        backup_local: Path | None = None
        if info_local.existe:
            ts = datetime.now(FUSO_BRASILIA).strftime("%Y%m%d_%H%M%S")
            backup_local = local.parent / f"lavie_antes_baixar_{ts}.db"
            gerar_snapshot_consistente(local, backup_local)
        _substituir_banco_com_snapshot(drive_db, local)
        return ResultadoInicio(
            StatusInicio.BAIXADO,
            ler_metadados_sync(local),
            info_drive,
            backup_local=backup_local,
        )

    if info_drive.sync_seq == info_local.sync_seq:
        return ResultadoInicio(StatusInicio.ATUALIZADO, info_local, info_drive)

    return ResultadoInicio(StatusInicio.CONFLITO_LOCAL_MAIS_NOVO, info_local, info_drive)


def resolver_conflito(
    drive_dir: str | Path,
    local_db: str | Path,
    manter: Literal["local", "drive"],
) -> Path | None:
    """Resolve CONFLITO_LOCAL_MAIS_NOVO salvando a cópia descartada em backups/conflito_*.db."""
    pasta_drive = Path(drive_dir)
    drive_db = pasta_drive / NOME_BANCO_DRIVE
    local = Path(local_db)
    backups_dir = pasta_drive / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(FUSO_BRASILIA).strftime("%Y%m%d_%H%M%S")

    if manter == "local":
        backup_descartado: Path | None = None
        if drive_db.is_file():
            backup_descartado = backups_dir / f"conflito_drive_{ts}.db"
            gerar_snapshot_consistente(drive_db, backup_descartado)
        enviar_para_drive(local, pasta_drive)
        return backup_descartado

    if manter == "drive":
        backup_descartado = None
        if local.is_file():
            backup_descartado = backups_dir / f"conflito_local_{ts}.db"
            gerar_snapshot_consistente(local, backup_descartado)
        _substituir_banco_com_snapshot(drive_db, local)
        return backup_descartado

    raise ValueError(f"Opção inválida para resolver conflito: {manter!r}")


def rotacionar_backups_diarios(
    backups_dir: str | Path,
    max_backups: int = MAX_BACKUPS_DIARIOS,
) -> list[Path]:
    """Mantém apenas os `max_backups` arquivos lavie_AAAA-MM-DD.db mais recentes."""
    pasta = Path(backups_dir)
    if not pasta.is_dir():
        return []

    diarios = sorted(
        (p for p in pasta.iterdir() if p.is_file() and _PADRAO_BACKUP_DIARIO.match(p.name)),
        key=lambda p: p.name,
    )
    removidos: list[Path] = []
    if len(diarios) > max_backups:
        for antigo in diarios[: len(diarios) - max_backups]:
            try:
                antigo.unlink()
                removidos.append(antigo)
            except OSError:
                logger.warning("Não foi possível remover backup antigo: %s", antigo)
    return removidos


def _registrar_metadados_envio(local_db: Path, maquina: str, momento: str) -> int:
    conn = sqlite3.connect(local_db, timeout=10.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        linha = conn.execute("SELECT valor FROM config WHERE chave = 'sync_seq'").fetchone()
        atual = int(linha[0]) if linha and str(linha[0]).strip() else 0
        novo_seq = atual + 1
        conn.executemany(
            "INSERT INTO config (chave, valor) VALUES (?, ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            [
                ("sync_seq", str(novo_seq)),
                ("sync_ultima_maquina", maquina),
                ("sync_ultimo_envio", momento),
            ],
        )
        conn.commit()
        return novo_seq
    finally:
        conn.close()


def enviar_para_drive(
    local_db: str | Path,
    drive_dir: str | Path,
    *,
    maquina: str | None = None,
    data_hoje: date | None = None,
    max_backups: int = MAX_BACKUPS_DIARIOS,
) -> dict[str, Any]:
    """Incrementa sync_seq, envia snapshot atômico ao Drive, gera backup diário e heartbeat."""
    local = Path(local_db)
    pasta_drive = Path(drive_dir)
    maquina_ref = (maquina or socket.gethostname()).strip()

    if not pasta_drive.exists() or not pasta_drive.is_dir():
        return {
            "ok": False,
            "estado": EstadoSync.PENDENTE_ENVIO.value,
            "sync_seq": ler_sync_seq(local),
            "ultimo_envio": None,
            "maquina": maquina_ref,
            "mensagem": "Pasta do Google Drive indisponível. O sistema continuará local e tentará reenviar.",
        }

    momento = agora()
    dia_iso = (data_hoje or hoje()).isoformat()
    tmp_drive = pasta_drive / f"{NOME_BANCO_DRIVE}.tmp"
    destino_drive = pasta_drive / NOME_BANCO_DRIVE

    try:
        novo_seq = _registrar_metadados_envio(local, maquina_ref, momento)
        gerar_snapshot_consistente(local, tmp_drive)
        os.replace(tmp_drive, destino_drive)

        backups_dir = pasta_drive / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        destino_diario = backups_dir / f"lavie_{dia_iso}.db"
        if not destino_diario.exists():
            tmp_backup = backups_dir / f"lavie_{dia_iso}.db.tmp"
            gerar_snapshot_consistente(destino_drive, tmp_backup)
            os.replace(tmp_backup, destino_diario)
        rotacionar_backups_diarios(backups_dir, max_backups=max_backups)

        atualizar_heartbeat(pasta_drive, maquina=maquina_ref)
        return {
            "ok": True,
            "estado": EstadoSync.SINCRONIZADO.value,
            "sync_seq": novo_seq,
            "ultimo_envio": momento,
            "maquina": maquina_ref,
            "mensagem": "Sincronizado com o Google Drive.",
        }
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        logger.warning("Falha ao enviar snapshot para o Drive (%s): %s", pasta_drive, exc)
        if tmp_drive.exists():
            try:
                tmp_drive.unlink()
            except OSError:
                pass
        return {
            "ok": False,
            "estado": EstadoSync.PENDENTE_ENVIO.value,
            "sync_seq": ler_sync_seq(local),
            "ultimo_envio": None,
            "maquina": maquina_ref,
            "mensagem": "Não foi possível salvar no Google Drive agora. Novo envio será tentado automaticamente.",
        }
