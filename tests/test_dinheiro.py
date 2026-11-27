"""Testes dos utilitários monetários (app/util/dinheiro.py)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.util.dinheiro import aplicar_percentual, brl, para_centavos, ratear


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("1.234,56", 123456),
        ("1234.56", 123456),
        ("1,234.56", 123456),
        ("R$ 10", 1000),
        ("R$ 1.234,56", 123456),
        ("  r$ 0,05  ", 5),
        ("-R$ 12,34", -1234),
        ("R$ -12,34", -1234),
        ("0", 0),
        ("0,00", 0),
        (10, 1000),
        (0, 0),
        (Decimal("19.99"), 1999),
        ("1.000.000", 100000000),
    ],
)
def test_para_centavos_formatos(entrada, esperado: int) -> None:
    assert para_centavos(entrada) == esperado


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("10.005", 1001),
        ("10.015", 1002),
        ("10.025", 1003),
        ("10,004", 1000),
        (Decimal("0.005"), 1),
        (Decimal("0.015"), 2),
        (Decimal("-0.005"), -1),
    ],
)
def test_para_centavos_arredondamento_half_up(entrada, esperado: int) -> None:
    assert para_centavos(entrada) == esperado


@pytest.mark.parametrize("invalido", ["", "   ", None, "R$", "abc", "1,2,3", True])
def test_para_centavos_invalidos(invalido) -> None:
    with pytest.raises(ValueError):
        para_centavos(invalido)


def test_ratear_soma_exata_e_ultima_recebe_diferenca() -> None:
    assert ratear(100, 3) == [33, 33, 34]
    assert sum(ratear(100, 3)) == 100

    assert ratear(1000, 3) == [333, 333, 334]
    assert sum(ratear(1000, 3)) == 1000

    assert ratear(100, 1) == [100]
    assert ratear(0, 4) == [0, 0, 0, 0]
    assert ratear(10, 4) == [2, 2, 2, 4]


def test_ratear_parcelas_invalidas() -> None:
    with pytest.raises(ValueError):
        ratear(100, 0)
    with pytest.raises(ValueError):
        ratear(100, -2)


@pytest.mark.parametrize(
    ("centavos", "esperado"),
    [
        (0, "R$ 0,00"),
        (None, "R$ 0,00"),
        (5, "R$ 0,05"),
        (1000, "R$ 10,00"),
        (123456, "R$ 1.234,56"),
        (100000000, "R$ 1.000.000,00"),
        (-150, "-R$ 1,50"),
    ],
)
def test_brl(centavos, esperado: str) -> None:
    assert brl(centavos) == esperado


def test_aplicar_percentual_half_up() -> None:
    assert aplicar_percentual(10000, 31.25) == 3125
    assert aplicar_percentual(200, 31.25) == 63  # 62.5 -> 63 (ROUND_HALF_UP)
    assert aplicar_percentual(100, 31.25) == 31  # 31.25 -> 31
    assert aplicar_percentual(1000, 0) == 0
