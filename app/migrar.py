"""Runner de migrações SQL numeradas baseado em PRAGMA user_version."""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

from app.config import RAIZ_PROJETO

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = RAIZ_PROJETO / "migrations"
_PADRAO_MIGRACAO = re.compile(r"^(\d+)_.*\.sql$")


def _listar_migracoes(pasta: Path) -> list[tuple[int, Path]]:
    if not pasta.exists():
        return []
    encontradas: list[tuple[int, Path]] = []
    for arquivo in pasta.iterdir():
        if not arquivo.is_file():
            continue
        match = _PADRAO_MIGRACAO.match(arquivo.name)
        if match:
            encontradas.append((int(match.group(1)), arquivo))
    encontradas.sort(key=lambda item: item[0])
    return encontradas


def _banco_tem_dados(conn: sqlite3.Connection) -> bool:
    linha = conn.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' LIMIT 1"
    ).fetchone()
    return linha is not None


def _fazer_backup(conn: sqlite3.Connection, caminho_db: Path, versao_atual: int) -> Path:
    destino = caminho_db.parent / f"{caminho_db.name}.antes-v{versao_atual}.bak"
    backup_conn = sqlite3.connect(destino)
    try:
        conn.backup(backup_conn)
    finally:
        backup_conn.close()
    logger.info("Backup criado antes da migração: %s", destino)
    return destino


def aplicar_migracoes(
    caminho_db: str | Path,
    pasta_migracoes: Path | None = None,
) -> int:
    """Aplica migrações pendentes em ordem numérica e devolve a versão final.

    - Idempotente: migrações com número <= PRAGMA user_version são ignoradas.
    - Cria backup `<nome>.antes-v{N}.bak` se o banco já tiver dados e houver pendências.
    - Executa cada script dentro de uma transação explícita junto com user_version.
    """
    caminho = Path(caminho_db)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    pasta = pasta_migracoes if pasta_migracoes is not None else MIGRATIONS_DIR
    migracoes = _listar_migracoes(pasta)

    conn = sqlite3.connect(caminho, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        versao_atual = int(conn.execute("PRAGMA user_version").fetchone()[0])
        pendentes = [(num, arq) for num, arq in migracoes if num > versao_atual]

        if not pendentes:
            return versao_atual

        if _banco_tem_dados(conn):
            _fazer_backup(conn, caminho, versao_atual)

        for numero, arquivo in pendentes:
            sql = arquivo.read_text(encoding="utf-8")
            # executescript faz commit implícito antes de rodar; envolver todo o
            # conteúdo com BEGIN IMMEDIATE ... COMMIT garante atomicidade real.
            script = (
                "BEGIN IMMEDIATE;\n"
                f"{sql}\n"
                f"PRAGMA user_version = {numero};\n"
                "COMMIT;\n"
            )
            try:
                conn.executescript(script)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                logger.exception("Falha ao aplicar migração %s", arquivo.name)
                raise
            versao_atual = numero
            logger.info("Migração aplicada: %s (versão %d)", arquivo.name, versao_atual)

        return versao_atual
    finally:
        conn.close()
