"""Testes do serviço de Parcelas (app/services/parcelas.py)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusParcela
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import ContaBancaria, Parcela, Produto
from app.services.parcelas import (
    ParcelaItem,
    estornar_pagamento,
    gerar_parcelas,
    marcar_paga,
    montar_descricao_parcela,
    pagar_em_lote,
    status_pagamento_exibicao,
    validar_parcelas,
)
from app.services.vendas import ItemVendaEntrada, VendaEntrada, cancelar_venda, criar_venda


def test_gerar_parcelas_rateio_3x_100_reais() -> None:
    parcelas = gerar_parcelas(10000, 3, date(2026, 3, 10), FormaPagamento.CARTAO_CREDITO)
    assert [p.valor_cent for p in parcelas] == [3333, 3333, 3334]
    assert sum(p.valor_cent for p in parcelas) == 10000
    assert [(p.numero, p.total_parcelas) for p in parcelas] == [(1, 3), (2, 3), (3, 3)]
    assert [p.vencimento for p in parcelas] == ["2026-03-10", "2026-04-10", "2026-05-10"]
    assert all(p.forma_pagamento == FormaPagamento.CARTAO_CREDITO.value for p in parcelas)


def test_gerar_parcelas_vencimento_dia_31() -> None:
    parcelas = gerar_parcelas(9000, 3, "2025-01-31", FormaPagamento.BOLETO)
    assert [p.vencimento for p in parcelas] == ["2025-01-31", "2025-02-28", "2025-03-31"]

    bissexto = gerar_parcelas(9000, 3, date(2024, 1, 31), FormaPagamento.A_PRAZO)
    assert [p.vencimento for p in bissexto] == ["2024-01-31", "2024-02-29", "2024-03-31"]


def test_gerar_parcelas_total_zero_gera_minimo_uma() -> None:
    parcelas = gerar_parcelas(0, 1, "2026-05-01", FormaPagamento.PIX)
    assert len(parcelas) == 1
    assert parcelas[0].valor_cent == 0
    assert parcelas[0].numero == 1
    assert parcelas[0].total_parcelas == 1


def test_gerar_parcelas_validacoes_basicas() -> None:
    with pytest.raises(RegraNegocioError):
        gerar_parcelas(1000, 0, "2026-05-01", FormaPagamento.PIX)
    with pytest.raises(RegraNegocioError):
        gerar_parcelas(-100, 1, "2026-05-01", FormaPagamento.PIX)


def test_validar_parcelas_soma_divergente_informa_diferenca_exata() -> None:
    abaixo = [
        ParcelaItem(valor_cent=4000, vencimento="2026-05-01", forma_pagamento="PIX"),
        ParcelaItem(valor_cent=4500, vencimento="2026-06-01", forma_pagamento="CARTAO_CREDITO"),
    ]
    with pytest.raises(RegraNegocioError) as exc_abaixo:
        validar_parcelas(abaixo, 10000)
    assert "R$ 15,00" in exc_abaixo.value.mensagem

    acima = [
        ParcelaItem(valor_cent=6000, vencimento="2026-05-01", forma_pagamento="PIX"),
        ParcelaItem(valor_cent=4250, vencimento="2026-06-01", forma_pagamento="CARTAO_CREDITO"),
    ]
    with pytest.raises(RegraNegocioError) as exc_acima:
        validar_parcelas(acima, 10000)
    assert "R$ 2,50" in exc_acima.value.mensagem


def test_validar_parcelas_rejeita_vazia_negativa_data_e_forma_invalidas() -> None:
    with pytest.raises(RegraNegocioError):
        validar_parcelas([], 1000)

    with pytest.raises(RegraNegocioError):
        validar_parcelas(
            [ParcelaItem(valor_cent=-1, vencimento="2026-05-01", forma_pagamento="PIX")],
            0,
        )

    with pytest.raises(RegraNegocioError):
        validar_parcelas(
            [ParcelaItem(valor_cent=1000, vencimento="2026-02-30", forma_pagamento="PIX")],
            1000,
        )

    with pytest.raises(RegraNegocioError):
        validar_parcelas(
            [ParcelaItem(valor_cent=1000, vencimento="2026-05-01", forma_pagamento="CHEQUE")],
            1000,
        )


def test_marcar_paga_estornar_e_pagar_em_lote(db: Session) -> None:
    prod = Produto(codigo="P-01", nome="Perfume Teste", preco_cent=10000, custo_cent=4000)
    conta = ContaBancaria(nome="Nubank PJ", banco="Nubank")
    db.add_all([prod, conta])
    db.commit()

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-04-01",
            itens=[ItemVendaEntrada(produto_id=prod.id, quantidade=1)],
            forma_pagamento=FormaPagamento.A_PRAZO,
            qtd_parcelas=3,
            primeiro_vencimento="2026-04-01",
            recebido_agora=False,
        ),
    )
    parcelas = sorted(
        db.query(Parcela).filter(Parcela.venda_id == venda.id).all(),
        key=lambda p: p.numero,
    )
    assert all(p.status == StatusParcela.PENDENTE.value for p in parcelas)

    p1 = marcar_paga(db, parcelas[0].id, pago_em="2026-04-02", conta_id=conta.id)
    assert p1.status == StatusParcela.PAGO.value
    assert p1.pago_em == "2026-04-02"
    assert p1.conta_id == conta.id

    p1_est = estornar_pagamento(db, p1.id)
    assert p1_est.status == StatusParcela.PENDENTE.value
    assert p1_est.pago_em is None
    assert p1_est.conta_id is None

    with pytest.raises(RegraNegocioError):
        estornar_pagamento(db, p1.id)

    pagas = pagar_em_lote(db, [p.id for p in parcelas], pago_em="2026-04-05", conta_id=conta.id)
    assert len(pagas) == 3
    assert all(p.status == StatusParcela.PAGO.value and p.pago_em == "2026-04-05" for p in pagas)


def test_parcela_cancelada_bloqueia_pagamento_estorno_e_lote_faz_rollback(db: Session) -> None:
    prod = Produto(codigo="P-02", nome="Perfume B", preco_cent=5000, custo_cent=2000)
    db.add(prod)
    db.commit()

    v_ativa = criar_venda(
        db,
        VendaEntrada(
            itens=[ItemVendaEntrada(produto_id=prod.id, quantidade=1)],
            forma_pagamento=FormaPagamento.A_PRAZO,
            recebido_agora=False,
        ),
    )
    v_canc = criar_venda(
        db,
        VendaEntrada(
            itens=[ItemVendaEntrada(produto_id=prod.id, quantidade=1)],
            forma_pagamento=FormaPagamento.A_PRAZO,
            recebido_agora=False,
        ),
    )
    cancelar_venda(db, v_canc.id)

    p_ativa = db.query(Parcela).filter(Parcela.venda_id == v_ativa.id).one()
    p_canc = db.query(Parcela).filter(Parcela.venda_id == v_canc.id).one()
    assert p_canc.status == StatusParcela.CANCELADO.value

    with pytest.raises(RegraNegocioError):
        marcar_paga(db, p_canc.id)
    with pytest.raises(RegraNegocioError):
        estornar_pagamento(db, p_canc.id)
    with pytest.raises(NaoEncontradoError):
        marcar_paga(db, 999999)

    # Lote com uma válida e uma cancelada deve falhar e fazer rollback da válida
    with pytest.raises(RegraNegocioError):
        pagar_em_lote(db, [p_ativa.id, p_canc.id], pago_em="2026-04-10")

    db.expire_all()
    p_ativa_recarregada = db.get(Parcela, p_ativa.id)
    assert p_ativa_recarregada is not None
    assert p_ativa_recarregada.status == StatusParcela.PENDENTE.value


def test_montar_descricao_parcela_e_status_exibicao() -> None:
    assert (
        montar_descricao_parcela(
            numero_parcela=2, total_parcelas=3, numero_pedido=910, cliente_nome="Fulano"
        )
        == "PED-0910 · Fulano · 2/3"
    )
    assert (
        montar_descricao_parcela(numero_parcela=1, total_parcelas=1, numero_pedido=5)
        == "PED-0005 · Balcão / Avulso · 1/1"
    )
    assert (
        montar_descricao_parcela(
            numero_parcela=2,
            total_parcelas=6,
            fornecedor_nome="NY Perfumes",
            categoria_nome="Insumos",
        )
        == "NY Perfumes · Insumos · 2/6"
    )

    assert status_pagamento_exibicao("PENDENTE", "2026-01-01", date(2026, 1, 10)) == "ATRASADO"
    assert status_pagamento_exibicao("PARCIAL", "2026-01-01", date(2026, 1, 10)) == "ATRASADO"
    assert status_pagamento_exibicao("PENDENTE", "2026-01-15", date(2026, 1, 10)) == "PENDENTE"
    assert status_pagamento_exibicao("PAGO", "2026-01-01", date(2026, 1, 10)) == "PAGO"
