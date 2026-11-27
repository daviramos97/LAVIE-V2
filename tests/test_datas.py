"""Testes dos utilitários de data e hora (app/util/datas.py)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.util.datas import (
    add_meses,
    agora,
    competencia,
    formatar_data,
    formatar_data_hora,
    formatar_pedido,
    hoje,
    ultimo_dia_do_mes,
)


def test_add_meses_preserva_dia_e_trata_fim_de_mes() -> None:
    base = date(2025, 1, 31)
    assert add_meses(base, 0) == date(2025, 1, 31)
    assert add_meses(base, 1) == date(2025, 2, 28)
    assert add_meses(base, 2) == date(2025, 3, 31)
    assert add_meses(base, 3) == date(2025, 4, 30)


def test_add_meses_ano_bissexto() -> None:
    assert add_meses(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_meses(date(2024, 2, 29), 12) == date(2025, 2, 28)


def test_add_meses_virada_de_ano_e_negativo() -> None:
    assert add_meses(date(2025, 11, 15), 3) == date(2026, 2, 15)
    assert add_meses(date(2026, 1, 31), -1) == date(2025, 12, 31)
    assert add_meses(date(2025, 3, 31), -1) == date(2025, 2, 28)


def test_competencia() -> None:
    assert competencia(date(2026, 5, 19)) == "2026-05"
    assert competencia(datetime(2026, 12, 1, 10, 30)) == "2026-12"
    assert competencia("2026-03-14 08:00:00") == "2026-03"
    with pytest.raises(ValueError):
        competencia("2026")


def test_ultimo_dia_do_mes() -> None:
    assert ultimo_dia_do_mes(2024, 2) == 29
    assert ultimo_dia_do_mes(2025, 2) == 28
    assert ultimo_dia_do_mes(2025, 4) == 30
    assert ultimo_dia_do_mes(2025, 12) == 31


def test_agora_e_hoje() -> None:
    texto_agora = agora()
    assert len(texto_agora) == 19
    assert isinstance(hoje(), date)


def test_formatadores_jinja() -> None:
    assert formatar_data("2026-03-09") == "09/03/2026"
    assert formatar_data(date(2026, 3, 9)) == "09/03/2026"
    assert formatar_data(None) == ""

    assert formatar_data_hora("2026-03-09 14:35:22") == "09/03/2026 14:35"
    assert formatar_data_hora(None) == ""

    assert formatar_pedido(1) == "PED-0001"
    assert formatar_pedido(910) == "PED-0910"
    assert formatar_pedido(12345) == "PED-12345"
    assert formatar_pedido(None) == ""
