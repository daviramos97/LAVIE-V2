"""Models ORM SQLAlchemy 2.0 da Engenharia de Custos."""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models import Base
from app.util.datas import agora

_DEFAULT_CRIADO_EM = text("(datetime('now','localtime'))")


class Insumo(Base):
    __tablename__ = "insumos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    subgrupo: Mapped[str] = mapped_column(Text, nullable=False, default="LIQUIDO")
    unidade_estoque: Mapped[str] = mapped_column(Text, nullable=False, default="ML")
    densidade_g_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    diluicao_pct: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    gotas_por_ml: Mapped[float] = mapped_column(Float, nullable=False, default=25.0)
    limite_seguro_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    custo_por_mil_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estoque_atual: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    estoque_minimo: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    fornecedor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fornecedores.id", ondelete="SET NULL"), nullable=True
    )
    disponivel: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )
    atualizado_em: Mapped[str | None] = mapped_column(Text, nullable=True)


class KitEmbalagem(Base):
    __tablename__ = "kits_embalagem"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    volume_ml: Mapped[float] = mapped_column(Float, nullable=False)
    genero: Mapped[str] = mapped_column(Text, nullable=False, default="TODOS")
    preco_venda_ref_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    itens: Mapped[list[KitEmbalagemItem]] = relationship(
        back_populates="kit", passive_deletes=True, order_by="KitEmbalagemItem.ordem"
    )


class KitEmbalagemItem(Base):
    __tablename__ = "kit_embalagem_itens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("kits_embalagem.id", ondelete="CASCADE"), nullable=False
    )
    insumo_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("insumos.id", ondelete="RESTRICT"), nullable=False
    )
    quantidade: Mapped[float] = mapped_column(Float, nullable=False)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=10)

    kit: Mapped[KitEmbalagem] = relationship(back_populates="itens")


class FormatoFrasco(Base):
    __tablename__ = "formatos_frasco"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    volume_ml: Mapped[float] = mapped_column(Float, nullable=False)
    essencia_ml: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    propileno_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    agua_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    enhancers_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    preco_venda_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kit_masculino_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("kits_embalagem.id", ondelete="SET NULL"), nullable=True
    )
    kit_feminino_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("kits_embalagem.id", ondelete="SET NULL"), nullable=True
    )
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )


class CanalVendaCusto(Base):
    __tablename__ = "canais_venda_custo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    taxa_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    comissao_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    taxa_fixa_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cor: Mapped[str] = mapped_column(Text, nullable=False, default="#647781")
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )


class FragranciaCustoEssencia(Base):
    __tablename__ = "fragrancias_custo_essencia"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fragrancia_nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    custo_por_mil_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    modo_entrada: Mapped[str] = mapped_column(Text, nullable=False, default="10ML")
    valor_ref_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    volume_ref_ml: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    atualizado_em: Mapped[str] = mapped_column(
        Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM
    )
