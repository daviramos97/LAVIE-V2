"""Testes do runner de migrações (app/migrar.py)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.migrar import MIGRATIONS_DIR, _listar_migracoes, aplicar_migracoes


def test_migracao_inicial_idempotencia_e_seed(tmp_path: Path) -> None:
    banco = tmp_path / "lavie.db"
    ultima_versao = _listar_migracoes(MIGRATIONS_DIR)[-1][0]

    v1 = aplicar_migracoes(banco)
    assert v1 == ultima_versao

    # Rodar novamente não altera nada e não gera backup desnecessário
    v2 = aplicar_migracoes(banco)
    assert v2 == ultima_versao
    assert not (tmp_path / f"lavie.db.antes-v{ultima_versao}.bak").exists()

    with sqlite3.connect(banco) as conn:
        user_version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert user_version == ultima_versao

        configs = dict(conn.execute("SELECT chave, valor FROM config").fetchall())
        assert configs["empresa_nome"] == "La Vie en Parfum"
        assert configs["proximo_numero_pedido"] == "1"
        assert configs["comissao_padrao"] == "31.25"
        assert configs["estoque_minimo_padrao"] == "5"
        assert configs["sync_seq"] == "0"

        categorias = {
            row[0] for row in conn.execute("SELECT nome FROM categorias_despesa").fetchall()
        }
        assert categorias == {
            "Insumos",
            "Embalagem",
            "Marketing",
            "Equipamento",
            "Comissões",
            "Fixa",
            "Estudo",
            "Outros",
        }


def test_migracao_cria_backup_e_faz_rollback_em_erro(tmp_path: Path) -> None:
    banco = tmp_path / "lavie.db"
    pasta_mig = tmp_path / "migs"
    pasta_mig.mkdir()

    (pasta_mig / "0001_init.sql").write_text(
        "CREATE TABLE itens (id INTEGER PRIMARY KEY, nome TEXT NOT NULL);\n"
        "INSERT INTO itens (nome) VALUES ('inicial');\n",
        encoding="utf-8",
    )
    assert aplicar_migracoes(banco, pasta_migracoes=pasta_mig) == 1

    # Segunda migração com erro na segunda instrução -> deve criar backup e reverter tudo
    (pasta_mig / "0002_com_erro.sql").write_text(
        "INSERT INTO itens (nome) VALUES ('nao_deve_persistir');\n"
        "INSERT INTO tabela_inexistente VALUES (1);\n",
        encoding="utf-8",
    )
    with pytest.raises(sqlite3.Error):
        aplicar_migracoes(banco, pasta_migracoes=pasta_mig)

    assert (tmp_path / "lavie.db.antes-v1.bak").exists()

    with sqlite3.connect(banco) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        nomes = [row[0] for row in conn.execute("SELECT nome FROM itens").fetchall()]
        assert nomes == ["inicial"]
