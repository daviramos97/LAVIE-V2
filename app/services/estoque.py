"""Regras de negócio de Estoque (movimentos imutáveis via trigger — PROJETO §8.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import MotivoEstoque
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import MovimentoEstoque, Produto, Venda
from app.services._validacao import (
    LIMITE_PADRAO,
    converter_inteiro,
    limpar_obrigatorio,
    limpar_texto,
    validar_data_iso_opcional,
)

MOTIVOS_EXCLUIVEIS = frozenset({MotivoEstoque.ENTRADA.value, MotivoEstoque.AJUSTE.value})


class ItemEntradaEstoque(BaseModel):
    produto_id: int
    quantidade: int
    observacao: str | None = None

    @field_validator("produto_id", mode="before")
    @classmethod
    def _val_produto_id(cls, v: Any) -> int:
        res = converter_inteiro(v, minimo=1, nome_campo="Produto")
        if res is None:
            raise ValueError("Selecione um produto válido.")
        return res

    @field_validator("quantidade", mode="before")
    @classmethod
    def _val_quantidade(cls, v: Any) -> int:
        res = converter_inteiro(v, minimo=1, nome_campo="Quantidade")
        if res is None:
            raise ValueError("Informe uma quantidade maior que zero.")
        return res

    @field_validator("observacao", mode="before")
    @classmethod
    def _val_obs(cls, v: Any) -> str | None:
        return limpar_texto(v)


class AjusteEstoqueEntrada(BaseModel):
    produto_id: int
    quantidade: int
    observacao: str

    @field_validator("produto_id", mode="before")
    @classmethod
    def _val_produto_id(cls, v: Any) -> int:
        res = converter_inteiro(v, minimo=1, nome_campo="Produto")
        if res is None:
            raise ValueError("Selecione um produto válido.")
        return res

    @field_validator("quantidade", mode="before")
    @classmethod
    def _val_quantidade(cls, v: Any) -> int:
        res = converter_inteiro(v, nome_campo="Quantidade")
        if res is None or res == 0:
            raise ValueError("Informe uma quantidade diferente de zero (positiva ou negativa).")
        return res

    @field_validator("observacao", mode="before")
    @classmethod
    def _val_obs(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Observação")


@dataclass
class MovimentosFiltro:
    q: str = ""
    produto_id: int | None = None
    motivo: str = ""
    data_inicio: str = ""
    data_fim: str = ""


def resumo_estoque(db: Session) -> dict[str, int]:
    """Calcula KPIs de estoque dos produtos ativos."""
    row = db.execute(
        select(
            func.coalesce(func.sum(Produto.estoque), 0),
            func.coalesce(
                func.sum(case((Produto.estoque <= Produto.estoque_minimo, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (Produto.estoque > 0, Produto.estoque * Produto.custo_cent),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((Produto.estoque < 0, 1), else_=0)),
                0,
            ),
        ).where(Produto.ativo == 1)
    ).one()
    return {
        "total_itens": int(row[0] or 0),
        "produtos_estoque_baixo": int(row[1] or 0),
        "valor_custo_cent": int(row[2] or 0),
        "produtos_negativos": int(row[3] or 0),
    }


def _aplicar_filtros_mov(stmt, filtros: MovimentosFiltro):
    termo = (filtros.q or "").strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(Produto.codigo).like("%" + termo_like + "%"),
                func.norm(Produto.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(MovimentoEstoque.observacao, "")).like("%" + termo_like + "%"),
            )
        )
    if filtros.produto_id:
        stmt = stmt.where(MovimentoEstoque.produto_id == filtros.produto_id)
    if filtros.motivo:
        stmt = stmt.where(MovimentoEstoque.motivo == filtros.motivo)
    data_ini = validar_data_iso_opcional(filtros.data_inicio) if filtros.data_inicio else None
    data_fim = validar_data_iso_opcional(filtros.data_fim) if filtros.data_fim else None
    if data_ini:
        stmt = stmt.where(func.substr(MovimentoEstoque.criado_em, 1, 10) >= data_ini)
    if data_fim:
        stmt = stmt.where(func.substr(MovimentoEstoque.criado_em, 1, 10) <= data_fim)
    return stmt


def listar_movimentos(
    db: Session,
    filtros: MovimentosFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[dict[str, Any]], int]:
    """Lista movimentos de estoque mais recentes com produto e número do pedido."""
    f = filtros or MovimentosFiltro()
    base = (
        select(
            MovimentoEstoque,
            Produto.codigo.label("produto_codigo"),
            Produto.nome.label("produto_nome"),
            Venda.numero.label("venda_numero"),
        )
        .join(Produto, Produto.id == MovimentoEstoque.produto_id)
        .outerjoin(Venda, Venda.id == MovimentoEstoque.venda_id)
    )
    base = _aplicar_filtros_mov(base, f)
    total = int(db.execute(select(func.count()).select_from(base.subquery())).scalar_one())
    linhas = db.execute(
        base.order_by(MovimentoEstoque.criado_em.desc(), MovimentoEstoque.id.desc())
        .offset(offset)
        .limit(limite)
    ).all()
    itens = [
        {
            "mov": row[0],
            "produto_codigo": row[1],
            "produto_nome": row[2],
            "venda_numero": row[3],
            "pode_excluir": row[0].motivo in MOTIVOS_EXCLUIVEIS,
        }
        for row in linhas
    ]
    return itens, total


def registrar_entradas(db: Session, itens: list[ItemEntradaEstoque]) -> list[MovimentoEstoque]:
    """Lança um ou mais movimentos de ENTRADA em uma única transação."""
    if not itens:
        raise RegraNegocioError("Adicione pelo menos um produto para registrar a entrada.")

    ids_produtos = {item.produto_id for item in itens}
    existentes = set(
        db.execute(select(Produto.id).where(Produto.id.in_(ids_produtos))).scalars()
    )
    faltantes = ids_produtos - existentes
    if faltantes:
        raise RegraNegocioError("Um ou mais produtos selecionados não existem.")

    criados: list[MovimentoEstoque] = []
    with transacao(db):
        for item in itens:
            mov = MovimentoEstoque(
                produto_id=item.produto_id,
                quantidade=item.quantidade,
                motivo=MotivoEstoque.ENTRADA.value,
                observacao=item.observacao,
            )
            db.add(mov)
            criados.append(mov)
        db.flush()
    db.expire_all()
    return criados


def registrar_ajuste(db: Session, dados: AjusteEstoqueEntrada) -> MovimentoEstoque:
    """Registra um ajuste positivo ou negativo de estoque (observação obrigatória)."""
    produto = db.get(Produto, dados.produto_id)
    if produto is None:
        raise RegraNegocioError("Produto selecionado não encontrado.", campo="produto_id")

    with transacao(db):
        mov = MovimentoEstoque(
            produto_id=dados.produto_id,
            quantidade=dados.quantidade,
            motivo=MotivoEstoque.AJUSTE.value,
            observacao=dados.observacao,
        )
        db.add(mov)
        db.flush()
    db.expire_all()
    db.refresh(mov)
    return mov


def excluir_movimento(db: Session, movimento_id: int) -> None:
    """Exclui movimento de ENTRADA ou AJUSTE (trigger estorna o saldo automaticamente)."""
    mov = db.get(MovimentoEstoque, movimento_id)
    if mov is None:
        raise NaoEncontradoError("Movimento de estoque não encontrado.")
    if mov.motivo not in MOTIVOS_EXCLUIVEIS:
        raise RegraNegocioError(
            "Somente movimentos de Entrada ou Ajuste podem ser excluídos diretamente. "
            "Movimentos de venda ou estorno são controlados pelo pedido."
        )
    with transacao(db):
        db.delete(mov)
    db.expire_all()
