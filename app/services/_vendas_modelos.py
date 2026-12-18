"""Modelos de entrada e saída do serviço de Vendas (PROJETO §8.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.enums import CanalVenda, FormaPagamento, StatusEntrega
from app.services._validacao import (
    converter_centavos,
    converter_inteiro,
    converter_percentual,
    limpar_texto,
)
from app.services.parcelas import ParcelaItem


class ItemVendaEntrada(BaseModel):
    """Um item de produto enviado para cálculo ou gravação de venda."""

    produto_id: int
    quantidade: int = 1
    preco_unit_cent: int | None = None
    desconto_cent: int = 0
    desconto_pct: float | None = None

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
            raise ValueError("Quantidade deve ser pelo menos 1.")
        return res

    @field_validator("preco_unit_cent", mode="before")
    @classmethod
    def _val_preco(cls, v: Any) -> int | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return converter_centavos(v, padrao_zero=False)

    @field_validator("desconto_cent", mode="before")
    @classmethod
    def _val_desc_cent(cls, v: Any) -> int:
        return converter_centavos(v, padrao_zero=True)

    @field_validator("desconto_pct", mode="before")
    @classmethod
    def _val_desc_pct(cls, v: Any) -> float | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return converter_percentual(v, minimo=0.0, maximo=100.0)


class VendaEntrada(BaseModel):
    """Dados completos para criação ou edição de uma venda."""

    data_venda: str | date | None = None
    cliente_id: int | None = None
    cliente_nome: str | None = None
    vendedor_id: int | None = None
    percentual_comissao: float | None = None
    itens: list[ItemVendaEntrada] = Field(default_factory=list)
    desconto_geral_cent: int = 0
    desconto_geral_pct: float | None = None
    frete_cent: int = 0
    forma_pagamento: FormaPagamento = FormaPagamento.PIX
    qtd_parcelas: int = 1
    primeiro_vencimento: str | date | None = None
    parcelas_customizadas: list[ParcelaItem] | None = None
    recebido_agora: bool = False
    conta_id: int | None = None
    observacoes: str | None = None
    canal: CanalVenda = CanalVenda.PRESENCIAL
    pedido_externo: str | None = None
    taxa_plataforma_cent: int = 0

    @field_validator("cliente_id", "vendedor_id", "conta_id", mode="before")
    @classmethod
    def _val_id_opcional(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1, nome_campo="Identificador")

    @field_validator("cliente_nome", "observacoes", "pedido_externo", mode="before")
    @classmethod
    def _val_texto_opcional(cls, v: Any) -> str | None:
        return limpar_texto(v)

    @field_validator("canal", mode="before")
    @classmethod
    def _val_canal(cls, v: Any) -> CanalVenda:
        if isinstance(v, CanalVenda):
            return v
        texto = str(v or CanalVenda.PRESENCIAL.value).strip().upper()
        try:
            return CanalVenda(texto)
        except ValueError as exc:
            raise ValueError(f"Canal de venda inválido: {v!r}.") from exc

    @field_validator("percentual_comissao", "desconto_geral_pct", mode="before")
    @classmethod
    def _val_pct_opcional(cls, v: Any) -> float | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return converter_percentual(v, minimo=0.0, maximo=100.0)

    @field_validator("desconto_geral_cent", "frete_cent", "taxa_plataforma_cent", mode="before")
    @classmethod
    def _val_moeda_nao_negativa(cls, v: Any) -> int:
        return converter_centavos(v, padrao_zero=True)

    @field_validator("qtd_parcelas", mode="before")
    @classmethod
    def _val_qtd_parcelas(cls, v: Any) -> int:
        res = converter_inteiro(v, padrao=1, minimo=1, maximo=120, nome_campo="Parcelas")
        return res if res is not None else 1

    @field_validator("forma_pagamento", mode="before")
    @classmethod
    def _val_forma(cls, v: Any) -> FormaPagamento:
        if isinstance(v, FormaPagamento):
            return v
        texto = str(v or FormaPagamento.PIX.value).strip().upper()
        try:
            return FormaPagamento(texto)
        except ValueError as exc:
            raise ValueError(f"Forma de pagamento inválida: {v!r}.") from exc

    @field_validator("data_venda", mode="before")
    @classmethod
    def _val_data_venda(cls, v: Any) -> str | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, datetime):
            return v.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(v, date):
            return v.isoformat()
        texto = str(v).strip()
        try:
            if len(texto) == 10:
                return date.fromisoformat(texto).isoformat()
            return datetime.fromisoformat(texto).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError as exc:
            raise ValueError("Data da venda inválida.") from exc

    @field_validator("primeiro_vencimento", mode="before")
    @classmethod
    def _val_primeiro_venc(cls, v: Any) -> str | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, date):
            return v.isoformat()
        texto = str(v).strip()
        try:
            return date.fromisoformat(texto[:10]).isoformat()
        except ValueError as exc:
            raise ValueError("Data do primeiro vencimento inválida.") from exc


class VendaEdicaoEntrada(VendaEntrada):
    """Dados para edição de uma venda existente (itens opcionais em edição só de obs/entrega)."""

    itens: list[ItemVendaEntrada] | None = None
    status_entrega: StatusEntrega | None = None

    @field_validator("status_entrega", mode="before")
    @classmethod
    def _val_status_entrega(cls, v: Any) -> StatusEntrega | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, StatusEntrega):
            return v
        texto = str(v).strip().upper()
        try:
            return StatusEntrega(texto)
        except ValueError as exc:
            raise ValueError(f"Status de entrega inválido: {v!r}.") from exc


@dataclass(frozen=True)
class VendasFiltro:
    """Filtros aceitos pela listagem da Central de Pedidos."""

    busca: str = ""
    inicio: str = ""
    fim: str = ""
    status_pagamento: str = "TODOS"
    status_entrega: str = "TODOS"
    status_producao: str = "TODOS"
    vendedor_id: int | None = None
    canal: str = "TODOS"


@dataclass(frozen=True)
class ResumoVendas:
    """Totais consolidados dos pedidos que atendem aos filtros ativos."""

    total_pedidos: int
    total_ativos: int
    total_cancelados: int
    soma_valor_cent: int
    soma_comissao_cent: int
    soma_pago_cent: int
    soma_aberto_cent: int
    inclui_canceladas: bool = False


@dataclass(frozen=True)
class ItemCalculado:
    """Resultado financeiro de um item após validação e desconto."""

    produto_id: int
    quantidade: int
    preco_unit_cent: int
    bruto_cent: int
    desconto_cent: int
    subtotal_cent: int


@dataclass(frozen=True)
class TotaisVenda:
    """Totais consolidados da venda (única fonte da verdade)."""

    itens: list[ItemCalculado]
    subtotal_cent: int
    desconto_cent: int
    frete_cent: int
    total_cent: int
