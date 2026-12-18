"""Resolução de períodos, granularidade de eixo e helpers puros do Dashboard (PROJETO §8.10)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, StatusVenda
from app.models import Despesa, Parcela, Venda
from app.util.datas import add_meses, hoje, ultimo_dia_do_mes

PRESETS_PERIODO: tuple[tuple[str, str], ...] = (
    ("mes_atual", "Mês atual"),
    ("mes_anterior", "Mês anterior"),
    ("ultimos_30d", "Últimos 30 dias"),
    ("trimestre", "Trimestre"),
    ("ano_atual", "Ano atual"),
    ("tudo", "Tudo"),
    ("personalizado", "Personalizado"),
)
_PRESETS_VALIDOS = frozenset(chave for chave, _ in PRESETS_PERIODO)

REGIMES: tuple[tuple[str, str], ...] = (
    ("competencia", "Competência"),
    ("caixa", "Caixa"),
)
_REGIMES_VALIDOS = frozenset(chave for chave, _ in REGIMES)

ABAS_DASHBOARD: tuple[tuple[str, str], ...] = (
    ("vendas", "Vendas"),
    ("despesas", "Despesas"),
    ("resultado", "Resultado"),
    ("estoque", "Estoque"),
)
_ABAS_VALIDAS = frozenset(chave for chave, _ in ABAS_DASHBOARD)


def normalizar_preset(preset: str | None) -> str:
    chave = (preset or "mes_atual").strip().lower()
    return chave if chave in _PRESETS_VALIDOS else "mes_atual"


def normalizar_regime(regime: str | None) -> str:
    chave = (regime or "competencia").strip().lower()
    return chave if chave in _REGIMES_VALIDOS else "competencia"


def normalizar_aba(aba: str | None) -> str:
    chave = (aba or "vendas").strip().lower()
    return chave if chave in _ABAS_VALIDAS else "vendas"


def _parse_data_opcional(valor: date | str | None) -> date | None:
    if valor is None:
        return None
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()[:10]
    if not texto:
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


def _intervalo_tudo(db: Session | None, ref: date) -> tuple[date, date]:
    """Determina os limites históricos do banco para o preset 'tudo'."""
    if db is None:
        return date(ref.year, 1, 1), ref

    min_venda = db.execute(
        select(func.min(func.substr(Venda.data_venda, 1, 10))).where(
            Venda.status == StatusVenda.ATIVA.value
        )
    ).scalar_one()
    min_desp = db.execute(
        select(func.min(Despesa.data_compra)).where(Despesa.status == StatusDespesa.ATIVA.value)
    ).scalar_one()
    min_pago = db.execute(
        select(func.min(Parcela.pago_em)).where(Parcela.status == StatusParcela.PAGO.value)
    ).scalar_one()

    max_venda = db.execute(
        select(func.max(func.substr(Venda.data_venda, 1, 10))).where(
            Venda.status == StatusVenda.ATIVA.value
        )
    ).scalar_one()
    max_desp = db.execute(
        select(func.max(Despesa.data_compra)).where(Despesa.status == StatusDespesa.ATIVA.value)
    ).scalar_one()
    max_pago = db.execute(
        select(func.max(Parcela.pago_em)).where(Parcela.status == StatusParcela.PAGO.value)
    ).scalar_one()

    datas_min = [d for d in (_parse_data_opcional(x) for x in (min_venda, min_desp, min_pago)) if d]
    datas_max = [d for d in (_parse_data_opcional(x) for x in (max_venda, max_desp, max_pago)) if d]
    d_ini = min(datas_min) if datas_min else date(ref.year, 1, 1)
    d_fim = max(datas_max + [ref]) if datas_max else ref
    return d_ini, d_fim


def resolver_periodo(
    preset: str = "mes_atual",
    inicio: date | str | None = None,
    fim: date | str | None = None,
    *,
    data_ref: date | None = None,
    db: Session | None = None,
) -> tuple[date, date, date, date]:
    """Resolve preset ou datas personalizadas e calcula o período anterior equivalente."""
    ref = data_ref or hoje()
    chave = normalizar_preset(preset)

    if chave == "mes_atual":
        d_ini = date(ref.year, ref.month, 1)
        d_fim = date(ref.year, ref.month, ultimo_dia_do_mes(ref.year, ref.month))
    elif chave == "mes_anterior":
        base_ant = add_meses(date(ref.year, ref.month, 1), -1)
        d_ini = date(base_ant.year, base_ant.month, 1)
        d_fim = date(base_ant.year, base_ant.month, ultimo_dia_do_mes(base_ant.year, base_ant.month))
    elif chave == "ultimos_30d":
        d_fim = ref
        d_ini = ref - timedelta(days=29)
    elif chave == "trimestre":
        mes_ini = ((ref.month - 1) // 3) * 3 + 1
        d_ini = date(ref.year, mes_ini, 1)
        d_fim = date(ref.year, mes_ini + 2, ultimo_dia_do_mes(ref.year, mes_ini + 2))
    elif chave == "ano_atual":
        d_ini = date(ref.year, 1, 1)
        d_fim = date(ref.year, 12, 31)
    elif chave == "tudo":
        d_ini, d_fim = _intervalo_tudo(db, ref)
    else:
        d_ini = _parse_data_opcional(inicio) or date(ref.year, ref.month, 1)
        d_fim = _parse_data_opcional(fim) or ref

    if d_ini > d_fim:
        d_ini, d_fim = d_fim, d_ini

    dias = (d_fim - d_ini).days + 1
    prev_fim = d_ini - timedelta(days=1)
    prev_ini = prev_fim - timedelta(days=dias - 1)
    return d_ini, d_fim, prev_ini, prev_fim


def granularidade_eixo(d_ini: date, d_fim: date) -> str:
    """Define granularidade temporal: até 45d diário, 46..180d semanal, >180d mensal."""
    dias = max(1, (d_fim - d_ini).days + 1)
    if dias <= 45:
        return "diario"
    if dias <= 180:
        return "semanal"
    return "mensal"


def chave_bucket(data_iso: str, granularidade: str) -> str:
    """Converte 'YYYY-MM-DD' para a chave do bucket conforme granularidade."""
    dia = date.fromisoformat(data_iso[:10])
    if granularidade == "diario":
        return dia.isoformat()
    if granularidade == "semanal":
        iso_ano, iso_sem, _ = dia.isocalendar()
        return f"{iso_ano}-W{iso_sem:02d}"
    return f"{dia.year:04d}-{dia.month:02d}"


def gerar_buckets(d_ini: date, d_fim: date) -> tuple[str, list[tuple[str, str]]]:
    """Gera lista ordenada de pares (chave, rotulo) cobrindo [d_ini..d_fim]."""
    gran = granularidade_eixo(d_ini, d_fim)
    buckets: list[tuple[str, str]] = []
    vistos: set[str] = set()

    if gran == "mensal":
        atual = date(d_ini.year, d_ini.month, 1)
        limite = date(d_fim.year, d_fim.month, 1)
        while atual <= limite:
            chave = f"{atual.year:04d}-{atual.month:02d}"
            buckets.append((chave, f"{atual.month:02d}/{atual.year:04d}"))
            atual = add_meses(atual, 1)
        return gran, buckets

    atual = d_ini
    while atual <= d_fim:
        if gran == "diario":
            chave = atual.isoformat()
            rotulo = atual.strftime("%d/%m")
        else:
            iso_ano, iso_sem, _ = atual.isocalendar()
            chave = f"{iso_ano}-W{iso_sem:02d}"
            rotulo = f"Sem {iso_sem:02d}"
        if chave not in vistos:
            vistos.add(chave)
            buckets.append((chave, rotulo))
        atual += timedelta(days=1)

    return gran, buckets


def variacao_pct(atual: int | float, anterior: int | float) -> float | None:
    """Calcula variação % vs período anterior tratando divisão por zero."""
    if anterior == 0:
        return None
    return round(((atual - anterior) / abs(anterior)) * 100.0, 1)


def cent_para_reais(cent: int | None) -> float:
    """Converte centavos inteiros em reais (2 casas) apenas na borda de exibição/gráfico."""
    return round(int(cent or 0) / 100.0, 2)


def dividir_arredondado(numerador: int, denominador: int) -> int:
    """Divide inteiro por inteiro com arredondamento padrão (0 se denominador <= 0)."""
    if denominador <= 0:
        return 0
    sinal = -1 if numerador < 0 else 1
    return sinal * ((abs(numerador) + denominador // 2) // denominador)


def meta_periodo(
    preset: str,
    d_ini: date,
    d_fim: date,
    prev_ini: date,
    prev_fim: date,
) -> dict[str, Any]:
    """Retorna metadados formatados do período atual e anterior para exibição."""
    return {
        "preset": preset,
        "inicio": d_ini.isoformat(),
        "fim": d_fim.isoformat(),
        "prev_inicio": prev_ini.isoformat(),
        "prev_fim": prev_fim.isoformat(),
        "dias": (d_fim - d_ini).days + 1,
        "rotulo_atual": f"{d_ini.strftime('%d/%m/%Y')} a {d_fim.strftime('%d/%m/%Y')}",
        "rotulo_anterior": f"{prev_ini.strftime('%d/%m/%Y')} a {prev_fim.strftime('%d/%m/%Y')}",
    }
