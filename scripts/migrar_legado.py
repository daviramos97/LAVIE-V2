"""Migra o banco SQLite legado (v1) para o schema canônico v2.

Uso:
    .venv\\Scripts\\python scripts\\migrar_legado.py --origem "%LEGADO_DB%" --destino dados_dev\\lavie.db [--forcar]

Lê o banco legado estritamente em modo somente leitura (URI ?mode=ro), grava tudo em
um arquivo temporário dentro de uma única transação, executa verificações críticas e
informativas, gera relatorio_migracao.md ao lado do destino e só substitui --destino
se todas as verificações críticas passarem.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
if str(RAIZ_PROJETO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROJETO))

from app.migrar import aplicar_migracoes
from app.services.auth import SENHA_INICIAL, gerar_hash_senha
from app.util.datas import agora
from scripts._migrar_cadastros import migrar_cadastros
from scripts._migrar_conversoes import RegistroMigracao, carregar_mapa
from scripts._migrar_despesas import migrar_despesas_e_comissoes
from scripts._migrar_relatorio import gerar_relatorio_md, gerar_resumo_console
from scripts._migrar_vendas import migrar_vendas
from scripts._migrar_verificacao import ResultadoVerificacao, executar_verificacoes

MAPA_PADRAO = Path(__file__).resolve().parent / "mapa_legado.json"


def _abrir_legado_ro(caminho: Path) -> sqlite3.Connection:
    if not caminho.exists():
        raise FileNotFoundError(f"Banco legado não encontrado: {caminho}")
    uri = f"file:{quote(caminho.resolve().as_posix(), safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _fazer_backup_destino(destino: Path) -> Path:
    backup = Path(f"{destino}.bak")
    try:
        src = sqlite3.connect(destino)
        try:
            dst = sqlite3.connect(backup)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    except sqlite3.Error:
        shutil.copy2(destino, backup)
    return backup


def _remover_arquivos_auxiliares(caminho_db: Path) -> None:
    for sufixo in ("-wal", "-shm", "-journal"):
        aux = Path(f"{caminho_db}{sufixo}")
        if aux.exists():
            aux.unlink(missing_ok=True)


def migrar_banco(
    origem: Path,
    destino: Path,
    *,
    forcar: bool = False,
    caminho_mapa: Path = MAPA_PADRAO,
    hook_pos_carga: Callable[[sqlite3.Connection], None] | None = None,
) -> tuple[ResultadoVerificacao, RegistroMigracao, Path]:
    """Executa a migração completa de origem (RO) para destino com atomicidade e relatório."""
    if destino.exists() and not forcar:
        raise FileExistsError(
            f"O destino já existe: {destino}. Use --forcar para sobrescrever (com backup .bak)."
        )

    mapa = carregar_mapa(caminho_mapa)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = destino.parent / f".{destino.name}.tmp.{os.getpid()}"
    tmp_db.unlink(missing_ok=True)
    _remover_arquivos_auxiliares(tmp_db)

    relatorio_path = destino.parent / "relatorio_migracao.md"
    reg = RegistroMigracao()

    orig = _abrir_legado_ro(origem)
    dest: sqlite3.Connection | None = None
    try:
        aplicar_migracoes(tmp_db)
        dest = sqlite3.connect(tmp_db, isolation_level=None)
        dest.row_factory = sqlite3.Row
        dest.execute("PRAGMA foreign_keys = ON")

        dest.execute("BEGIN IMMEDIATE")
        try:
            ctx = migrar_cadastros(orig, dest, mapa, reg)
            max_num, vendas_comissao = migrar_vendas(orig, dest, mapa, reg, ctx)
            migrar_despesas_e_comissoes(orig, dest, mapa, reg, ctx, vendas_comissao)

            dest.execute(
                "INSERT OR REPLACE INTO config (chave, valor) VALUES ('proximo_numero_pedido', ?)",
                (str(max_num + 1),),
            )
            dest.execute(
                "INSERT OR REPLACE INTO config (chave, valor) VALUES ('senha_hash', ?)",
                (gerar_hash_senha(SENHA_INICIAL),),
            )
            dest.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('sync_seq', '0')")

            if hook_pos_carga is not None:
                hook_pos_carga(dest)

            dest.execute("COMMIT")
        except Exception:
            if dest.in_transaction:
                dest.execute("ROLLBACK")
            raise

        verif = executar_verificacoes(orig, dest, mapa, reg)
        md = gerar_relatorio_md(origem, destino, verif, reg, agora())
        relatorio_path.write_text(md, encoding="utf-8")

        dest.close()
        dest = None
        orig.close()
        orig = None

        if verif.criticas_ok:
            if destino.exists():
                _fazer_backup_destino(destino)
                _remover_arquivos_auxiliares(destino)
            _remover_arquivos_auxiliares(tmp_db)
            os.replace(tmp_db, destino)
        else:
            tmp_db.unlink(missing_ok=True)
            _remover_arquivos_auxiliares(tmp_db)

        return verif, reg, relatorio_path
    except Exception:
        if dest is not None:
            dest.close()
        if orig is not None:
            orig.close()
        tmp_db.unlink(missing_ok=True)
        _remover_arquivos_auxiliares(tmp_db)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migra banco legado (v1) para o schema v2.")
    parser.add_argument("--origem", required=True, help="Caminho do sistema.db legado (lido somente leitura)")
    parser.add_argument("--destino", required=True, help="Caminho do banco lavie.db de destino")
    parser.add_argument("--forcar", action="store_true", help="Sobrescreve --destino (fazendo backup .bak)")
    parser.add_argument("--mapa", default=str(MAPA_PADRAO), help="Caminho do mapa_legado.json")
    args = parser.parse_args(argv)

    try:
        verif, reg, relatorio_path = migrar_banco(
            Path(args.origem),
            Path(args.destino),
            forcar=args.forcar,
            caminho_mapa=Path(args.mapa),
        )
    except FileExistsError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    except PermissionError as exc:
        print(
            f"ERRO: Não foi possível substituir {args.destino} porque o arquivo está em uso "
            f"(feche o servidor/sistema antes de rodar com --forcar): {exc}",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        print(f"ERRO durante a migração: {exc}", file=sys.stderr)
        return 1

    print(gerar_resumo_console(verif, reg, relatorio_path))
    return 0 if verif.criticas_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
