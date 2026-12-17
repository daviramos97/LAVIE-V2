"""Regras de negócio de Fornecedores."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import StatusDespesa, StatusPagamento
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import CategoriaDespesa, CustoFixo, Despesa, Fornecedor, vw_situacao_despesa
from app.services._validacao import (
    LIMITE_PADRAO,
    limpar_digitos_opcional,
    limpar_obrigatorio,
    limpar_texto,
)
from app.util.datas import hoje
from app.util.texto import so_digitos

TIPOS_CONTATO_OPCOES = [
    ("Fábrica / Indústria", "Fábrica / Indústria"),
    ("Distribuidor", "Distribuidor"),
    ("Serviços (Embalagens/Frete)", "Serviços (Embalagens/Frete)"),
    ("Internet", "Internet"),
    ("Pessoal", "Pessoal / Representante"),
    ("Outro", "Outro"),
]

LIMITE_DESPESAS_DETALHE = 25


class FornecedorEntrada(BaseModel):
    nome: str
    telefone: str | None = None
    tipo_contato: str | None = None
    endereco: str | None = None
    observacoes: str | None = None
    ativo: bool = True

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome do fornecedor")

    @field_validator("telefone", mode="before")
    @classmethod
    def _val_tel(cls, v: Any) -> str | None:
        return limpar_digitos_opcional(v)

    @field_validator("tipo_contato", "endereco", "observacoes", mode="before")
    @classmethod
    def _val_opcionais(cls, v: Any) -> str | None:
        return limpar_texto(v)


@dataclass
class FornecedoresFiltro:
    q: str = ""
    ativo: str = "ativos"  # ativos | inativos | todos


def _aplicar_filtros_fornecedor(stmt, filtros: FornecedoresFiltro):
    termo = (filtros.q or "").strip()
    if termo:
        termo_like = func.norm(termo)
        conds = [
            func.norm(Fornecedor.nome).like("%" + termo_like + "%"),
            func.norm(func.coalesce(Fornecedor.tipo_contato, "")).like("%" + termo_like + "%"),
        ]
        digitos = so_digitos(termo)
        if digitos:
            conds.append(func.coalesce(Fornecedor.telefone, "").like(f"%{digitos}%"))
        stmt = stmt.where(or_(*conds))
    if filtros.ativo == "ativos":
        stmt = stmt.where(Fornecedor.ativo == 1)
    elif filtros.ativo == "inativos":
        stmt = stmt.where(Fornecedor.ativo == 0)
    return stmt


def listar(
    db: Session,
    filtros: FornecedoresFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[dict[str, Any]], int]:
    """Lista fornecedores com total comprado e nº de despesas via SQL."""
    f = filtros or FornecedoresFiltro()
    base_contagem = _aplicar_filtros_fornecedor(select(Fornecedor.id), f)
    total = int(db.execute(select(func.count()).select_from(base_contagem.subquery())).scalar_one())

    stmt = (
        select(
            Fornecedor,
            func.count(Despesa.id).label("qtd_despesas"),
            func.coalesce(func.sum(Despesa.valor_cent), 0).label("total_comprado_cent"),
        )
        .outerjoin(
            Despesa,
            and_(Despesa.fornecedor_id == Fornecedor.id, Despesa.status == StatusDespesa.ATIVA.value),
        )
        .group_by(Fornecedor.id)
    )
    stmt = _aplicar_filtros_fornecedor(stmt, f)
    linhas = db.execute(
        stmt.order_by(Fornecedor.ativo.desc(), func.norm(Fornecedor.nome)).offset(offset).limit(limite)
    ).all()

    itens = [
        {
            "fornecedor": row[0],
            "qtd_despesas": int(row[1] or 0),
            "total_comprado_cent": int(row[2] or 0),
        }
        for row in linhas
    ]
    return itens, total


def obter(db: Session, fornecedor_id: int) -> Fornecedor:
    fornecedor = db.get(Fornecedor, fornecedor_id)
    if fornecedor is None:
        raise NaoEncontradoError("Fornecedor não encontrado.")
    return fornecedor


def _garantir_nome_unico(db: Session, nome: str, ignorar_id: int | None = None) -> None:
    stmt = select(Fornecedor.id).where(func.norm(Fornecedor.nome) == func.norm(nome))
    if ignorar_id is not None:
        stmt = stmt.where(Fornecedor.id != ignorar_id)
    if db.execute(stmt).scalar_one_or_none() is not None:
        raise RegraNegocioError(f"Já existe um fornecedor chamado '{nome}'.", campo="nome")


def criar(db: Session, dados: FornecedorEntrada) -> Fornecedor:
    _garantir_nome_unico(db, dados.nome)
    with transacao(db):
        fornecedor = Fornecedor(
            nome=dados.nome,
            telefone=dados.telefone,
            tipo_contato=dados.tipo_contato,
            endereco=dados.endereco,
            observacoes=dados.observacoes,
            ativo=1 if dados.ativo else 0,
        )
        db.add(fornecedor)
        db.flush()
    db.refresh(fornecedor)
    return fornecedor


def atualizar(db: Session, fornecedor_id: int, dados: FornecedorEntrada) -> Fornecedor:
    fornecedor = obter(db, fornecedor_id)
    _garantir_nome_unico(db, dados.nome, ignorar_id=fornecedor_id)
    with transacao(db):
        fornecedor.nome = dados.nome
        fornecedor.telefone = dados.telefone
        fornecedor.tipo_contato = dados.tipo_contato
        fornecedor.endereco = dados.endereco
        fornecedor.observacoes = dados.observacoes
        fornecedor.ativo = 1 if dados.ativo else 0
    db.refresh(fornecedor)
    return fornecedor


def alternar_ativo(db: Session, fornecedor_id: int) -> Fornecedor:
    fornecedor = obter(db, fornecedor_id)
    with transacao(db):
        fornecedor.ativo = 0 if fornecedor.ativo else 1
    db.refresh(fornecedor)
    return fornecedor


def excluir(db: Session, fornecedor_id: int) -> None:
    fornecedor = obter(db, fornecedor_id)
    qtd_despesas = int(
        db.execute(
            select(func.count(Despesa.id)).where(Despesa.fornecedor_id == fornecedor_id)
        ).scalar_one()
    )
    if qtd_despesas > 0:
        palavra = "despesa" if qtd_despesas == 1 else "despesas"
        raise RegraNegocioError(
            f"Este fornecedor tem {qtd_despesas} {palavra}. Não é possível excluir — desative-o."
        )
    qtd_fixos = int(
        db.execute(
            select(func.count(CustoFixo.id)).where(CustoFixo.fornecedor_id == fornecedor_id)
        ).scalar_one()
    )
    if qtd_fixos > 0:
        palavra = "custo fixo" if qtd_fixos == 1 else "custos fixos"
        raise RegraNegocioError(
            f"Este fornecedor tem {qtd_fixos} {palavra} vinculado(s). Não é possível excluir — desative-o."
        )
    with transacao(db):
        db.delete(fornecedor)


def listar_despesas_fornecedor(
    db: Session,
    fornecedor_id: int,
    offset: int = 0,
    limite: int = LIMITE_DESPESAS_DETALHE,
) -> tuple[list[dict[str, Any]], int]:
    """Lista despesas de um fornecedor com status derivado (somente leitura, paginado)."""
    obter(db, fornecedor_id)
    hoje_iso = hoje().isoformat()

    total = int(
        db.execute(
            select(func.count(Despesa.id)).where(Despesa.fornecedor_id == fornecedor_id)
        ).scalar_one()
    )
    rows = db.execute(
        select(
            Despesa,
            CategoriaDespesa.nome.label("categoria_nome"),
            vw_situacao_despesa.c.status_pagamento,
            vw_situacao_despesa.c.proximo_vencimento,
        )
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(vw_situacao_despesa, vw_situacao_despesa.c.despesa_id == Despesa.id)
        .where(Despesa.fornecedor_id == fornecedor_id)
        .order_by(Despesa.data_compra.desc(), Despesa.id.desc())
        .offset(offset)
        .limit(limite)
    ).all()

    itens: list[dict[str, Any]] = []
    for desp, cat_nome, status_pgto, prox_venc in rows:
        st = status_pgto or StatusPagamento.PENDENTE.value
        if st in (StatusPagamento.PENDENTE.value, StatusPagamento.PARCIAL.value):
            if prox_venc and prox_venc < hoje_iso:
                st = StatusPagamento.ATRASADO.value
        itens.append(
            {
                "despesa": desp,
                "categoria_nome": cat_nome,
                "status_pagamento": st,
            }
        )
    return itens, total


def obter_detalhe(db: Session, fornecedor_id: int) -> dict[str, Any]:
    fornecedor = obter(db, fornecedor_id)
    totais = db.execute(
        select(func.count(Despesa.id), func.coalesce(func.sum(Despesa.valor_cent), 0)).where(
            Despesa.fornecedor_id == fornecedor_id,
            Despesa.status == StatusDespesa.ATIVA.value,
        )
    ).one()
    despesas, total_despesas = listar_despesas_fornecedor(
        db, fornecedor_id, offset=0, limite=LIMITE_DESPESAS_DETALHE
    )
    url_proxima = (
        f"/fornecedores/{fornecedor_id}/despesas?offset={LIMITE_DESPESAS_DETALHE}"
        if LIMITE_DESPESAS_DETALHE < total_despesas
        else None
    )
    return {
        "fornecedor": fornecedor,
        "qtd_despesas": int(totais[0] or 0),
        "total_comprado_cent": int(totais[1] or 0),
        "despesas": despesas,
        "url_proxima": url_proxima,
    }


def resolver_fornecedor(
    db: Session,
    fornecedor_id: int | None,
    fornecedor_nome: str | None,
) -> Fornecedor:
    """Resolve um fornecedor existente por ID ou nome normalizado; cria na hora se não existir.

    Deve ser chamada dentro de uma transação (ou faz flush na sessão atual).
    """
    if fornecedor_id is not None:
        fornecedor = db.get(Fornecedor, fornecedor_id)
        if fornecedor is None:
            raise RegraNegocioError("Fornecedor selecionado não existe.", campo="fornecedor_id")
        return fornecedor

    nome = limpar_texto(fornecedor_nome)
    if not nome:
        raise RegraNegocioError("Informe o fornecedor.", campo="fornecedor_id")

    existente = db.execute(
        select(Fornecedor).where(func.norm(Fornecedor.nome) == func.norm(nome))
    ).scalar_one_or_none()
    if existente is not None:
        return existente

    novo = Fornecedor(nome=nome, ativo=1)
    db.add(novo)
    db.flush()
    return novo
