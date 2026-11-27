"""Regras de negócio de Vendedores (PROJETO §7 / §8.8)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import StatusVenda
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import Config, Despesa, FechamentoComissao, Venda, Vendedor
from app.services._validacao import (
    LIMITE_PADRAO,
    converter_percentual,
    limpar_digitos_opcional,
    limpar_obrigatorio,
    limpar_texto,
    validar_cpf_opcional,
    validar_data_iso_opcional,
    validar_uf_opcional,
)
from app.util.datas import competencia, hoje
from app.util.texto import so_digitos


class VendedorEntrada(BaseModel):
    nome: str
    percentual_comissao: float = 31.25
    telefone: str | None = None
    cpf: str | None = None
    data_nascimento: str | None = None
    cep: str | None = None
    endereco: str | None = None
    bairro: str | None = None
    cidade: str | None = None
    estado: str | None = None
    ativo: bool = True

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome do vendedor")

    @field_validator("percentual_comissao", mode="before")
    @classmethod
    def _val_comissao(cls, v: Any) -> float:
        return converter_percentual(v, minimo=0.0, maximo=100.0)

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

    @field_validator("endereco", "bairro", "cidade", mode="before")
    @classmethod
    def _val_opcionais(cls, v: Any) -> str | None:
        return limpar_texto(v)


@dataclass
class VendedoresFiltro:
    q: str = ""
    ativo: str = "ativos"  # ativos | inativos | todos


def comissao_padrao_config(db: Session) -> str:
    cfg = db.get(Config, "comissao_padrao")
    if cfg and cfg.valor:
        return cfg.valor.replace(".", ",")
    return "31,25"


def _aplicar_filtros_vendedor(stmt, filtros: VendedoresFiltro):
    termo = (filtros.q or "").strip()
    if termo:
        conds = [
            func.norm(Vendedor.nome).like("%" + func.norm(termo) + "%"),
            func.norm(func.coalesce(Vendedor.cidade, "")).like("%" + func.norm(termo) + "%"),
        ]
        digitos = so_digitos(termo)
        if digitos:
            conds.append(func.coalesce(Vendedor.telefone, "").like(f"%{digitos}%"))
        stmt = stmt.where(or_(*conds))
    if filtros.ativo == "ativos":
        stmt = stmt.where(Vendedor.ativo == 1)
    elif filtros.ativo == "inativos":
        stmt = stmt.where(Vendedor.ativo == 0)
    return stmt


def listar(
    db: Session,
    filtros: VendedoresFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
    competencia_ref: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Lista vendedores com nº de vendas e total vendido no mês atual."""
    f = filtros or VendedoresFiltro()
    comp = competencia_ref or competencia(hoje())

    base_contagem = _aplicar_filtros_vendedor(select(Vendedor.id), f)
    total = int(db.execute(select(func.count()).select_from(base_contagem.subquery())).scalar_one())

    stmt = (
        select(
            Vendedor,
            func.count(Venda.id).label("vendas_mes_qtd"),
            func.coalesce(func.sum(Venda.total_cent), 0).label("vendas_mes_cent"),
        )
        .outerjoin(
            Venda,
            and_(
                Venda.vendedor_id == Vendedor.id,
                Venda.status == StatusVenda.ATIVA.value,
                func.substr(Venda.data_venda, 1, 7) == comp,
            ),
        )
        .group_by(Vendedor.id)
    )
    stmt = _aplicar_filtros_vendedor(stmt, f)
    linhas = db.execute(
        stmt.order_by(Vendedor.ativo.desc(), func.norm(Vendedor.nome)).offset(offset).limit(limite)
    ).all()

    itens = [
        {
            "vendedor": row[0],
            "vendas_mes_qtd": int(row[1] or 0),
            "vendas_mes_cent": int(row[2] or 0),
        }
        for row in linhas
    ]
    return itens, total


def obter(db: Session, vendedor_id: int) -> Vendedor:
    vendedor = db.get(Vendedor, vendedor_id)
    if vendedor is None:
        raise NaoEncontradoError("Vendedor não encontrado.")
    return vendedor


def _garantir_nome_unico(db: Session, nome: str, ignorar_id: int | None = None) -> None:
    stmt = select(Vendedor.id).where(func.norm(Vendedor.nome) == func.norm(nome))
    if ignorar_id is not None:
        stmt = stmt.where(Vendedor.id != ignorar_id)
    if db.execute(stmt).scalar_one_or_none() is not None:
        raise RegraNegocioError(f"Já existe um vendedor chamado '{nome}'.", campo="nome")


def criar(db: Session, dados: VendedorEntrada) -> Vendedor:
    _garantir_nome_unico(db, dados.nome)
    with transacao(db):
        vendedor = Vendedor(
            nome=dados.nome,
            percentual_comissao=dados.percentual_comissao,
            telefone=dados.telefone,
            cpf=dados.cpf,
            data_nascimento=dados.data_nascimento,
            cep=dados.cep,
            endereco=dados.endereco,
            bairro=dados.bairro,
            cidade=dados.cidade,
            estado=dados.estado,
            ativo=1 if dados.ativo else 0,
        )
        db.add(vendedor)
        db.flush()
    db.refresh(vendedor)
    return vendedor


def atualizar(db: Session, vendedor_id: int, dados: VendedorEntrada) -> Vendedor:
    vendedor = obter(db, vendedor_id)
    _garantir_nome_unico(db, dados.nome, ignorar_id=vendedor_id)
    with transacao(db):
        vendedor.nome = dados.nome
        vendedor.percentual_comissao = dados.percentual_comissao
        vendedor.telefone = dados.telefone
        vendedor.cpf = dados.cpf
        vendedor.data_nascimento = dados.data_nascimento
        vendedor.cep = dados.cep
        vendedor.endereco = dados.endereco
        vendedor.bairro = dados.bairro
        vendedor.cidade = dados.cidade
        vendedor.estado = dados.estado
        vendedor.ativo = 1 if dados.ativo else 0
    db.refresh(vendedor)
    return vendedor


def alternar_ativo(db: Session, vendedor_id: int) -> Vendedor:
    vendedor = obter(db, vendedor_id)
    with transacao(db):
        vendedor.ativo = 0 if vendedor.ativo else 1
    db.refresh(vendedor)
    return vendedor


def excluir(db: Session, vendedor_id: int) -> None:
    vendedor = obter(db, vendedor_id)
    qtd_vendas = int(
        db.execute(select(func.count(Venda.id)).where(Venda.vendedor_id == vendedor_id)).scalar_one()
    )
    if qtd_vendas > 0:
        palavra = "venda" if qtd_vendas == 1 else "vendas"
        raise RegraNegocioError(
            f"Este vendedor tem {qtd_vendas} {palavra}. Não é possível excluir — desative-o."
        )
    qtd_fech = int(
        db.execute(
            select(func.count(FechamentoComissao.id)).where(
                FechamentoComissao.vendedor_id == vendedor_id
            )
        ).scalar_one()
    )
    qtd_desp = int(
        db.execute(select(func.count(Despesa.id)).where(Despesa.vendedor_id == vendedor_id)).scalar_one()
    )
    if qtd_fech > 0 or qtd_desp > 0:
        raise RegraNegocioError(
            "Este vendedor possui fechamentos ou despesas de comissão vinculadas. Desative-o em vez de excluir."
        )
    with transacao(db):
        db.delete(vendedor)


def obter_detalhe(db: Session, vendedor_id: int) -> dict[str, Any]:
    vendedor = obter(db, vendedor_id)
    comp_atual = competencia(hoje())
    resumo_mes = db.execute(
        select(func.count(Venda.id), func.coalesce(func.sum(Venda.total_cent), 0)).where(
            Venda.vendedor_id == vendedor_id,
            Venda.status == StatusVenda.ATIVA.value,
            func.substr(Venda.data_venda, 1, 7) == comp_atual,
        )
    ).one()
    resumo_total = db.execute(
        select(func.count(Venda.id), func.coalesce(func.sum(Venda.total_cent), 0)).where(
            Venda.vendedor_id == vendedor_id,
            Venda.status == StatusVenda.ATIVA.value,
        )
    ).one()
    ultimas_vendas = list(
        db.execute(
            select(Venda)
            .where(Venda.vendedor_id == vendedor_id)
            .order_by(Venda.data_venda.desc(), Venda.id.desc())
            .limit(10)
        ).scalars()
    )
    return {
        "vendedor": vendedor,
        "competencia_atual": comp_atual,
        "vendas_mes_qtd": int(resumo_mes[0] or 0),
        "vendas_mes_cent": int(resumo_mes[1] or 0),
        "vendas_total_qtd": int(resumo_total[0] or 0),
        "vendas_total_cent": int(resumo_total[1] or 0),
        "ultimas_vendas": ultimas_vendas,
    }
