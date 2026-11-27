"""Modelos, filtros e helpers compartilhados do módulo Financeiro."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.enums import StatusPagamento, StatusParcela
from app.erros import RegraNegocioError
from app.models import Parcela
from app.util.datas import hoje

MESES_PT: tuple[str, ...] = (
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)

STATUS_FILTRO_PARCELAS: tuple[tuple[str, str], ...] = (
    ("ABERTAS", "Em aberto"),
    ("ATRASADAS", "Atrasadas"),
    ("PAGAS", "Pagas"),
    ("TODAS", "Todas (exceto canceladas)"),
)


@dataclass
class ParcelasFinanceiroFiltro:
    """Filtros das telas Contas a Receber e Contas a Pagar."""

    status: str = "ABERTAS"  # ABERTAS | ATRASADAS | PAGAS | TODAS
    inicio: str = ""
    fim: str = ""
    busca: str = ""
    conta_id: int | None = None
    cartao_id: int | None = None


@dataclass
class ResumoParcelas:
    """Totais dos cartões de resumo de Contas a Pagar / Contas a Receber."""

    total_vencido_cent: int = 0
    qtd_vencidas: int = 0
    vence_7_dias_cent: int = 0
    qtd_7_dias: int = 0
    total_aberto_cent: int = 0
    qtd_abertas: int = 0
    total_pago_cent: int = 0
    qtd_pagas: int = 0


def _int_opcional(valor: Any) -> int | None:
    if valor is None or valor == "":
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def normalizar_filtro_parcelas(
    filtros: ParcelasFinanceiroFiltro | dict[str, Any] | None,
) -> ParcelasFinanceiroFiltro:
    """Normaliza filtros aceitando dataclass, dict ou None."""
    if filtros is None:
        return ParcelasFinanceiroFiltro()
    if isinstance(filtros, dict):
        f = ParcelasFinanceiroFiltro(
            status=str(filtros.get("status") or "ABERTAS"),
            inicio=str(filtros.get("inicio") or ""),
            fim=str(filtros.get("fim") or ""),
            busca=str(filtros.get("busca") or ""),
            conta_id=_int_opcional(filtros.get("conta_id")),
            cartao_id=_int_opcional(filtros.get("cartao_id")),
        )
    else:
        f = ParcelasFinanceiroFiltro(
            status=filtros.status or "ABERTAS",
            inicio=filtros.inicio or "",
            fim=filtros.fim or "",
            busca=filtros.busca or "",
            conta_id=filtros.conta_id,
            cartao_id=filtros.cartao_id,
        )

    st = f.status.strip().upper()
    if st not in {"ABERTAS", "ATRASADAS", "PAGAS", "TODAS"}:
        st = "ABERTAS"
    f.status = st
    f.inicio = normalizar_data_opcional(f.inicio) or ""
    f.fim = normalizar_data_opcional(f.fim) or ""
    f.busca = f.busca.strip()
    return f


def normalizar_data_opcional(valor: date | str | None) -> str | None:
    """Converte data opcional para ISO 'YYYY-MM-DD' ou retorna None se vazia."""
    if valor is None:
        return None
    if isinstance(valor, date):
        return valor.isoformat()
    texto = str(valor).strip()
    if not texto:
        return None
    try:
        return date.fromisoformat(texto[:10]).isoformat()
    except ValueError:
        return None


def normalizar_data_obrigatoria(
    valor: date | str | None,
    *,
    campo: str,
    padrao: date | None = None,
) -> str:
    """Converte data obrigatória para ISO 'YYYY-MM-DD', levantando RegraNegocioError se inválida."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if padrao is not None:
            return padrao.isoformat()
        raise RegraNegocioError(f"Informe uma data válida para {campo}.", campo=campo)
    if isinstance(valor, date):
        return valor.isoformat()
    texto = str(valor).strip()
    try:
        return date.fromisoformat(texto[:10]).isoformat()
    except ValueError as exc:
        raise RegraNegocioError(f"Data inválida para {campo}: {texto!r}.", campo=campo) from exc


def rotulo_competencia(comp: str) -> str:
    """Formata 'YYYY-MM' como 'Novembro / 2026'."""
    partes = comp.split("-")
    if len(partes) != 2:
        return comp
    ano, mes = int(partes[0]), int(partes[1])
    nome = MESES_PT[mes] if 1 <= mes <= 12 else f"{mes:02d}"
    return f"{nome} / {ano}"


def status_parcela_exibicao(status: str, vencimento: str, hoje_iso: str) -> str:
    if status == StatusParcela.PAGO.value:
        return StatusPagamento.PAGO.value
    if status == StatusParcela.PENDENTE.value and vencimento < hoje_iso:
        return StatusPagamento.ATRASADO.value
    return status


def aplicar_filtro_status_parcela(stmt: Any, status_filtro: str, hoje_iso: str) -> Any:
    if status_filtro == "ABERTAS":
        return stmt.where(Parcela.status == StatusParcela.PENDENTE.value)
    if status_filtro == "ATRASADAS":
        return stmt.where(
            Parcela.status == StatusParcela.PENDENTE.value,
            Parcela.vencimento < hoje_iso,
        )
    if status_filtro == "PAGAS":
        return stmt.where(Parcela.status == StatusParcela.PAGO.value)
    return stmt


def aplicar_periodo_parcela(stmt: Any, inicio: str, fim: str) -> Any:
    if inicio:
        stmt = stmt.where(Parcela.vencimento >= inicio)
    if fim:
        stmt = stmt.where(Parcela.vencimento <= fim)
    return stmt


def calcular_resumo_parcelas(
    db: Session,
    base_sem_periodo: Any,
    inicio: str,
    fim: str,
    hoje_iso: str,
    limite_7_iso: str,
) -> ResumoParcelas:
    """Calcula os 4 cartões de resumo (vencido, próximos 7 dias, aberto/pago no período)."""
    sg = base_sem_periodo.subquery()
    cond_venc = and_(sg.c.status == StatusParcela.PENDENTE.value, sg.c.vencimento < hoje_iso)
    cond_7d = and_(
        sg.c.status == StatusParcela.PENDENTE.value,
        sg.c.vencimento >= hoje_iso,
        sg.c.vencimento <= limite_7_iso,
    )
    venc_row = db.execute(
        select(
            func.coalesce(func.sum(case((cond_venc, sg.c.valor_cent), else_=0)), 0),
            func.coalesce(func.sum(case((cond_venc, 1), else_=0)), 0),
            func.coalesce(func.sum(case((cond_7d, sg.c.valor_cent), else_=0)), 0),
            func.coalesce(func.sum(case((cond_7d, 1), else_=0)), 0),
        )
    ).one()

    sp = aplicar_periodo_parcela(base_sem_periodo, inicio, fim).subquery()
    cond_ab = sp.c.status == StatusParcela.PENDENTE.value
    cond_pg = sp.c.status == StatusParcela.PAGO.value
    per_row = db.execute(
        select(
            func.coalesce(func.sum(case((cond_ab, sp.c.valor_cent), else_=0)), 0),
            func.coalesce(func.sum(case((cond_ab, 1), else_=0)), 0),
            func.coalesce(func.sum(case((cond_pg, sp.c.valor_cent), else_=0)), 0),
            func.coalesce(func.sum(case((cond_pg, 1), else_=0)), 0),
        )
    ).one()

    return ResumoParcelas(
        total_vencido_cent=int(venc_row[0] or 0),
        qtd_vencidas=int(venc_row[1] or 0),
        vence_7_dias_cent=int(venc_row[2] or 0),
        qtd_7_dias=int(venc_row[3] or 0),
        total_aberto_cent=int(per_row[0] or 0),
        qtd_abertas=int(per_row[1] or 0),
        total_pago_cent=int(per_row[2] or 0),
        qtd_pagas=int(per_row[3] or 0),
    )


def data_hoje_iso(data_ref: date | None = None) -> str:
    return (data_ref or hoje()).isoformat()
