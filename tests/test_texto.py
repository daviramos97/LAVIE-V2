"""Testes dos utilitários de texto e função SQL norm() (app/util/texto.py)."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Cliente
from app.util.texto import cpf_valido, formatar_cpf, formatar_telefone, normalizar, so_digitos


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("  João   da  Conceição  ", "joao da conceicao"),
        ("ÁÉÍÓÚ Ç Ñ Ü", "aeiou c n u"),
        ("La Vie en Parfum", "la vie en parfum"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalizar(entrada, esperado: str) -> None:
    assert normalizar(entrada) == esperado


@pytest.mark.parametrize(
    ("cpf", "valido"),
    [
        ("52998224725", True),
        ("529.982.247-25", True),
        ("11144477735", True),
        ("52998224724", False),
        ("11111111111", False),
        ("000.000.000-00", False),
        ("1234567890", False),
        ("", False),
        (None, False),
    ],
)
def test_cpf_valido(cpf, valido: bool) -> None:
    assert cpf_valido(cpf) is valido


def test_formatadores_e_digitos() -> None:
    assert so_digitos("(11) 98765-4321") == "11987654321"
    assert formatar_telefone("11987654321") == "(11) 98765-4321"
    assert formatar_telefone("1133445566") == "(11) 3344-5566"
    assert formatar_cpf("52998224725") == "529.982.247-25"


def test_funcao_sql_norm_em_like(db: Session) -> None:
    db.add_all(
        [
            Cliente(nome="João Álvares"),
            Cliente(nome="Maria José"),
            Cliente(nome="Carlos Eduardo"),
        ]
    )
    db.commit()

    nomes = db.execute(
        text("SELECT nome FROM clientes WHERE norm(nome) LIKE '%' || norm(:q) || '%' ORDER BY nome"),
        {"q": "  JOAO   ALVARES "},
    ).scalars().all()
    assert nomes == ["João Álvares"]

    nomes_jose = db.execute(
        text("SELECT nome FROM clientes WHERE norm(nome) LIKE '%' || norm(:q) || '%'"),
        {"q": "jose"},
    ).scalars().all()
    assert nomes_jose == ["Maria José"]
