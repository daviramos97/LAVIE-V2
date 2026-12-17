"""Modelos Pydantic e dataclasses do módulo de Despesas (PROJETO §8.5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

from app.enums import FormaPagamento, TipoDespesa
from app.services._validacao import converter_centavos, converter_inteiro, limpar_texto
from app.services.parcelas import ParcelaItem
from app.util.datas import hoje


def _validar_data_iso(valor: Any, nome_campo: str, obrigatorio: bool = True) -> str | None:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if obrigatorio:
            return hoje().isoformat()
        return None
    if isinstance(valor, date):
        return valor.isoformat()
    texto = str(valor).strip()
    try:
        return date.fromisoformat(texto[:10]).isoformat()
    except ValueError as exc:
        raise ValueError(f"{nome_campo} inválida: {texto!r}.") from exc


class DespesaEntrada(BaseModel):
    tipo: TipoDespesa = TipoDespesa.UNICA
    data_compra: str = ""
    fornecedor_id: int | None = None
    fornecedor_nome: str | None = None
    categoria_id: int | None = None
    descricao: str | None = None
    valor_cent: int
    forma_pagamento: FormaPagamento = FormaPagamento.PIX
    conta_id: int | None = None
    cartao_id: int | None = None
    primeiro_vencimento: str | None = None
    qtd_parcelas: int = 1
    parcelas_customizadas: list[ParcelaItem] | None = None
    ja_paga: bool = False
    dia_vencimento: int | None = None
    fim_competencia: str | None = None

    @field_validator("tipo", mode="before")
    @classmethod
    def _val_tipo(cls, v: Any) -> TipoDespesa:
        if isinstance(v, TipoDespesa):
            return v
        texto = str(v or TipoDespesa.UNICA.value).strip().upper()
        try:
            return TipoDespesa(texto)
        except ValueError as exc:
            raise ValueError(f"Tipo de despesa inválido: {v!r}.") from exc

    @field_validator("data_compra", mode="before")
    @classmethod
    def _val_data_compra(cls, v: Any) -> str:
        res = _validar_data_iso(v, "Data da compra", obrigatorio=True)
        assert res is not None
        return res

    @field_validator("primeiro_vencimento", mode="before")
    @classmethod
    def _val_primeiro_venc(cls, v: Any) -> str | None:
        return _validar_data_iso(v, "Primeiro vencimento", obrigatorio=False)

    @field_validator("fornecedor_id", "categoria_id", "conta_id", "cartao_id", mode="before")
    @classmethod
    def _val_ids(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1)

    @field_validator("fornecedor_nome", "descricao", "fim_competencia", mode="before")
    @classmethod
    def _val_textos(cls, v: Any) -> str | None:
        return limpar_texto(v)

    @field_validator("valor_cent", mode="before")
    @classmethod
    def _val_valor(cls, v: Any) -> int:
        cent = converter_centavos(v, padrao_zero=False)
        if cent <= 0:
            raise ValueError("O valor da despesa deve ser maior que zero.")
        return cent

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

    @field_validator("qtd_parcelas", mode="before")
    @classmethod
    def _val_qtd(cls, v: Any) -> int:
        qtd = converter_inteiro(v, padrao=1, minimo=1, maximo=120, nome_campo="Quantidade de parcelas")
        return qtd or 1

    @field_validator("dia_vencimento", mode="before")
    @classmethod
    def _val_dia_venc(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1, maximo=31, nome_campo="Dia de vencimento")

    @model_validator(mode="after")
    def _val_fornecedor(self) -> DespesaEntrada:
        if self.fornecedor_id is None and not self.fornecedor_nome:
            raise ValueError("Informe o fornecedor.")
        return self


class DespesaEdicaoEntrada(BaseModel):
    data_compra: str | None = None
    fornecedor_id: int | None = None
    fornecedor_nome: str | None = None
    vendedor_id: int | None = None
    categoria_id: int | None = None
    descricao: str | None = None
    valor_cent: int | None = None
    forma_pagamento: FormaPagamento | None = None
    conta_id: int | None = None
    cartao_id: int | None = None
    primeiro_vencimento: str | None = None
    qtd_parcelas: int | None = None
    parcelas_customizadas: list[ParcelaItem] | None = None

    @field_validator("data_compra", mode="before")
    @classmethod
    def _val_data_compra(cls, v: Any) -> str | None:
        return _validar_data_iso(v, "Data da compra", obrigatorio=False)

    @field_validator("primeiro_vencimento", mode="before")
    @classmethod
    def _val_primeiro_venc(cls, v: Any) -> str | None:
        return _validar_data_iso(v, "Primeiro vencimento", obrigatorio=False)

    @field_validator("fornecedor_id", "vendedor_id", "categoria_id", "conta_id", "cartao_id", mode="before")
    @classmethod
    def _val_ids(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1)

    @field_validator("fornecedor_nome", "descricao", mode="before")
    @classmethod
    def _val_textos(cls, v: Any) -> str | None:
        return limpar_texto(v)

    @field_validator("valor_cent", mode="before")
    @classmethod
    def _val_valor(cls, v: Any) -> int | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        cent = converter_centavos(v, padrao_zero=False)
        if cent <= 0:
            raise ValueError("O valor da despesa deve ser maior que zero.")
        return cent

    @field_validator("forma_pagamento", mode="before")
    @classmethod
    def _val_forma(cls, v: Any) -> FormaPagamento | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, FormaPagamento):
            return v
        texto = str(v).strip().upper()
        try:
            return FormaPagamento(texto)
        except ValueError as exc:
            raise ValueError(f"Forma de pagamento inválida: {v!r}.") from exc

    @field_validator("qtd_parcelas", mode="before")
    @classmethod
    def _val_qtd(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1, maximo=120, nome_campo="Quantidade de parcelas")


@dataclass
class DespesasFiltro:
    busca: str = ""
    inicio: str = ""
    fim: str = ""
    status_pagamento: str = "TODOS"  # TODOS | PENDENTE | PARCIAL | PAGO | ATRASADO | CANCELADO
    categoria_id: int | None = None
    tipo: str = "TODOS"  # TODOS | UNICA | PARCELADA | FIXA | COMISSAO
    fornecedor_id: int | None = None
    cartao_id: int | None = None


@dataclass
class ResumoDespesas:
    total_despesas: int
    soma_valor_cent: int
    soma_pago_cent: int
    soma_aberto_cent: int
    soma_atrasado_cent: int
    qtd_atrasadas: int
    total_ativas: int = 0
    total_canceladas: int = 0
    inclui_canceladas: bool = False
