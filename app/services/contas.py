"""Regras de negócio de Contas Bancárias (PROJETO §7 / §8.9)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import CartaoCredito, ContaBancaria, CustoFixo, Despesa, Parcela
from app.services._validacao import (
    LIMITE_PADRAO,
    converter_centavos,
    limpar_obrigatorio,
    limpar_texto,
    validar_data_iso_opcional,
)


class ContaBancariaEntrada(BaseModel):
    nome: str
    banco: str | None = None
    titular: str | None = None
    chave_pix: str | None = None
    saldo_inicial_cent: int = 0
    saldo_inicial_em: str | None = None
    ativo: bool = True

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome / apelido da conta")

    @field_validator("banco", "titular", "chave_pix", mode="before")
    @classmethod
    def _val_opcionais(cls, v: Any) -> str | None:
        return limpar_texto(v)

    @field_validator("saldo_inicial_cent", mode="before")
    @classmethod
    def _val_saldo(cls, v: Any) -> int:
        return converter_centavos(v, padrao_zero=True, permitir_negativo=True)

    @field_validator("saldo_inicial_em", mode="before")
    @classmethod
    def _val_data(cls, v: Any) -> str | None:
        return validar_data_iso_opcional(v)


@dataclass
class ContasFiltro:
    q: str = ""
    ativo: str = "ativos"  # ativos | inativos | todos


def listar(
    db: Session,
    filtros: ContasFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[ContaBancaria], int]:
    f = filtros or ContasFiltro()
    stmt = select(ContaBancaria)
    termo = (f.q or "").strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(ContaBancaria.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(ContaBancaria.banco, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(ContaBancaria.titular, "")).like("%" + termo_like + "%"),
            )
        )
    if f.ativo == "ativos":
        stmt = stmt.where(ContaBancaria.ativo == 1)
    elif f.ativo == "inativos":
        stmt = stmt.where(ContaBancaria.ativo == 0)

    total = int(db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one())
    itens = list(
        db.execute(
            stmt.order_by(ContaBancaria.ativo.desc(), func.norm(ContaBancaria.nome))
            .offset(offset)
            .limit(limite)
        ).scalars()
    )
    return itens, total


def listar_ativas_opcoes(db: Session) -> list[tuple[str, str]]:
    contas = db.execute(
        select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))
    ).scalars()
    return [(str(c.id), c.nome) for c in contas]


def obter(db: Session, conta_id: int) -> ContaBancaria:
    conta = db.get(ContaBancaria, conta_id)
    if conta is None:
        raise NaoEncontradoError("Conta bancária não encontrada.")
    return conta


def criar(db: Session, dados: ContaBancariaEntrada) -> ContaBancaria:
    with transacao(db):
        conta = ContaBancaria(
            nome=dados.nome,
            banco=dados.banco,
            titular=dados.titular,
            chave_pix=dados.chave_pix,
            saldo_inicial_cent=dados.saldo_inicial_cent,
            saldo_inicial_em=dados.saldo_inicial_em,
            ativo=1 if dados.ativo else 0,
        )
        db.add(conta)
        db.flush()
    db.refresh(conta)
    return conta


def atualizar(db: Session, conta_id: int, dados: ContaBancariaEntrada) -> ContaBancaria:
    conta = obter(db, conta_id)
    with transacao(db):
        conta.nome = dados.nome
        conta.banco = dados.banco
        conta.titular = dados.titular
        conta.chave_pix = dados.chave_pix
        conta.saldo_inicial_cent = dados.saldo_inicial_cent
        conta.saldo_inicial_em = dados.saldo_inicial_em
        conta.ativo = 1 if dados.ativo else 0
    db.refresh(conta)
    return conta


def alternar_ativo(db: Session, conta_id: int) -> ContaBancaria:
    conta = obter(db, conta_id)
    with transacao(db):
        conta.ativo = 0 if conta.ativo else 1
    db.refresh(conta)
    return conta


def _contar_vinculos(db: Session, conta_id: int) -> int:
    qtd_parcelas = int(
        db.execute(select(func.count(Parcela.id)).where(Parcela.conta_id == conta_id)).scalar_one()
    )
    qtd_despesas = int(
        db.execute(select(func.count(Despesa.id)).where(Despesa.conta_id == conta_id)).scalar_one()
    )
    qtd_fixos = int(
        db.execute(select(func.count(CustoFixo.id)).where(CustoFixo.conta_id == conta_id)).scalar_one()
    )
    qtd_cartoes = int(
        db.execute(
            select(func.count(CartaoCredito.id)).where(CartaoCredito.conta_pagamento_id == conta_id)
        ).scalar_one()
    )
    return qtd_parcelas + qtd_despesas + qtd_fixos + qtd_cartoes


def excluir(db: Session, conta_id: int) -> None:
    conta = obter(db, conta_id)
    vinculos = _contar_vinculos(db, conta_id)
    if vinculos > 0:
        raise RegraNegocioError(
            f"Esta conta possui {vinculos} vínculo(s) financeiro(s). Não é possível excluir — desative-a."
        )
    with transacao(db):
        db.delete(conta)


def obter_detalhe(db: Session, conta_id: int) -> dict[str, Any]:
    conta = obter(db, conta_id)
    qtd_parcelas = int(
        db.execute(select(func.count(Parcela.id)).where(Parcela.conta_id == conta_id)).scalar_one()
    )
    qtd_despesas = int(
        db.execute(select(func.count(Despesa.id)).where(Despesa.conta_id == conta_id)).scalar_one()
    )
    return {
        "conta": conta,
        "qtd_parcelas": qtd_parcelas,
        "qtd_despesas": qtd_despesas,
    }
