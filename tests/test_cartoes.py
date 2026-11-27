"""Testes da regra de vencimento de Cartões de Crédito (PROJETO §8.7)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

from app.erros import RegraNegocioError
from app.services.cartoes import (
    CartaoCreditoEntrada,
    criar,
    primeiro_vencimento_cartao,
    sugerir_primeiro_vencimento,
)


class TestPrimeiroVencimentoCartao:
    def test_mesmo_mes_antes_no_dia_e_depois_do_fechamento(self) -> None:
        # Fecha dia 5, vence dia 15
        assert primeiro_vencimento_cartao(date(2026, 3, 1), 5, 15) == date(2026, 3, 15)
        assert primeiro_vencimento_cartao(date(2026, 3, 4), 5, 15) == date(2026, 3, 15)
        assert primeiro_vencimento_cartao(date(2026, 3, 5), 5, 15) == date(2026, 4, 15)
        assert primeiro_vencimento_cartao(date(2026, 3, 20), 5, 15) == date(2026, 4, 15)

        # Fecha dia 10, vence dia 20
        assert primeiro_vencimento_cartao(date(2026, 6, 9), 10, 20) == date(2026, 6, 20)
        assert primeiro_vencimento_cartao(date(2026, 6, 10), 10, 20) == date(2026, 7, 20)
        assert primeiro_vencimento_cartao(date(2026, 6, 11), 10, 20) == date(2026, 7, 20)

    def test_virada_de_mes_e_virada_de_ano(self) -> None:
        # Fecha dia 28, vence dia 5
        assert primeiro_vencimento_cartao(date(2026, 3, 20), 28, 5) == date(2026, 4, 5)
        assert primeiro_vencimento_cartao(date(2026, 3, 27), 28, 5) == date(2026, 4, 5)
        assert primeiro_vencimento_cartao(date(2026, 3, 28), 28, 5) == date(2026, 5, 5)
        assert primeiro_vencimento_cartao(date(2026, 3, 30), 28, 5) == date(2026, 5, 5)

        # Virada de ano: dezembro -> janeiro / fevereiro
        assert primeiro_vencimento_cartao(date(2026, 12, 15), 28, 5) == date(2027, 1, 5)
        assert primeiro_vencimento_cartao(date(2026, 12, 28), 28, 5) == date(2027, 2, 5)
        assert primeiro_vencimento_cartao(date(2026, 12, 31), 28, 5) == date(2027, 2, 5)

    def test_fevereiro_dia_31_comum_e_bissexto(self) -> None:
        # Vencimento dia 31 em fevereiro: 28 (ano comum) e 29 (bissexto)
        assert primeiro_vencimento_cartao(date(2025, 2, 10), 15, 31) == date(2025, 2, 28)
        assert primeiro_vencimento_cartao(date(2024, 2, 10), 15, 31) == date(2024, 2, 29)

        # Fechamento dia 31 em fevereiro (ajusta para 28/29)
        assert primeiro_vencimento_cartao(date(2025, 2, 27), 31, 10) == date(2025, 3, 10)
        assert primeiro_vencimento_cartao(date(2025, 2, 28), 31, 10) == date(2025, 4, 10)
        assert primeiro_vencimento_cartao(date(2024, 2, 28), 31, 10) == date(2024, 3, 10)
        assert primeiro_vencimento_cartao(date(2024, 2, 29), 31, 10) == date(2024, 4, 10)

        # Fechamento 31 e vencimento 31 -> vencimento precisa ser posterior ao fechamento
        assert primeiro_vencimento_cartao(date(2025, 2, 10), 31, 31) == date(2025, 3, 31)
        # Fechamento 28 e vencimento 31 em fev/2025 (ambos caem 28/02 -> vencimento vai para 31/03)
        assert primeiro_vencimento_cartao(date(2025, 2, 10), 28, 31) == date(2025, 3, 31)

    def test_dias_invalidos_levantam_erro(self) -> None:
        with pytest.raises(RegraNegocioError):
            primeiro_vencimento_cartao(date(2026, 3, 10), 0, 15)
        with pytest.raises(RegraNegocioError):
            primeiro_vencimento_cartao(date(2026, 3, 10), 10, 32)


def test_sugerir_primeiro_vencimento(db: Session) -> None:
    cartao_ok = criar(
        db,
        CartaoCreditoEntrada(nome="Itaú Black", dia_fechamento=28, dia_vencimento=5),
    )
    cartao_sem_dias = criar(db, CartaoCreditoEntrada(nome="Cartão Novo"))

    venc, info = sugerir_primeiro_vencimento(db, date(2026, 12, 20), cartao_ok.id)
    assert venc == date(2027, 1, 5)
    assert info is not None and "Itaú Black" in info

    venc2, info2 = sugerir_primeiro_vencimento(db, date(2026, 12, 20), cartao_sem_dias.id)
    assert venc2 == date(2026, 12, 20)
    assert info2 is not None and "sem dias" in info2

    venc3, info3 = sugerir_primeiro_vencimento(db, date(2026, 12, 20), None)
    assert venc3 == date(2026, 12, 20)
    assert info3 is None
