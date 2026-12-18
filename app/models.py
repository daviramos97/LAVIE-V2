"""Models ORM SQLAlchemy 2.0 espelhando fielmente migrations/0001_schema_inicial.sql.

Regras:
- Nunca chamar `Base.metadata.create_all()` — quem cria/atualiza o banco é `app/migrar.py`.
- As views `vw_situacao_venda` e `vw_situacao_despesa` são expostas como objetos `Table`
  somente leitura em `views_metadata`, para uso com `select(vw_situacao_venda)` sem
  poluir `Base.metadata.tables`.
"""

from __future__ import annotations

from sqlalchemy import Column, Float, ForeignKey, Integer, MetaData, Table, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.util.datas import agora

_DEFAULT_CRIADO_EM = text("(datetime('now','localtime'))")


class Base(DeclarativeBase):
    """Classe base dos models ORM das tabelas físicas."""


class Config(Base):
    __tablename__ = "config"

    chave: Mapped[str] = mapped_column(Text, primary_key=True)
    valor: Mapped[str] = mapped_column(Text, nullable=False)


class CategoriaDespesa(Base):
    __tablename__ = "categorias_despesa"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


class Produto(Base):
    __tablename__ = "produtos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    genero: Mapped[str] = mapped_column(Text, nullable=False, default="NAO_INFORMADO")
    inspiracao: Mapped[str | None] = mapped_column(Text, nullable=True)
    custo_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    preco_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estoque: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estoque_minimo: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    ncm: Mapped[str | None] = mapped_column(Text, nullable=True)
    cest: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem: Mapped[str | None] = mapped_column(Text, nullable=True)
    csosn: Mapped[str | None] = mapped_column(Text, nullable=True)
    pis_cofins_cst: Mapped[str | None] = mapped_column(Text, nullable=True)
    cfop_interno: Mapped[str | None] = mapped_column(Text, nullable=True)
    cfop_externo: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )
    atualizado_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    colecao: Mapped[str | None] = mapped_column(Text, nullable=True)
    familia_olfativa: Mapped[str | None] = mapped_column(Text, nullable=True)

    movimentos: Mapped[list[MovimentoEstoque]] = relationship(
        back_populates="produto", passive_deletes=True
    )


class Cliente(Base):
    __tablename__ = "clientes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    telefone: Mapped[str | None] = mapped_column(Text, nullable=True)
    cpf: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_nascimento: Mapped[str | None] = mapped_column(Text, nullable=True)
    cep: Mapped[str | None] = mapped_column(Text, nullable=True)
    endereco: Mapped[str | None] = mapped_column(Text, nullable=True)
    bairro: Mapped[str | None] = mapped_column(Text, nullable=True)
    cidade: Mapped[str | None] = mapped_column(Text, nullable=True)
    estado: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )


class Vendedor(Base):
    __tablename__ = "vendedores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    percentual_comissao: Mapped[float] = mapped_column(Float, nullable=False, default=31.25)
    telefone: Mapped[str | None] = mapped_column(Text, nullable=True)
    cpf: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_nascimento: Mapped[str | None] = mapped_column(Text, nullable=True)
    cep: Mapped[str | None] = mapped_column(Text, nullable=True)
    endereco: Mapped[str | None] = mapped_column(Text, nullable=True)
    bairro: Mapped[str | None] = mapped_column(Text, nullable=True)
    cidade: Mapped[str | None] = mapped_column(Text, nullable=True)
    estado: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )


class Fornecedor(Base):
    __tablename__ = "fornecedores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    telefone: Mapped[str | None] = mapped_column(Text, nullable=True)
    endereco: Mapped[str | None] = mapped_column(Text, nullable=True)
    tipo_contato: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )


class ContaBancaria(Base):
    __tablename__ = "contas_bancarias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    banco: Mapped[str | None] = mapped_column(Text, nullable=True)
    titular: Mapped[str | None] = mapped_column(Text, nullable=True)
    chave_pix: Mapped[str | None] = mapped_column(Text, nullable=True)
    saldo_inicial_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    saldo_inicial_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class CartaoCredito(Base):
    __tablename__ = "cartoes_credito"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    banco: Mapped[str | None] = mapped_column(Text, nullable=True)
    titular: Mapped[str | None] = mapped_column(Text, nullable=True)
    dia_fechamento: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dia_vencimento: Mapped[int | None] = mapped_column(Integer, nullable=True)
    conta_pagamento_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contas_bancarias.id", ondelete="SET NULL"), nullable=True
    )
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class MovimentoEstoque(Base):
    __tablename__ = "movimentos_estoque"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    produto_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("produtos.id", ondelete="CASCADE"), nullable=False
    )
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    venda_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vendas.id", ondelete="SET NULL"), nullable=True
    )
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )

    produto: Mapped[Produto] = relationship(back_populates="movimentos")


class CustoFixo(Base):
    __tablename__ = "custos_fixos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fornecedor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fornecedores.id", ondelete="RESTRICT"), nullable=False
    )
    categoria_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categorias_despesa.id", ondelete="SET NULL"), nullable=True
    )
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    dia_vencimento: Mapped[int] = mapped_column(Integer, nullable=False)
    forma_pagamento: Mapped[str] = mapped_column(Text, nullable=False, default="PIX")
    conta_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contas_bancarias.id", ondelete="SET NULL"), nullable=True
    )
    cartao_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("cartoes_credito.id", ondelete="SET NULL"), nullable=True
    )
    inicio: Mapped[str] = mapped_column(Text, nullable=False)
    fim: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Despesa(Base):
    __tablename__ = "despesas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    data_compra: Mapped[str] = mapped_column(Text, nullable=False)
    fornecedor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fornecedores.id", ondelete="RESTRICT"), nullable=True
    )
    vendedor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vendedores.id", ondelete="RESTRICT"), nullable=True
    )
    categoria_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categorias_despesa.id", ondelete="SET NULL"), nullable=True
    )
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    forma_pagamento: Mapped[str] = mapped_column(Text, nullable=False)
    conta_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contas_bancarias.id", ondelete="SET NULL"), nullable=True
    )
    cartao_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("cartoes_credito.id", ondelete="SET NULL"), nullable=True
    )
    custo_fixo_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("custos_fixos.id", ondelete="SET NULL"), nullable=True
    )
    competencia: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )
    atualizado_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="ATIVA")
    cancelada_em: Mapped[str | None] = mapped_column(Text, nullable=True)

    parcelas: Mapped[list[Parcela]] = relationship(
        back_populates="despesa", passive_deletes=True
    )


class FechamentoComissao(Base):
    __tablename__ = "fechamentos_comissao"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendedor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("vendedores.id", ondelete="RESTRICT"), nullable=False
    )
    competencia: Mapped[str] = mapped_column(Text, nullable=False)
    valor_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    despesa_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("despesas.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )


class Venda(Base):
    __tablename__ = "vendas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    numero: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    data_venda: Mapped[str] = mapped_column(Text, nullable=False)
    cliente_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("clientes.id", ondelete="RESTRICT"), nullable=True
    )
    cliente_nome_avulso: Mapped[str | None] = mapped_column(Text, nullable=True)
    vendedor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vendedores.id", ondelete="RESTRICT"), nullable=True
    )
    percentual_comissao: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    subtotal_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    desconto_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    frete_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    forma_pagamento: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="ATIVA")
    cancelada_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_entrega: Mapped[str] = mapped_column(Text, nullable=False, default="A_ENTREGAR")
    entregue_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    fechamento_comissao_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fechamentos_comissao.id", ondelete="SET NULL"), nullable=True
    )
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )
    atualizado_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    canal: Mapped[str] = mapped_column(Text, nullable=False, default="PRESENCIAL")
    pedido_externo: Mapped[str | None] = mapped_column(Text, nullable=True)
    taxa_despesa_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("despesas.id", ondelete="SET NULL"), nullable=True
    )
    status_producao: Mapped[str] = mapped_column(
        Text, nullable=False, default="PRONTO", server_default=text("'PRONTO'")
    )

    itens: Mapped[list[VendaItem]] = relationship(
        back_populates="venda", passive_deletes=True
    )
    parcelas: Mapped[list[Parcela]] = relationship(
        back_populates="venda", passive_deletes=True
    )


class VendaItem(Base):
    __tablename__ = "venda_itens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    venda_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("vendas.id", ondelete="CASCADE"), nullable=False
    )
    produto_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("produtos.id", ondelete="RESTRICT"), nullable=False
    )
    produto_nome: Mapped[str] = mapped_column(Text, nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    preco_unit_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    custo_unit_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    desconto_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    subtotal_cent: Mapped[int] = mapped_column(Integer, nullable=False)

    venda: Mapped[Venda] = relationship(back_populates="itens")


class Parcela(Base):
    __tablename__ = "parcelas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    venda_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vendas.id", ondelete="CASCADE"), nullable=True
    )
    despesa_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("despesas.id", ondelete="CASCADE"), nullable=True
    )
    numero: Mapped[int] = mapped_column(Integer, nullable=False)
    total_parcelas: Mapped[int] = mapped_column(Integer, nullable=False)
    valor_cent: Mapped[int] = mapped_column(Integer, nullable=False)
    vencimento: Mapped[str] = mapped_column(Text, nullable=False)
    forma_pagamento: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDENTE")
    pago_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    conta_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contas_bancarias.id", ondelete="SET NULL"), nullable=True
    )

    venda: Mapped[Venda | None] = relationship(back_populates="parcelas")
    despesa: Mapped[Despesa | None] = relationship(back_populates="parcelas")


# ============================================================
# VIEWS SOMENTE LEITURA
# ============================================================
views_metadata = MetaData()

vw_situacao_venda = Table(
    "vw_situacao_venda",
    views_metadata,
    Column("venda_id", Integer, primary_key=True),
    Column("qtd_parcelas", Integer),
    Column("qtd_pagas", Integer),
    Column("pago_cent", Integer),
    Column("aberto_cent", Integer),
    Column("proximo_vencimento", Text),
    Column("status_pagamento", Text),
)

vw_situacao_despesa = Table(
    "vw_situacao_despesa",
    views_metadata,
    Column("despesa_id", Integer, primary_key=True),
    Column("qtd_parcelas", Integer),
    Column("qtd_pagas", Integer),
    Column("pago_cent", Integer),
    Column("aberto_cent", Integer),
    Column("proximo_vencimento", Text),
    Column("status_pagamento", Text),
)

import app.models_producao as _models_producao  # noqa: E402, F401
