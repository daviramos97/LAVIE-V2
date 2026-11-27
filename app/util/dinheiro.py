"""Utilitários monetários — dinheiro sempre em centavos (int), sem float (PROJETO §6.1)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_REGEX_NUMERO = re.compile(r"^[+-]?[0-9.,]+$")


def _limpar_texto_monetario(texto: str) -> str:
    limpo = texto.replace("\xa0", " ").strip()
    limpo = re.sub(r"(?i)r\$", "", limpo).strip()
    limpo = limpo.replace(" ", "")
    return limpo


def _texto_para_decimal(texto: str) -> Decimal:
    limpo = _limpar_texto_monetario(texto)
    if not limpo:
        raise ValueError("Valor monetário não pode ser vazio.")
    if not _REGEX_NUMERO.match(limpo):
        raise ValueError(f"Valor monetário inválido: {texto!r}")

    sinal = ""
    if limpo[0] in "+-":
        sinal = limpo[0]
        corpo = limpo[1:]
    else:
        corpo = limpo

    if not corpo or not any(ch.isdigit() for ch in corpo):
        raise ValueError(f"Valor monetário inválido: {texto!r}")

    tem_virgula = "," in corpo
    tem_ponto = "." in corpo

    if tem_virgula and tem_ponto:
        if corpo.rfind(",") > corpo.rfind("."):
            # Formato brasileiro: 1.234,56
            if corpo.count(",") > 1:
                raise ValueError(f"Valor monetário inválido: {texto!r}")
            corpo = corpo.replace(".", "").replace(",", ".")
        else:
            # Formato americano: 1,234.56
            if corpo.count(".") > 1:
                raise ValueError(f"Valor monetário inválido: {texto!r}")
            corpo = corpo.replace(",", "")
    elif tem_virgula:
        if corpo.count(",") > 1:
            raise ValueError(f"Valor monetário inválido: {texto!r}")
        corpo = corpo.replace(",", ".")
    elif tem_ponto:
        if corpo.count(".") > 1:
            # Múltiplos pontos como separadores de milhar (ex.: 1.234.567)
            corpo = corpo.replace(".", "")

    try:
        valor = Decimal(f"{sinal}{corpo}")
    except InvalidOperation as exc:
        raise ValueError(f"Valor monetário inválido: {texto!r}") from exc

    if not valor.is_finite():
        raise ValueError(f"Valor monetário inválido: {texto!r}")
    return valor


def para_centavos(valor: str | int | Decimal | None) -> int:
    """Converte um valor monetário (BR, US, int ou Decimal) em centavos (int).

    Arredonda com ROUND_HALF_UP. Rejeita valores vazios ou inválidos.
    """
    if valor is None or isinstance(valor, bool):
        raise ValueError("Valor monetário não pode ser vazio.")

    if isinstance(valor, int):
        return valor * 100

    if isinstance(valor, Decimal):
        if not valor.is_finite():
            raise ValueError(f"Valor monetário inválido: {valor!r}")
        dec = valor
    elif isinstance(valor, str):
        dec = _texto_para_decimal(valor)
    else:
        raise ValueError(f"Tipo inválido para valor monetário: {type(valor).__name__}")

    centavos = (dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(centavos)


def brl(cent: int | None) -> str:
    """Formata centavos inteiros no padrão brasileiro: 'R$ 1.234,56'."""
    if cent is None:
        cent = 0
    sinal = "-" if cent < 0 else ""
    reais, centavos = divmod(abs(int(cent)), 100)
    reais_fmt = f"{reais:,}".replace(",", ".")
    return f"{sinal}R$ {reais_fmt},{centavos:02d}"


def ratear(total_cent: int, n: int) -> list[int]:
    """Divide um total em n parcelas inteiras; a última recebe a diferença."""
    if n < 1:
        raise ValueError("Número de parcelas deve ser pelo menos 1.")
    if n == 1:
        return [total_cent]

    sinal = -1 if total_cent < 0 else 1
    base, resto = divmod(abs(total_cent), n)
    parcelas = [sinal * base] * n
    parcelas[-1] += sinal * resto
    return parcelas


def aplicar_percentual(valor_cent: int, pct: float | Decimal | int | str) -> int:
    """Calcula um percentual sobre um valor em centavos com ROUND_HALF_UP."""
    resultado = (Decimal(int(valor_cent)) * Decimal(str(pct))) / Decimal("100")
    return int(resultado.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
