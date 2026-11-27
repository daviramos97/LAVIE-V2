"""Regras de negócio de Categorias de Despesa."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import CategoriaDespesa, CustoFixo, Despesa
from app.services._validacao import LIMITE_PADRAO, limpar_obrigatorio


class CategoriaDespesaEntrada(BaseModel):
    nome: str
    ativo: bool = True

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome da categoria")


@dataclass
class CategoriasFiltro:
    q: str = ""
    ativo: str = "ativos"  # ativos | inativos | todos


def listar(
    db: Session,
    filtros: CategoriasFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[dict[str, Any]], int]:
    f = filtros or CategoriasFiltro()
    base = select(CategoriaDespesa.id)
    termo = (f.q or "").strip()
    if termo:
        base = base.where(func.norm(CategoriaDespesa.nome).like("%" + func.norm(termo) + "%"))
    if f.ativo == "ativos":
        base = base.where(CategoriaDespesa.ativo == 1)
    elif f.ativo == "inativos":
        base = base.where(CategoriaDespesa.ativo == 0)

    total = int(db.execute(select(func.count()).select_from(base.subquery())).scalar_one())

    stmt = (
        select(
            CategoriaDespesa,
            func.count(Despesa.id).label("qtd_despesas"),
        )
        .outerjoin(Despesa, Despesa.categoria_id == CategoriaDespesa.id)
        .group_by(CategoriaDespesa.id)
    )
    if termo:
        stmt = stmt.where(func.norm(CategoriaDespesa.nome).like("%" + func.norm(termo) + "%"))
    if f.ativo == "ativos":
        stmt = stmt.where(CategoriaDespesa.ativo == 1)
    elif f.ativo == "inativos":
        stmt = stmt.where(CategoriaDespesa.ativo == 0)

    linhas = db.execute(
        stmt.order_by(CategoriaDespesa.ativo.desc(), func.norm(CategoriaDespesa.nome))
        .offset(offset)
        .limit(limite)
    ).all()
    itens = [{"categoria": row[0], "qtd_despesas": int(row[1] or 0)} for row in linhas]
    return itens, total


def obter(db: Session, categoria_id: int) -> CategoriaDespesa:
    cat = db.get(CategoriaDespesa, categoria_id)
    if cat is None:
        raise NaoEncontradoError("Categoria de despesa não encontrada.")
    return cat


def _garantir_nome_unico(db: Session, nome: str, ignorar_id: int | None = None) -> None:
    stmt = select(CategoriaDespesa.id).where(func.norm(CategoriaDespesa.nome) == func.norm(nome))
    if ignorar_id is not None:
        stmt = stmt.where(CategoriaDespesa.id != ignorar_id)
    if db.execute(stmt).scalar_one_or_none() is not None:
        raise RegraNegocioError(f"Já existe uma categoria chamada '{nome}'.", campo="nome")


def criar(db: Session, dados: CategoriaDespesaEntrada) -> CategoriaDespesa:
    _garantir_nome_unico(db, dados.nome)
    with transacao(db):
        cat = CategoriaDespesa(nome=dados.nome, ativo=1 if dados.ativo else 0)
        db.add(cat)
        db.flush()
    db.refresh(cat)
    return cat


def atualizar(db: Session, categoria_id: int, dados: CategoriaDespesaEntrada) -> CategoriaDespesa:
    cat = obter(db, categoria_id)
    _garantir_nome_unico(db, dados.nome, ignorar_id=categoria_id)
    with transacao(db):
        cat.nome = dados.nome
        cat.ativo = 1 if dados.ativo else 0
    db.refresh(cat)
    return cat


def alternar_ativo(db: Session, categoria_id: int) -> CategoriaDespesa:
    cat = obter(db, categoria_id)
    with transacao(db):
        cat.ativo = 0 if cat.ativo else 1
    db.refresh(cat)
    return cat


def excluir(db: Session, categoria_id: int) -> None:
    cat = obter(db, categoria_id)
    qtd_despesas = int(
        db.execute(
            select(func.count(Despesa.id)).where(Despesa.categoria_id == categoria_id)
        ).scalar_one()
    )
    qtd_fixos = int(
        db.execute(
            select(func.count(CustoFixo.id)).where(CustoFixo.categoria_id == categoria_id)
        ).scalar_one()
    )
    if qtd_despesas > 0 or qtd_fixos > 0:
        raise RegraNegocioError(
            f"Esta categoria está vinculada a {qtd_despesas + qtd_fixos} registro(s). "
            "Não é possível excluir — desative-a."
        )
    with transacao(db):
        db.delete(cat)
