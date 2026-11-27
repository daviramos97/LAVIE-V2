"""Regras de negócio de Cartões de Crédito (PROJETO §7 / §8.7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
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
from app.util.datas import ultimo_dia_do_mes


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


def _avancar_um_mes(ano: int, mes: int) -> tuple[int, int]:
    if mes == 12:
        return ano + 1, 1
    return ano, mes + 1


def _data_com_dia_ajustado(ano: int, mes: int, dia: int) -> date:
    return date(ano, mes, min(dia, ultimo_dia_do_mes(ano, mes)))


def primeiro_vencimento_cartao(
    data_compra: date,
    dia_fechamento: int,
    dia_vencimento: int,
) -> date:
    """Calcula a data do 1º vencimento de compra no cartão de crédito (PROJETO §8.7).

    Regras:
    - Compra antes do fechamento do mês -> fatura que fecha neste mês.
    - Compra no dia do fechamento ou depois -> fatura do mês seguinte.
    - Vencimento = primeira data com `dia_vencimento` estritamente posterior à data
      de fechamento daquela fatura (cobre "fecha dia 28, vence dia 5" e "fecha 10, vence 20").
    - Dias 29/30/31 inexistentes no mês são ajustados ao último dia do mês.
    """
    if isinstance(data_compra, str):
        try:
            data_compra = date.fromisoformat(data_compra.strip()[:10])
        except ValueError as exc:
            raise RegraNegocioError("Data de compra inválida para cálculo do cartão.", campo="data_compra") from exc
    if not isinstance(dia_fechamento, int) or not (1 <= dia_fechamento <= 31):
        raise RegraNegocioError("Dia de fechamento deve estar entre 1 e 31.", campo="dia_fechamento")
    if not isinstance(dia_vencimento, int) or not (1 <= dia_vencimento <= 31):
        raise RegraNegocioError("Dia de vencimento deve estar entre 1 e 31.", campo="dia_vencimento")

    fechamento_mes_atual = _data_com_dia_ajustado(data_compra.year, data_compra.month, dia_fechamento)
    if data_compra < fechamento_mes_atual:
        ano_f, mes_f = data_compra.year, data_compra.month
        data_fechamento = fechamento_mes_atual
    else:
        ano_f, mes_f = _avancar_um_mes(data_compra.year, data_compra.month)
        data_fechamento = _data_com_dia_ajustado(ano_f, mes_f, dia_fechamento)

    venc_mesmo_mes = _data_com_dia_ajustado(ano_f, mes_f, dia_vencimento)
    if venc_mesmo_mes > data_fechamento:
        return venc_mesmo_mes

    ano_v, mes_v = _avancar_um_mes(ano_f, mes_f)
    return _data_com_dia_ajustado(ano_v, mes_v, dia_vencimento)


def sugerir_primeiro_vencimento(
    db: Session,
    data_compra: date | str,
    cartao_id: int | None,
) -> tuple[date, str | None]:
    """Sugere o 1º vencimento considerando fechamento/vencimento do cartão, se configurados."""
    compra = (
        data_compra
        if isinstance(data_compra, date)
        else date.fromisoformat(str(data_compra).strip()[:10])
    )
    if not cartao_id:
        return compra, None

    cartao = db.get(CartaoCredito, cartao_id)
    if cartao is None:
        return compra, None

    if cartao.dia_fechamento and cartao.dia_vencimento:
        venc = primeiro_vencimento_cartao(compra, cartao.dia_fechamento, cartao.dia_vencimento)
        info = (
            f"Calculado pelo cartão {cartao.nome} "
            f"(fecha dia {cartao.dia_fechamento}, vence dia {cartao.dia_vencimento})."
        )
        return venc, info

    return compra, f"Cartão {cartao.nome} sem dias de fechamento/vencimento configurados."
