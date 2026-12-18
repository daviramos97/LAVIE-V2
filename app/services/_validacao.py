"""Helpers compartilhados de validação e conversão Pydantic para os services."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from app.util.dinheiro import para_centavos
from app.util.texto import cpf_valido, so_digitos

LIMITE_PADRAO = 50


def limpar_texto(valor: Any) -> str | None:
    """Remove espaços extras e converte vazio em None."""
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


def limpar_obrigatorio(valor: Any, nome_campo: str) -> str:
    """Valida que um campo de texto obrigatório não está vazio."""
    texto = limpar_texto(valor)
    if not texto:
        raise ValueError(f"{nome_campo} é obrigatório.")
    return texto


def converter_centavos(
    valor: Any,
    *,
    padrao_zero: bool = True,
    permitir_negativo: bool = False,
) -> int:
    """Converte entrada de formulário (BR, US, int, Decimal) em centavos inteiros."""
    if isinstance(valor, int) and not isinstance(valor, bool):
        cent = valor
    elif valor is None or (isinstance(valor, str) and not valor.strip()):
        if padrao_zero:
            cent = 0
        else:
            raise ValueError("Informe um valor monetário válido.")
    else:
        try:
            cent = para_centavos(valor)
        except ValueError as exc:
            raise ValueError("Valor monetário inválido.") from exc

    if not permitir_negativo and cent < 0:
        raise ValueError("O valor não pode ser negativo.")
    return cent


def converter_percentual(valor: Any, *, minimo: float = 0.0, maximo: float = 100.0) -> float:
    """Converte percentual aceitando vírgula BR e valida faixa."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        raise ValueError("Informe o percentual.")
    texto = str(valor).strip().replace("%", "").replace(",", ".")
    try:
        dec = Decimal(texto)
    except InvalidOperation as exc:
        raise ValueError("Percentual inválido.") from exc
    if not dec.is_finite():
        raise ValueError("Percentual inválido.")
    numero = float(dec)
    if numero < minimo or numero > maximo:
        raise ValueError(f"Percentual deve estar entre {minimo:g}% e {maximo:g}%.")
    return numero


def converter_inteiro(
    valor: Any,
    *,
    padrao: int | None = None,
    minimo: int | None = None,
    maximo: int | None = None,
    nome_campo: str = "Valor",
) -> int | None:
    """Converte campo numérico inteiro de formulário com limites opcionais."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return padrao
    try:
        numero = int(str(valor).strip())
    except ValueError as exc:
        raise ValueError(f"{nome_campo} deve ser um número inteiro.") from exc
    if minimo is not None and numero < minimo:
        raise ValueError(f"{nome_campo} deve ser no mínimo {minimo}.")
    if maximo is not None and numero > maximo:
        raise ValueError(f"{nome_campo} deve ser no máximo {maximo}.")
    return numero


def limpar_digitos_opcional(valor: Any) -> str | None:
    """Extrai apenas dígitos; retorna None se vazio."""
    digitos = so_digitos(limpar_texto(valor))
    return digitos or None


def validar_cpf_opcional(valor: Any) -> str | None:
    """Normaliza para dígitos e valida CPF brasileiro quando preenchido."""
    digitos = limpar_digitos_opcional(valor)
    if not digitos:
        return None
    if not cpf_valido(digitos):
        raise ValueError("CPF inválido.")
    return digitos


def validar_data_iso_opcional(valor: Any) -> str | None:
    """Valida data opcional no formato ISO YYYY-MM-DD."""
    texto = limpar_texto(valor)
    if not texto:
        return None
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as exc:
        raise ValueError("Data inválida.") from exc


def validar_uf_opcional(valor: Any) -> str | None:
    """Normaliza UF (2 letras maiúsculas) quando preenchida."""
    texto = limpar_texto(valor)
    if not texto:
        return None
    uf = texto.upper()
    if len(uf) != 2 or not uf.isalpha():
        raise ValueError("UF deve conter 2 letras (ex.: SP).")
    return uf


def extrair_erros_pydantic(exc: ValidationError) -> dict[str, str]:
    """Extrai dicionário campo -> mensagem amigável a partir de ValidationError."""
    erros: dict[str, str] = {}
    for err in exc.errors():
        loc = err.get("loc") or ()
        campo = str(loc[0]) if loc else "_geral"
        msg = str(err.get("msg", "Valor inválido."))
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, ") :]
        erros.setdefault(campo, msg)
    return erros


def converter_float_br(valor: str | None, padrao: float = 0.0) -> float:
    """Converte string numérica PT-BR (vírgula ou ponto) em float; retorna padrao se inválido."""
    txt = (valor or "").strip()
    if not txt:
        return padrao
    if "," in txt:
        txt = txt.replace(".", "").replace(",", ".")
    try:
        return float(txt)
    except ValueError:
        return padrao
