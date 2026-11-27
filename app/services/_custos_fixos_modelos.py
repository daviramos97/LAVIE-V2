"""Modelos Pydantic, filtros e helpers de competência de Custos Fixos (PROJETO §8.6)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

from app.enums import FormaPagamento
from app.erros import RegraNegocioError
from app.services._validacao import converter_centavos, converter_inteiro, limpar_texto
from app.util.datas import ultimo_dia_do_mes

_RE_COMPETENCIA = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def validar_competencia(valor: str, nome_campo: str = "Competência") -> str:
    """Valida e normaliza competência no formato YYYY-MM."""
    texto = str(valor or "").strip()
    if not _RE_COMPETENCIA.match(texto):
        raise RegraNegocioError(f"{nome_campo} deve estar no formato AAAA-MM.", campo="inicio")
    return texto


def iterar_competencias(inicio: str, fim: str) -> list[str]:
    """Retorna lista inclusiva de competências YYYY-MM entre inicio e fim."""
    if inicio > fim:
        return []
    ano, mes = map(int, inicio.split("-"))
    ano_f, mes_f = map(int, fim.split("-"))
    resultado: list[str] = []
    while (ano, mes) <= (ano_f, mes_f):
        resultado.append(f"{ano:04d}-{mes:02d}")
        if mes == 12:
            ano += 1
            mes = 1
        else:
            mes += 1
    return resultado


def data_vencimento_competencia(comp: str, dia_vencimento: int) -> str:
    ano, mes = map(int, comp.split("-"))
    dia = min(dia_vencimento, ultimo_dia_do_mes(ano, mes))
    return date(ano, mes, dia).isoformat()


def montar_descricao_fixa(descricao: str | None, comp: str) -> str:
    ano, mes = comp.split("-")
    ref = f"Ref. {mes}/{ano}"
    base = (descricao or "").strip()
    return f"{base} ({ref})" if base else f"[Custo Fixo] {ref}"


class CustoFixoEntrada(BaseModel):
    fornecedor_id: int | None = None
    fornecedor_nome: str | None = None
    categoria_id: int | None = None
    descricao: str | None = None
    valor_cent: int
    dia_vencimento: int
    forma_pagamento: str = FormaPagamento.PIX.value
    conta_id: int | None = None
    cartao_id: int | None = None
    inicio: str
    fim: str | None = None
    ativo: bool = True

    @field_validator("fornecedor_id", "categoria_id", "conta_id", "cartao_id", mode="before")
    @classmethod
    def _val_ids(cls, v: Any) -> int | None:
        return converter_inteiro(v, padrao=None, minimo=1)

    @field_validator("fornecedor_nome", "descricao", mode="before")
    @classmethod
    def _val_textos(cls, v: Any) -> str | None:
        return limpar_texto(v)

    @field_validator("valor_cent", mode="before")
    @classmethod
    def _val_valor(cls, v: Any) -> int:
        cent = converter_centavos(v, padrao_zero=False)
        if cent <= 0:
            raise ValueError("O valor do custo fixo deve ser maior que zero.")
        return cent

    @field_validator("dia_vencimento", mode="before")
    @classmethod
    def _val_dia(cls, v: Any) -> int:
        dia = converter_inteiro(v, padrao=None, minimo=1, maximo=31, nome_campo="Dia de vencimento")
        if dia is None:
            raise ValueError("Informe o dia de vencimento (1 a 31).")
        return dia

    @field_validator("forma_pagamento", mode="before")
    @classmethod
    def _val_forma(cls, v: Any) -> str:
        texto = str(v or FormaPagamento.PIX.value).strip().upper()
        try:
            return FormaPagamento(texto).value
        except ValueError as exc:
            raise ValueError("Forma de pagamento inválida.") from exc

    @field_validator("inicio", mode="before")
    @classmethod
    def _val_inicio(cls, v: Any) -> str:
        texto = str(v or "").strip()
        if not _RE_COMPETENCIA.match(texto):
            raise ValueError("Mês de início deve estar no formato AAAA-MM.")
        return texto

    @field_validator("fim", mode="before")
    @classmethod
    def _val_fim(cls, v: Any) -> str | None:
        texto = limpar_texto(v)
        if not texto:
            return None
        if not _RE_COMPETENCIA.match(texto):
            raise ValueError("Mês de término deve estar no formato AAAA-MM.")
        return texto

    @model_validator(mode="after")
    def _validar_intervalo(self) -> CustoFixoEntrada:
        if self.fim and self.fim < self.inicio:
            raise ValueError("O mês de término não pode ser anterior ao mês de início.")
        if self.fornecedor_id is None and not self.fornecedor_nome:
            raise ValueError("Informe o fornecedor.")
        return self


@dataclass
class CustosFixosFiltro:
    q: str = ""
    ativo: str = "ativos"


@dataclass
class ResumoCustosFixos:
    total_filtrado: int
    total_ativos: int
    total_inativos: int
    total_mensal_ativo_cent: int
