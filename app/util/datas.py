"""Utilitários de data e hora no fuso de Brasília (PROJETO §6.2)."""

from __future__ import annotations

import calendar
from datetime import date, datetime
from zoneinfo import ZoneInfo

FUSO_BRASILIA = ZoneInfo("America/Sao_Paulo")


def agora() -> str:
    """Retorna data e hora atual em Brasília no formato 'YYYY-MM-DD HH:MM:SS'."""
    return datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%d %H:%M:%S")


def hoje() -> date:
    """Retorna a data atual no horário de Brasília."""
    return datetime.now(FUSO_BRASILIA).date()


def ultimo_dia_do_mes(ano: int, mes: int) -> int:
    """Retorna o último dia (28..31) do mês informado."""
    return calendar.monthrange(ano, mes)[1]


def add_meses(data: date, n: int) -> date:
    """Soma n meses preservando o dia original (ou o último dia do mês destino)."""
    mes_total = (data.month - 1) + n
    ano_dest = data.year + mes_total // 12
    mes_dest = (mes_total % 12) + 1
    dia_dest = min(data.day, ultimo_dia_do_mes(ano_dest, mes_dest))
    return date(ano_dest, mes_dest, dia_dest)


def competencia(data: date | datetime | str) -> str:
    """Extrai a competência no formato 'YYYY-MM'."""
    if isinstance(data, datetime):
        return data.strftime("%Y-%m")
    if isinstance(data, date):
        return data.strftime("%Y-%m")
    texto = str(data).strip()
    if len(texto) >= 7:
        return texto[:7]
    raise ValueError(f"Data inválida para competência: {data!r}")


def formatar_data(valor: date | datetime | str | None) -> str:
    """Formata data ISO/date/datetime como 'dd/mm/aaaa' (filtro Jinja |data)."""
    if not valor:
        return ""
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    texto = str(valor).strip()
    try:
        dt = date.fromisoformat(texto[:10])
        return dt.strftime("%d/%m/%Y")
    except ValueError:
        return texto


def formatar_data_hora(valor: datetime | str | None) -> str:
    """Formata momento ISO/datetime como 'dd/mm/aaaa HH:MM' (filtro Jinja |data_hora)."""
    if not valor:
        return ""
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    texto = str(valor).strip()
    try:
        dt = datetime.fromisoformat(texto)
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return texto


def formatar_pedido(numero: int | str | None) -> str:
    """Formata o número inteiro do pedido como 'PED-0001' (filtro Jinja |pedido)."""
    if numero is None or numero == "":
        return ""
    return f"PED-{int(numero):04d}"
