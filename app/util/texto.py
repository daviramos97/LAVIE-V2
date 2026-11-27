"""Utilitários de normalização e formatação de texto (PROJETO §6.3)."""

from __future__ import annotations

import re
import unicodedata

_ESPACOS = re.compile(r"\s+")
_NAO_DIGITOS = re.compile(r"\D+")


def normalizar(s: str | None) -> str:
    """Remove acentos, converte para minúsculas e colapsa espaços."""
    if not s:
        return ""
    decomposto = unicodedata.normalize("NFKD", s)
    sem_acentos = "".join(ch for ch in decomposto if not unicodedata.combining(ch))
    return _ESPACOS.sub(" ", sem_acentos.strip().lower())


def so_digitos(s: str | None) -> str:
    """Mantém apenas caracteres numéricos (0-9)."""
    if not s:
        return ""
    return _NAO_DIGITOS.sub("", s)


def formatar_telefone(s: str | None) -> str:
    """Formata telefone brasileiro com 10 ou 11 dígitos."""
    if not s:
        return ""
    digitos = so_digitos(s)
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    return s.strip()


def formatar_cpf(s: str | None) -> str:
    """Formata CPF com 11 dígitos no padrão XXX.XXX.XXX-XX."""
    if not s:
        return ""
    digitos = so_digitos(s)
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return s.strip()


def cpf_valido(s: str | None) -> bool:
    """Valida CPF brasileiro pelos dígitos verificadores."""
    digitos = so_digitos(s)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False

    numeros = [int(d) for d in digitos]

    soma1 = sum(numeros[i] * (10 - i) for i in range(9))
    dv1 = (soma1 * 10) % 11
    dv1 = 0 if dv1 == 10 else dv1
    if numeros[9] != dv1:
        return False

    soma2 = sum(numeros[i] * (11 - i) for i in range(10))
    dv2 = (soma2 * 10) % 11
    dv2 = 0 if dv2 == 10 else dv2
    return numeros[10] == dv2
