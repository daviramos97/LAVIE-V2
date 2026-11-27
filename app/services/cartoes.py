"""Regras de negócio de Cartões de Crédito (PROJETO §7 / §8.7)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import CartaoCredito, ContaBancaria, CustoFixo, Despesa
from app.services._validacao import (
    LIMITE_PADRAO,
    converter_inteiro,
    limpar_obrigatorio,
    limpar_texto,
)


class CartaoCreditoEntrada(BaseModel):
    nome: str
    banco: str | None = None
    titular: str | None = None
    dia_fechamento: int | None = None
    dia_vencimento: int | None = None
    conta_pagamento_id: int | None = None
    ativo: bool = True

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome do cartão")

    @field_validator("banco", "titular", mode="before")
    @classmethod
    def _val_opcionais(cls, v: Any) -> str | None:
        return limpar_texto(v)

    @field_validator("dia_fechamento", mode="before")
    @classmethod
    def _val_fech(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1, maximo=31, nome_campo="Dia de fechamento")

    @field_validator("dia_vencimento", mode="before")
    @classmethod
    def _val_venc(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1, maximo=31, nome_campo="Dia de vencimento")

    @field_validator("conta_pagamento_id", mode="before")
    @classmethod
    def _val_conta(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1, nome_campo="Conta de pagamento")


@dataclass
class CartoesFiltro:
    q: str = ""
    ativo: str = "ativos"  # ativos | inativos | todos


def listar(
    db: Session,
    filtros: CartoesFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[dict[str, Any]], int]:
    f = filtros or CartoesFiltro()
    stmt = select(
        CartaoCredito,
        ContaBancaria.nome.label("conta_nome"),
    ).outerjoin(ContaBancaria, ContaBancaria.id == CartaoCredito.conta_pagamento_id)

    termo = (f.q or "").strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(CartaoCredito.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(CartaoCredito.banco, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(CartaoCredito.titular, "")).like("%" + termo_like + "%"),
            )
        )
    if f.ativo == "ativos":
        stmt = stmt.where(CartaoCredito.ativo == 1)
    elif f.ativo == "inativos":
        stmt = stmt.where(CartaoCredito.ativo == 0)

    total = int(db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one())
    linhas = db.execute(
        stmt.order_by(CartaoCredito.ativo.desc(), func.norm(CartaoCredito.nome))
        .offset(offset)
        .limit(limite)
    ).all()
    itens = [{"cartao": row[0], "conta_nome": row[1]} for row in linhas]
    return itens, total


def obter(db: Session, cartao_id: int) -> CartaoCredito:
    cartao = db.get(CartaoCredito, cartao_id)
    if cartao is None:
        raise NaoEncontradoError("Cartão de crédito não encontrado.")
    return cartao


def _validar_conta_pagamento(db: Session, conta_id: int | None) -> None:
    if conta_id is not None and db.get(ContaBancaria, conta_id) is None:
        raise RegraNegocioError("Conta de pagamento selecionada não existe.", campo="conta_pagamento_id")


def criar(db: Session, dados: CartaoCreditoEntrada) -> CartaoCredito:
    _validar_conta_pagamento(db, dados.conta_pagamento_id)
    with transacao(db):
        cartao = CartaoCredito(
            nome=dados.nome,
            banco=dados.banco,
            titular=dados.titular,
            dia_fechamento=dados.dia_fechamento,
            dia_vencimento=dados.dia_vencimento,
            conta_pagamento_id=dados.conta_pagamento_id,
            ativo=1 if dados.ativo else 0,
        )
        db.add(cartao)
        db.flush()
    db.refresh(cartao)
    return cartao


def atualizar(db: Session, cartao_id: int, dados: CartaoCreditoEntrada) -> CartaoCredito:
    cartao = obter(db, cartao_id)
    _validar_conta_pagamento(db, dados.conta_pagamento_id)
    with transacao(db):
        cartao.nome = dados.nome
        cartao.banco = dados.banco
        cartao.titular = dados.titular
        cartao.dia_fechamento = dados.dia_fechamento
        cartao.dia_vencimento = dados.dia_vencimento
        cartao.conta_pagamento_id = dados.conta_pagamento_id
        cartao.ativo = 1 if dados.ativo else 0
    db.refresh(cartao)
    return cartao


def alternar_ativo(db: Session, cartao_id: int) -> CartaoCredito:
    cartao = obter(db, cartao_id)
    with transacao(db):
        cartao.ativo = 0 if cartao.ativo else 1
    db.refresh(cartao)
    return cartao


def excluir(db: Session, cartao_id: int) -> None:
    cartao = obter(db, cartao_id)
    qtd_despesas = int(
        db.execute(select(func.count(Despesa.id)).where(Despesa.cartao_id == cartao_id)).scalar_one()
    )
    qtd_fixos = int(
        db.execute(select(func.count(CustoFixo.id)).where(CustoFixo.cartao_id == cartao_id)).scalar_one()
    )
    if qtd_despesas > 0 or qtd_fixos > 0:
        raise RegraNegocioError(
            f"Este cartão possui {qtd_despesas + qtd_fixos} despesa(s)/custo(s) vinculado(s). "
            "Não é possível excluir — desative-o."
        )
    with transacao(db):
        db.delete(cartao)


def obter_detalhe(db: Session, cartao_id: int) -> dict[str, Any]:
    cartao = obter(db, cartao_id)
    conta = db.get(ContaBancaria, cartao.conta_pagamento_id) if cartao.conta_pagamento_id else None
    qtd_despesas = int(
        db.execute(select(func.count(Despesa.id)).where(Despesa.cartao_id == cartao_id)).scalar_one()
    )
    return {
        "cartao": cartao,
        "conta_nome": conta.nome if conta else None,
        "qtd_despesas": qtd_despesas,
    }
