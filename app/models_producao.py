"""Models ORM SQLAlchemy 2.0 do módulo de Produção e Engenharia de Custos."""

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
    fornecedor_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("fornecedores.id", ondelete="SET NULL"), nullable=True)
    disponivel: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)
    atualizado_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    escopo_genero: Mapped[str] = mapped_column(Text, nullable=False, default="TODOS")


class KitEmbalagem(Base):
    __tablename__ = "kits_embalagem"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    volume_ml: Mapped[float] = mapped_column(Float, nullable=False)
    genero: Mapped[str] = mapped_column(Text, nullable=False, default="TODOS")
    preco_venda_ref_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    itens: Mapped[list[KitEmbalagemItem]] = relationship(back_populates="kit", passive_deletes=True, order_by="KitEmbalagemItem.ordem")


class KitEmbalagemItem(Base):
    __tablename__ = "kit_embalagem_itens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kit_id: Mapped[int] = mapped_column(Integer, ForeignKey("kits_embalagem.id", ondelete="CASCADE"), nullable=False)
    insumo_id: Mapped[int] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="RESTRICT"), nullable=False)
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
    kit_masculino_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("kits_embalagem.id", ondelete="SET NULL"), nullable=True)
    kit_feminino_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("kits_embalagem.id", ondelete="SET NULL"), nullable=True)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)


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
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)


class FragranciaCustoEssencia(Base):
    __tablename__ = "fragrancias_custo_essencia"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fragrancia_nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    custo_por_mil_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    modo_entrada: Mapped[str] = mapped_column(Text, nullable=False, default="10ML")
    valor_ref_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    volume_ref_ml: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    atualizado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)


class HistoricoPrecoCusto(Base):
    __tablename__ = "historico_precos_custo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entidade_tipo: Mapped[str] = mapped_column(Text, nullable=False)
    insumo_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="SET NULL"), nullable=True)
    referencia_nome: Mapped[str] = mapped_column(Text, nullable=False)
    unidade: Mapped[str] = mapped_column(Text, nullable=False, default="UN")
    custo_anterior_mil_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    custo_novo_mil_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    variacao_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)


class SnapshotCusto(Base):
    __tablename__ = "snapshots_custo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    titulo: Mapped[str] = mapped_column(Text, nullable=False)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)


class TemplateFormula(Base):
    __tablename__ = "templates_formula"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    colecoes_alvo: Mapped[str | None] = mapped_column(Text, nullable=True)
    genero_alvo: Mapped[str] = mapped_column(Text, nullable=False, default="TODOS")
    volume_base_ml: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    essencia_ml: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    propileno_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    agua_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    dias_maceracao: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    ativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    itens: Mapped[list[TemplateFormulaItem]] = relationship(back_populates="template", passive_deletes=True, order_by="TemplateFormulaItem.ordem")


class TemplateFormulaItem(Base):
    __tablename__ = "templates_formula_itens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    template_id: Mapped[int] = mapped_column(Integer, ForeignKey("templates_formula.id", ondelete="CASCADE"), nullable=False)
    insumo_id: Mapped[int] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="RESTRICT"), nullable=False)
    unidade_entrada: Mapped[str] = mapped_column(Text, nullable=False, default="ML")
    quantidade_entrada: Mapped[float] = mapped_column(Float, nullable=False)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    template: Mapped[TemplateFormula] = relationship(back_populates="itens")


class Formula(Base):
    __tablename__ = "formulas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fragrancia_nome: Mapped[str] = mapped_column(Text, nullable=False)
    colecao: Mapped[str | None] = mapped_column(Text, nullable=True)
    genero: Mapped[str | None] = mapped_column(Text, nullable=True)
    versao: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    ativa: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    volume_base_ml: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    essencia_insumo_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="SET NULL"), nullable=True)
    essencia_ml: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    solvente_insumo_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="SET NULL"), nullable=True)
    propileno_insumo_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="SET NULL"), nullable=True)
    propileno_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    agua_insumo_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="SET NULL"), nullable=True)
    agua_ml: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    dias_maceracao: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    notas_perfumista: Mapped[str | None] = mapped_column(Text, nullable=True)
    avaliacao: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)
    itens: Mapped[list[FormulaItem]] = relationship(back_populates="formula", passive_deletes=True, order_by="FormulaItem.ordem")


class FormulaItem(Base):
    __tablename__ = "formula_itens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    formula_id: Mapped[int] = mapped_column(Integer, ForeignKey("formulas.id", ondelete="CASCADE"), nullable=False)
    insumo_id: Mapped[int] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="RESTRICT"), nullable=False)
    unidade_entrada: Mapped[str] = mapped_column(Text, nullable=False, default="ML")
    quantidade_entrada: Mapped[float] = mapped_column(Float, nullable=False)
    quantidade_ml: Mapped[float] = mapped_column(Float, nullable=False)
    quantidade_g: Mapped[float] = mapped_column(Float, nullable=False)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    formula: Mapped[Formula] = relationship(back_populates="itens")


class LoteProducao(Base):
    __tablename__ = "lotes_producao"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    data_producao: Mapped[str] = mapped_column(Text, nullable=False)
    data_fim_maceracao: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="RASCUNHO")
    margem_perda_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    baixou_insumos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    creditou_produtos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    custo_total_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)
    concluido_em: Mapped[str | None] = mapped_column(Text, nullable=True)
    itens: Mapped[list[LoteItem]] = relationship(back_populates="lote", passive_deletes=True, order_by="LoteItem.id")


class LoteItem(Base):
    __tablename__ = "lote_itens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lote_id: Mapped[int] = mapped_column(Integer, ForeignKey("lotes_producao.id", ondelete="CASCADE"), nullable=False)
    produto_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("produtos.id", ondelete="SET NULL"), nullable=True)
    fragrancia_nome: Mapped[str] = mapped_column(Text, nullable=False)
    produto_codigo: Mapped[str | None] = mapped_column(Text, nullable=True)
    colecao: Mapped[str | None] = mapped_column(Text, nullable=True)
    inspiracao: Mapped[str | None] = mapped_column(Text, nullable=True)
    genero: Mapped[str | None] = mapped_column(Text, nullable=True)
    formula_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("formulas.id", ondelete="SET NULL"), nullable=True)
    formula_versao: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    kit_embalagem_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("kits_embalagem.id", ondelete="SET NULL"), nullable=True)
    volume_unidade_ml: Mapped[float] = mapped_column(Float, nullable=False)
    quantidade_unidades: Mapped[int] = mapped_column(Integer, nullable=False)
    volume_total_ml: Mapped[float] = mapped_column(Float, nullable=False)
    custo_unit_estimado_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lote: Mapped[LoteProducao] = relationship(back_populates="itens")
    snapshots: Mapped[list[LoteItemInsumoSnapshot]] = relationship(
        back_populates="lote_item", passive_deletes=True, order_by="LoteItemInsumoSnapshot.ordem_mistura"
    )


class LoteItemInsumoSnapshot(Base):
    __tablename__ = "lote_item_insumos_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lote_item_id: Mapped[int] = mapped_column(Integer, ForeignKey("lote_itens.id", ondelete="CASCADE"), nullable=False)
    insumo_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="SET NULL"), nullable=True)
    insumo_nome: Mapped[str] = mapped_column(Text, nullable=False)
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    unidade_estoque: Mapped[str] = mapped_column(Text, nullable=False)
    diluicao_pct: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    ordem_mistura: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    quantidade_ml: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    quantidade_g: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    quantidade_gotas: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    quantidade_un: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    custo_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lote_item: Mapped[LoteItem] = relationship(back_populates="snapshots")


class MovimentoInsumo(Base):
    __tablename__ = "movimentos_insumos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    insumo_id: Mapped[int] = mapped_column(Integer, ForeignKey("insumos.id", ondelete="CASCADE"), nullable=False)
    quantidade: Mapped[float] = mapped_column(Float, nullable=False)
    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    custo_total_cent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    despesa_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("despesas.id", ondelete="SET NULL"), nullable=True)
    lote_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("lotes_producao.id", ondelete="SET NULL"), nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)


class EstoqueAmbar(Base):
    __tablename__ = "estoques_ambar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fragrancia_nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    saldo_ml: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    minimo_ml: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    atualizado_em: Mapped[str | None] = mapped_column(Text, nullable=True)


class MovimentoAmbar(Base):
    __tablename__ = "movimentos_ambar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ambar_id: Mapped[int] = mapped_column(Integer, ForeignKey("estoques_ambar.id", ondelete="CASCADE"), nullable=False)
    quantidade_ml: Mapped[float] = mapped_column(Float, nullable=False)
    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    venda_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("vendas.id", ondelete="SET NULL"), nullable=True)
    lote_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("lotes_producao.id", ondelete="SET NULL"), nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=False, default=agora, server_default=_DEFAULT_CRIADO_EM)
