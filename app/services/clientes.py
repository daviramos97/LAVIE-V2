"""Regras de negócio de Clientes (PROJETO §8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.enums import StatusPagamento, StatusVenda
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import Cliente, Venda, Vendedor, vw_situacao_venda
from app.services._validacao import (
    LIMITE_PADRAO,
    limpar_digitos_opcional,
    limpar_obrigatorio,
    limpar_texto,
    validar_cpf_opcional,
    validar_data_iso_opcional,
    validar_uf_opcional,
)
from app.util.datas import hoje
from app.util.texto import so_digitos


class ClienteEntrada(BaseModel):
    nome: str
    telefone: str | None = None
    cpf: str | None = None
    data_nascimento: str | None = None
    cep: str | None = None
    endereco: str | None = None
    bairro: str | None = None
    cidade: str | None = None
    estado: str | None = None
    observacoes: str | None = None

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome do cliente")

    @field_validator("telefone", "cep", mode="before")
    @classmethod
    def _val_digitos(cls, v: Any) -> str | None:
        return limpar_digitos_opcional(v)

    @field_validator("cpf", mode="before")
    @classmethod
    def _val_cpf(cls, v: Any) -> str | None:
        return validar_cpf_opcional(v)

    @field_validator("data_nascimento", mode="before")
    @classmethod
    def _val_nasc(cls, v: Any) -> str | None:
        return validar_data_iso_opcional(v)

    @field_validator("estado", mode="before")
    @classmethod
    def _val_uf(cls, v: Any) -> str | None:
        return validar_uf_opcional(v)

    @field_validator("endereco", "bairro", "cidade", "observacoes", mode="before")
    @classmethod
    def _val_opcionais(cls, v: Any) -> str | None:
        return limpar_texto(v)


@dataclass
class ClientesFiltro:
    q: str = ""


def _aplicar_filtros_cliente(stmt, filtros: ClientesFiltro):
    termo = (filtros.q or "").strip()
    if termo:
        conds = [func.norm(Cliente.nome).like("%" + func.norm(termo) + "%")]
        digitos = so_digitos(termo)
        if digitos:
            conds.append(func.coalesce(Cliente.telefone, "").like(f"%{digitos}%"))
            conds.append(func.coalesce(Cliente.cpf, "").like(f"%{digitos}%"))
        stmt = stmt.where(or_(*conds))
    return stmt


def listar(
    db: Session,
    filtros: ClientesFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[dict[str, Any]], int]:
    """Lista clientes com agregados SQL (nº pedidos, total gasto, última compra)."""
    f = filtros or ClientesFiltro()
    base_contagem = _aplicar_filtros_cliente(select(Cliente.id), f)
    total = int(db.execute(select(func.count()).select_from(base_contagem.subquery())).scalar_one())

    stmt = (
        select(
            Cliente,
            func.count(Venda.id).label("qtd_pedidos"),
            func.coalesce(func.sum(Venda.total_cent), 0).label("total_gasto_cent"),
            func.max(Venda.data_venda).label("ultima_compra"),
        )
        .outerjoin(
            Venda,
            and_(Venda.cliente_id == Cliente.id, Venda.status == StatusVenda.ATIVA.value),
        )
        .group_by(Cliente.id)
    )
    stmt = _aplicar_filtros_cliente(stmt, f)
    linhas = db.execute(
        stmt.order_by(func.norm(Cliente.nome), Cliente.id).offset(offset).limit(limite)
    ).all()

    itens = [
        {
            "cliente": row[0],
            "qtd_pedidos": int(row[1] or 0),
            "total_gasto_cent": int(row[2] or 0),
            "ultima_compra": row[3],
        }
        for row in linhas
    ]
    return itens, total


def obter(db: Session, cliente_id: int) -> Cliente:
    cliente = db.get(Cliente, cliente_id)
    if cliente is None:
        raise NaoEncontradoError("Cliente não encontrado.")
    return cliente


def buscar_possiveis_duplicados(
    db: Session,
    *,
    telefone: str | None = None,
    cpf: str | None = None,
    ignorar_id: int | None = None,
) -> list[Cliente]:
    """Retorna clientes já cadastrados com mesmo telefone ou CPF (apenas aviso)."""
    tel = so_digitos(telefone)
    doc = so_digitos(cpf)
    conds = []
    if tel:
        conds.append(Cliente.telefone == tel)
    if doc:
        conds.append(Cliente.cpf == doc)
    if not conds:
        return []
    stmt = select(Cliente).where(or_(*conds))
    if ignorar_id is not None:
        stmt = stmt.where(Cliente.id != ignorar_id)
    return list(db.execute(stmt.order_by(Cliente.nome).limit(5)).scalars())


def criar(db: Session, dados: ClienteEntrada) -> Cliente:
    with transacao(db):
        cliente = Cliente(
            nome=dados.nome,
            telefone=dados.telefone,
            cpf=dados.cpf,
            data_nascimento=dados.data_nascimento,
            cep=dados.cep,
            endereco=dados.endereco,
            bairro=dados.bairro,
            cidade=dados.cidade,
            estado=dados.estado,
            observacoes=dados.observacoes,
        )
        db.add(cliente)
        db.flush()
    db.refresh(cliente)
    return cliente


def atualizar(db: Session, cliente_id: int, dados: ClienteEntrada) -> Cliente:
    cliente = obter(db, cliente_id)
    with transacao(db):
        cliente.nome = dados.nome
        cliente.telefone = dados.telefone
        cliente.cpf = dados.cpf
        cliente.data_nascimento = dados.data_nascimento
        cliente.cep = dados.cep
        cliente.endereco = dados.endereco
        cliente.bairro = dados.bairro
        cliente.cidade = dados.cidade
        cliente.estado = dados.estado
        cliente.observacoes = dados.observacoes
    db.refresh(cliente)
    return cliente


def excluir(db: Session, cliente_id: int) -> None:
    cliente = obter(db, cliente_id)
    qtd_vendas = int(
        db.execute(select(func.count(Venda.id)).where(Venda.cliente_id == cliente_id)).scalar_one()
    )
    if qtd_vendas > 0:
        palavra = "venda" if qtd_vendas == 1 else "vendas"
        raise RegraNegocioError(f"Este cliente tem {qtd_vendas} {palavra}. Não é possível excluir.")
    with transacao(db):
        db.delete(cliente)


def _status_pagamento_exibicao(
    status_view: str | None, proximo_vencimento: str | None, hoje_iso: str
) -> str:
    st = status_view or StatusPagamento.PENDENTE.value
    if st in (StatusPagamento.PENDENTE.value, StatusPagamento.PARCIAL.value):
        if proximo_vencimento and proximo_vencimento < hoje_iso:
            return StatusPagamento.ATRASADO.value
    return st


def _calcular_frequencia(datas_iso: list[str]) -> str:
    if not datas_iso:
        return "Sem compras"
    if len(datas_iso) == 1:
        return "1 compra"
    datas_validas: list[date] = []
    for d in datas_iso:
        try:
            datas_validas.append(date.fromisoformat(str(d)[:10]))
        except (ValueError, TypeError):
            continue
    if len(datas_validas) < 2:
        return f"{len(datas_iso)} compras"
    datas_unicas = sorted(set(datas_validas))
    if len(datas_unicas) < 2:
        return f"{len(datas_validas)} compras (mesmo dia)"
    dias_total = (datas_unicas[-1] - datas_unicas[0]).days
    intervalo = round(dias_total / (len(datas_unicas) - 1))
    if intervalo == 1:
        return "A cada 1 dia"
    return f"A cada {intervalo} dias"


def obter_detalhe(db: Session, cliente_id: int) -> dict[str, Any]:
    """Retorna cliente, histórico de compras com itens/status e métricas (gasto, ticket, frequência)."""
    cliente = obter(db, cliente_id)
    hoje_iso = hoje().isoformat()

    rows = db.execute(
        select(
            Venda,
            Vendedor.nome.label("vendedor_nome"),
            vw_situacao_venda.c.status_pagamento,
            vw_situacao_venda.c.proximo_vencimento,
        )
        .options(selectinload(Venda.itens))
        .outerjoin(Vendedor, Vendedor.id == Venda.vendedor_id)
        .outerjoin(vw_situacao_venda, vw_situacao_venda.c.venda_id == Venda.id)
        .where(Venda.cliente_id == cliente_id)
        .order_by(Venda.data_venda.desc(), Venda.id.desc())
    ).all()

    pedidos: list[dict[str, Any]] = []
    total_gasto_cent = 0
    qtd_ativas = 0
    datas_ativas: list[str] = []

    for venda, vendedor_nome, status_pgto, prox_venc in rows:
        status_exib = _status_pagamento_exibicao(status_pgto, prox_venc, hoje_iso)
        if venda.status == StatusVenda.ATIVA.value:
            qtd_ativas += 1
            total_gasto_cent += venda.total_cent
            datas_ativas.append(venda.data_venda)
        pedidos.append(
            {
                "venda": venda,
                "vendedor_nome": vendedor_nome,
                "status_pagamento": status_exib,
                "itens": venda.itens,
            }
        )

    ticket_medio_cent = total_gasto_cent // qtd_ativas if qtd_ativas > 0 else 0
    return {
        "cliente": cliente,
        "pedidos": pedidos,
        "qtd_pedidos": qtd_ativas,
        "total_gasto_cent": total_gasto_cent,
        "ticket_medio_cent": ticket_medio_cent,
        "frequencia": _calcular_frequencia(datas_ativas),
    }
