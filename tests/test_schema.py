"""Garante que os models ORM espelham exatamente o schema SQL das migrações."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Base, views_metadata


def test_tabelas_do_banco_batem_com_models(db: Session) -> None:
    tabelas_banco = set(
        db.execute(
            text(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        )
        .scalars()
        .all()
    )
    tabelas_models = set(Base.metadata.tables.keys())
    assert tabelas_models == tabelas_banco


def test_colunas_de_cada_tabela_batem_com_banco(db: Session) -> None:
    for nome_tabela, tabela_orm in Base.metadata.tables.items():
        linhas = db.execute(text(f"PRAGMA table_info({nome_tabela})")).all()
        colunas_banco = [linha[1] for linha in linhas]
        colunas_model = [col.name for col in tabela_orm.columns]
        assert colunas_model == colunas_banco, f"Divergência de colunas em {nome_tabela}"

        for linha in linhas:
            _, nome_col, _tipo, notnull, _dflt, pk = linha
            col_orm = tabela_orm.columns[nome_col]
            if pk:
                assert col_orm.primary_key, f"{nome_tabela}.{nome_col} deveria ser PK"
            else:
                esperado_nullable = not bool(notnull)
                assert col_orm.nullable == esperado_nullable, (
                    f"{nome_tabela}.{nome_col}: nullable model={col_orm.nullable} "
                    f"!= banco={esperado_nullable}"
                )


def test_views_batem_com_banco(db: Session) -> None:
    views_banco = set(
        db.execute(text("SELECT name FROM sqlite_master WHERE type = 'view'")).scalars().all()
    )
    views_models = set(views_metadata.tables.keys())
    assert views_models == views_banco

    for nome_view, view_orm in views_metadata.tables.items():
        linhas = db.execute(text(f"PRAGMA table_info({nome_view})")).all()
        colunas_banco = [linha[1] for linha in linhas]
        colunas_model = [col.name for col in view_orm.columns]
        assert colunas_model == colunas_banco, f"Divergência na view {nome_view}"
