"""Testes das restrições de integridade impostas diretamente pelo SQLite."""

from __future__ import annotations

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Cliente,
    CustoFixo,
    Despesa,
    Fornecedor,
    MovimentoEstoque,
    Parcela,
    Produto,
    Venda,
    vw_situacao_despesa,
    vw_situacao_venda,
)


def _criar_produto(db: Session, codigo: str = "P001") -> Produto:
    produto = Produto(codigo=codigo, nome="Perfume Teste", preco_cent=10000)
    db.add(produto)
    db.commit()
    return produto


def _criar_venda(db: Session, numero: int = 1, cliente_id: int | None = None) -> Venda:
    venda = Venda(
        numero=numero,
        data_venda="2026-05-10 10:00:00",
        cliente_id=cliente_id,
        subtotal_cent=10000,
        desconto_cent=1000,
        frete_cent=500,
        total_cent=9500,
        forma_pagamento="PIX",
    )
    db.add(venda)
    db.commit()
    return venda


def _criar_despesa(db: Session, fornecedor_id: int, **extras) -> Despesa:
    despesa = Despesa(
        tipo=extras.pop("tipo", "UNICA"),
        data_compra=extras.pop("data_compra", "2026-05-10"),
        fornecedor_id=fornecedor_id,
        valor_cent=extras.pop("valor_cent", 5000),
        forma_pagamento=extras.pop("forma_pagamento", "PIX"),
        **extras,
    )
    db.add(despesa)
    db.commit()
    return despesa


def test_triggers_movimentos_estoque(db: Session) -> None:
    produto = _criar_produto(db)
    assert produto.estoque == 0

    mov1 = MovimentoEstoque(produto_id=produto.id, quantidade=10, motivo="SALDO_INICIAL")
    mov2 = MovimentoEstoque(produto_id=produto.id, quantidade=-3, motivo="VENDA")
    db.add_all([mov1, mov2])
    db.commit()

    db.refresh(produto)
    assert produto.estoque == 7

    # UPDATE em movimentos_estoque deve ser bloqueado pelo trigger
    with pytest.raises((IntegrityError, DatabaseError)):
        db.execute(
            text("UPDATE movimentos_estoque SET quantidade = 99 WHERE id = :id"),
            {"id": mov1.id},
        )
        db.commit()
    db.rollback()

    # DELETE em movimentos_estoque deve desfazer o efeito no estoque
    db.delete(mov2)
    db.commit()
    db.refresh(produto)
    assert produto.estoque == 10


def test_check_total_da_venda(db: Session) -> None:
    venda_invalida = Venda(
        numero=99,
        data_venda="2026-05-10 10:00:00",
        subtotal_cent=10000,
        desconto_cent=1000,
        frete_cent=500,
        total_cent=9999,  # deveria ser 9500
        forma_pagamento="PIX",
    )
    db.add(venda_invalida)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_check_parcela_dono_unico(db: Session) -> None:
    venda = _criar_venda(db, numero=10)
    fornecedor = Fornecedor(nome="Fornecedor A")
    db.add(fornecedor)
    db.commit()
    despesa = _criar_despesa(db, fornecedor.id)

    # Sem nenhum dono -> falha
    p_sem_dono = Parcela(
        numero=1,
        total_parcelas=1,
        valor_cent=1000,
        vencimento="2026-05-10",
        forma_pagamento="PIX",
    )
    db.add(p_sem_dono)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Com dois donos -> falha
    p_dupla = Parcela(
        venda_id=venda.id,
        despesa_id=despesa.id,
        numero=1,
        total_parcelas=1,
        valor_cent=1000,
        vencimento="2026-05-10",
        forma_pagamento="PIX",
    )
    db.add(p_dupla)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_check_parcela_pago_consistente_com_pago_em(db: Session) -> None:
    venda = _criar_venda(db, numero=20)

    # PAGO sem pago_em -> falha
    db.add(
        Parcela(
            venda_id=venda.id,
            numero=1,
            total_parcelas=1,
            valor_cent=9500,
            vencimento="2026-05-10",
            forma_pagamento="PIX",
            status="PAGO",
            pago_em=None,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # PENDENTE com pago_em -> falha
    db.add(
        Parcela(
            venda_id=venda.id,
            numero=1,
            total_parcelas=1,
            valor_cent=9500,
            vencimento="2026-05-10",
            forma_pagamento="PIX",
            status="PENDENTE",
            pago_em="2026-05-10",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # PAGO com pago_em -> sucesso
    db.add(
        Parcela(
            venda_id=venda.id,
            numero=1,
            total_parcelas=1,
            valor_cent=9500,
            vencimento="2026-05-10",
            forma_pagamento="PIX",
            status="PAGO",
            pago_em="2026-05-10",
        )
    )
    db.commit()

    situacao = db.execute(
        select(vw_situacao_venda).where(vw_situacao_venda.c.venda_id == venda.id)
    ).mappings().one()
    assert situacao["status_pagamento"] == "PAGO"
    assert situacao["pago_cent"] == 9500
    assert situacao["aberto_cent"] == 0


def test_unique_custo_fixo_competencia(db: Session) -> None:
    fornecedor = Fornecedor(nome="Aluguel Imobiliária")
    db.add(fornecedor)
    db.commit()

    cf = CustoFixo(
        fornecedor_id=fornecedor.id,
        descricao="Aluguel",
        valor_cent=150000,
        dia_vencimento=5,
        inicio="2026-01",
    )
    db.add(cf)
    db.commit()

    _criar_despesa(
        db,
        fornecedor.id,
        tipo="FIXA",
        valor_cent=150000,
        custo_fixo_id=cf.id,
        competencia="2026-05",
    )

    duplicada = Despesa(
        tipo="FIXA",
        data_compra="2026-05-05",
        fornecedor_id=fornecedor.id,
        valor_cent=150000,
        forma_pagamento="PIX",
        custo_fixo_id=cf.id,
        competencia="2026-05",
    )
    db.add(duplicada)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_fk_restrict_excluir_cliente_com_venda_falha(db: Session) -> None:
    cliente = Cliente(nome="Ana Paula")
    db.add(cliente)
    db.commit()

    _criar_venda(db, numero=30, cliente_id=cliente.id)

    db.delete(cliente)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_view_situacao_despesa_parcial(db: Session) -> None:
    fornecedor = Fornecedor(nome="Essências Ltda")
    db.add(fornecedor)
    db.commit()
    despesa = _criar_despesa(db, fornecedor.id, tipo="PARCELADA", valor_cent=10000)

    db.add_all(
        [
            Parcela(
                despesa_id=despesa.id,
                numero=1,
                total_parcelas=2,
                valor_cent=5000,
                vencimento="2026-05-10",
                forma_pagamento="PIX",
                status="PAGO",
                pago_em="2026-05-10",
            ),
            Parcela(
                despesa_id=despesa.id,
                numero=2,
                total_parcelas=2,
                valor_cent=5000,
                vencimento="2026-06-10",
                forma_pagamento="PIX",
                status="PENDENTE",
            ),
        ]
    )
    db.commit()

    situacao = db.execute(
        select(vw_situacao_despesa).where(vw_situacao_despesa.c.despesa_id == despesa.id)
    ).mappings().one()
    assert situacao["status_pagamento"] == "PARCIAL"
    assert situacao["pago_cent"] == 5000
    assert situacao["aberto_cent"] == 5000
    assert situacao["proximo_vencimento"] == "2026-06-10"
