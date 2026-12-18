"""Serviço principal do Dashboard Executivo (PROJETO §8.10).

Funções pequenas, testáveis e 100% em centavos (int) para competência e caixa.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, StatusVenda
from app.models import (
    Despesa,
    Parcela,
    Venda,
    VendaItem,
    vw_situacao_despesa,
    vw_situacao_venda,
)
from app.services._dashboard_despesas import aba_despesas
from app.services._dashboard_periodo import (
    ABAS_DASHBOARD,
    PRESETS_PERIODO,
    REGIMES,
    chave_bucket,
    gerar_buckets,
    granularidade_eixo,
    meta_periodo,
    normalizar_aba,
    normalizar_preset,
    normalizar_regime,
    resolver_periodo,
    variacao_pct,
)
from app.services._dashboard_resultado import aba_resultado, montar_dados_graficos
from app.services._dashboard_vendas import aba_vendas
from app.services.estoque import resumo_estoque
from app.util.datas import hoje

__all__ = [
    "ABAS_DASHBOARD",
    "PRESETS_PERIODO",
    "REGIMES",
    "aba_despesas",
    "aba_resultado",
    "aba_vendas",
    "carregar_dashboard",
    "granularidade_eixo",
    "kpis_gerais",
    "montar_dados_graficos",
    "normalizar_aba",
    "normalizar_preset",
    "normalizar_regime",
    "resolver_periodo",
    "serie_temporal",
]


def _totais_competencia(db: Session, d_ini: date, d_fim: date) -> dict[str, int]:
    ini_iso, fim_iso = d_ini.isoformat(), d_fim.isoformat()
    fim_ts = f"{fim_iso} 23:59:59"
    v_row = db.execute(
        select(
            func.coalesce(func.sum(Venda.total_cent), 0),
            func.coalesce(func.sum(Venda.subtotal_cent - Venda.desconto_cent), 0),
            func.coalesce(func.sum(vw_situacao_venda.c.pago_cent), 0),
            func.coalesce(func.sum(vw_situacao_venda.c.aberto_cent), 0),
            func.count(Venda.id),
        )
        .outerjoin(vw_situacao_venda, vw_situacao_venda.c.venda_id == Venda.id)
        .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
    ).one()
    cmv = int(
        db.execute(
            select(func.coalesce(func.sum(VendaItem.quantidade * VendaItem.custo_unit_cent), 0))
            .join(Venda, Venda.id == VendaItem.venda_id)
            .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
        ).scalar_one()
        or 0
    )
    d_row = db.execute(
        select(
            func.coalesce(func.sum(Despesa.valor_cent), 0),
            func.coalesce(func.sum(vw_situacao_despesa.c.pago_cent), 0),
            func.coalesce(func.sum(vw_situacao_despesa.c.aberto_cent), 0),
        )
        .outerjoin(vw_situacao_despesa, vw_situacao_despesa.c.despesa_id == Despesa.id)
        .where(
            Despesa.status == StatusDespesa.ATIVA.value,
            Despesa.data_compra >= ini_iso,
            Despesa.data_compra <= fim_iso,
        )
    ).one()
    base_prod = int(v_row[1] or 0)
    return {
        "receitas_cent": int(v_row[0] or 0),
        "receitas_pagas_cent": int(v_row[2] or 0),
        "receitas_pendentes_cent": int(v_row[3] or 0),
        "qtd_pedidos": int(v_row[4] or 0),
        "cmv_cent": cmv,
        "lucro_bruto_cent": base_prod - cmv,
        "despesas_cent": int(d_row[0] or 0),
        "despesas_pagas_cent": int(d_row[1] or 0),
        "despesas_pendentes_cent": int(d_row[2] or 0),
    }


def _totais_caixa(db: Session, d_ini: date, d_fim: date) -> dict[str, int]:
    ini_iso, fim_iso = d_ini.isoformat(), d_fim.isoformat()
    ent = db.execute(
        select(
            func.coalesce(func.sum(Parcela.valor_cent), 0),
            func.count(func.distinct(Parcela.venda_id)),
        )
        .join(Venda, Venda.id == Parcela.venda_id)
        .where(
            Parcela.venda_id.is_not(None),
            Parcela.status == StatusParcela.PAGO.value,
            Venda.status == StatusVenda.ATIVA.value,
            Parcela.pago_em >= ini_iso,
            Parcela.pago_em <= fim_iso,
        )
    ).one()
    sai = int(
        db.execute(
            select(func.coalesce(func.sum(Parcela.valor_cent), 0))
            .join(Despesa, Despesa.id == Parcela.despesa_id)
            .where(
                Parcela.despesa_id.is_not(None),
                Parcela.status == StatusParcela.PAGO.value,
                Despesa.status == StatusDespesa.ATIVA.value,
                Parcela.pago_em >= ini_iso,
                Parcela.pago_em <= fim_iso,
            )
        ).scalar_one()
        or 0
    )
    entradas = int(ent[0] or 0)
    return {
        "receitas_cent": entradas,
        "receitas_pagas_cent": entradas,
        "receitas_pendentes_cent": 0,
        "qtd_pedidos": int(ent[1] or 0),
        "despesas_cent": sai,
        "despesas_pagas_cent": sai,
        "despesas_pendentes_cent": 0,
    }


def _totais_pendentes_globais(db: Session, hoje_iso: str) -> tuple[dict[str, int], dict[str, int]]:
    rec = db.execute(
        select(
            func.coalesce(func.sum(Parcela.valor_cent), 0),
            func.count(Parcela.id),
            func.coalesce(func.sum(case((Parcela.vencimento < hoje_iso, Parcela.valor_cent), else_=0)), 0),
            func.coalesce(func.sum(case((Parcela.vencimento < hoje_iso, 1), else_=0)), 0),
        )
        .join(Venda, Venda.id == Parcela.venda_id)
        .where(
            Parcela.venda_id.is_not(None),
            Parcela.status == StatusParcela.PENDENTE.value,
            Venda.status == StatusVenda.ATIVA.value,
        )
    ).one()
    pag = db.execute(
        select(
            func.coalesce(func.sum(Parcela.valor_cent), 0),
            func.count(Parcela.id),
            func.coalesce(func.sum(case((Parcela.vencimento < hoje_iso, Parcela.valor_cent), else_=0)), 0),
            func.coalesce(func.sum(case((Parcela.vencimento < hoje_iso, 1), else_=0)), 0),
        )
        .join(Despesa, Despesa.id == Parcela.despesa_id)
        .where(
            Parcela.despesa_id.is_not(None),
            Parcela.status == StatusParcela.PENDENTE.value,
            Despesa.status == StatusDespesa.ATIVA.value,
        )
    ).one()
    return (
        {"total_cent": int(rec[0] or 0), "qtd": int(rec[1] or 0), "vencido_cent": int(rec[2] or 0), "vencido_qtd": int(rec[3] or 0)},
        {"total_cent": int(pag[0] or 0), "qtd": int(pag[1] or 0), "vencido_cent": int(pag[2] or 0), "vencido_qtd": int(pag[3] or 0)},
    )


def kpis_gerais(
    db: Session,
    d_ini: date,
    d_fim: date,
    prev_ini: date,
    prev_fim: date,
    regime: str = "competencia",
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Calcula KPIs principais do período, variações, pendências globais e estoque."""
    reg = normalizar_regime(regime)
    ref = data_ref or hoje()
    coletar = _totais_competencia if reg == "competencia" else _totais_caixa
    atual = coletar(db, d_ini, d_fim)
    anterior = coletar(db, prev_ini, prev_fim)

    rec, desp = atual["receitas_cent"], atual["despesas_cent"]
    rec_ant, desp_ant = anterior["receitas_cent"], anterior["despesas_cent"]
    lucro, lucro_ant = rec - desp, rec_ant - desp_ant
    margem = round((lucro / rec) * 100.0, 1) if rec > 0 else 0.0
    margem_ant = round((lucro_ant / rec_ant) * 100.0, 1) if rec_ant > 0 else None

    a_receber, a_pagar = _totais_pendentes_globais(db, ref.isoformat())
    est = resumo_estoque(db)
    from app.services.estoque_ambar import resumo_ambar

    amb = resumo_ambar(db)
    return {
        "regime": reg,
        "receitas_cent": rec,
        "receitas_anterior_cent": rec_ant,
        "receitas_var_pct": variacao_pct(rec, rec_ant),
        "receitas_pagas_cent": atual["receitas_pagas_cent"],
        "receitas_pendentes_cent": atual["receitas_pendentes_cent"],
        "despesas_cent": desp,
        "despesas_anterior_cent": desp_ant,
        "despesas_var_pct": variacao_pct(desp, desp_ant),
        "despesas_pagas_cent": atual["despesas_pagas_cent"],
        "despesas_pendentes_cent": atual["despesas_pendentes_cent"],
        "lucro_liquido_cent": lucro,
        "lucro_anterior_cent": lucro_ant,
        "lucro_var_pct": variacao_pct(lucro, lucro_ant),
        "margem_pct": margem,
        "margem_anterior_pct": margem_ant,
        "margem_var_pp": round(margem - margem_ant, 1) if margem_ant is not None else None,
        "cmv_cent": atual.get("cmv_cent"),
        "lucro_bruto_cent": atual.get("lucro_bruto_cent"),
        "qtd_pedidos": atual["qtd_pedidos"],
        "a_receber": a_receber,
        "a_pagar": a_pagar,
        "estoque": {
            "total_itens": est["total_itens"],
            "alertas": est["produtos_estoque_baixo"],
            "negativos": est["produtos_negativos"],
            "valor_custo_cent": est["valor_custo_cent"],
            "ambar_ml": amb["total_ml"],
            "ambar_alertas": amb["abaixo_minimo"],
        },
    }


def serie_temporal(db: Session, d_ini: date, d_fim: date, regime: str = "competencia") -> dict[str, Any]:
    """Agrupa vendas, despesas, lucro e margem % por bucket temporal (diário/semanal/mensal)."""
    reg = normalizar_regime(regime)
    gran, buckets = gerar_buckets(d_ini, d_fim)
    vendas_map = {chave: 0 for chave, _ in buckets}
    desp_map = {chave: 0 for chave, _ in buckets}
    ini_iso, fim_iso = d_ini.isoformat(), d_fim.isoformat()

    if reg == "competencia":
        dia_v = func.substr(Venda.data_venda, 1, 10)
        v_rows = db.execute(
            select(dia_v, func.coalesce(func.sum(Venda.total_cent), 0))
            .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= f"{fim_iso} 23:59:59")
            .group_by(dia_v)
        ).all()
        d_rows = db.execute(
            select(Despesa.data_compra, func.coalesce(func.sum(Despesa.valor_cent), 0))
            .where(
                Despesa.status == StatusDespesa.ATIVA.value,
                Despesa.data_compra >= ini_iso,
                Despesa.data_compra <= fim_iso,
            )
            .group_by(Despesa.data_compra)
        ).all()
    else:
        v_rows = db.execute(
            select(Parcela.pago_em, func.coalesce(func.sum(Parcela.valor_cent), 0))
            .join(Venda, Venda.id == Parcela.venda_id)
            .where(
                Parcela.venda_id.is_not(None), Parcela.status == StatusParcela.PAGO.value,
                Venda.status == StatusVenda.ATIVA.value, Parcela.pago_em >= ini_iso, Parcela.pago_em <= fim_iso,
            )
            .group_by(Parcela.pago_em)
        ).all()
        d_rows = db.execute(
            select(Parcela.pago_em, func.coalesce(func.sum(Parcela.valor_cent), 0))
            .join(Despesa, Despesa.id == Parcela.despesa_id)
            .where(
                Parcela.despesa_id.is_not(None), Parcela.status == StatusParcela.PAGO.value,
                Despesa.status == StatusDespesa.ATIVA.value, Parcela.pago_em >= ini_iso, Parcela.pago_em <= fim_iso,
            )
            .group_by(Parcela.pago_em)
        ).all()

    for data_iso, val in v_rows:
        if data_iso and chave_bucket(data_iso, gran) in vendas_map:
            vendas_map[chave_bucket(data_iso, gran)] += int(val or 0)
    for data_iso, val in d_rows:
        if data_iso and chave_bucket(data_iso, gran) in desp_map:
            desp_map[chave_bucket(data_iso, gran)] += int(val or 0)

    chaves = [c for c, _ in buckets]
    vendas_cent = [vendas_map[c] for c in chaves]
    despesas_cent = [desp_map[c] for c in chaves]
    lucro_cent = [v - d for v, d in zip(vendas_cent, despesas_cent)]
    margem_pct = [round((l / v) * 100.0, 1) if v > 0 else 0.0 for l, v in zip(lucro_cent, vendas_cent)]
    return {
        "granularidade": gran,
        "chaves": chaves,
        "rotulos": [r for _, r in buckets],
        "vendas_cent": vendas_cent,
        "despesas_cent": despesas_cent,
        "lucro_cent": lucro_cent,
        "margem_pct": margem_pct,
    }


def carregar_dashboard(
    db: Session,
    *,
    preset: str = "mes_atual",
    inicio: date | str | None = None,
    fim: date | str | None = None,
    regime: str = "competencia",
    aba: str = "vendas",
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Orquestra os dados completos da página ou parcial do Dashboard."""
    preset_norm = normalizar_preset(preset)
    regime_norm = normalizar_regime(regime)
    aba_norm = normalizar_aba(aba)
    d_ini, d_fim, prev_ini, prev_fim = resolver_periodo(
        preset_norm, inicio, fim, data_ref=data_ref, db=db
    )
    kpis = kpis_gerais(db, d_ini, d_fim, prev_ini, prev_fim, regime_norm, data_ref=data_ref)
    serie = serie_temporal(db, d_ini, d_fim, regime_norm)

    if aba_norm == "despesas":
        dados_aba = aba_despesas(db, d_ini, d_fim, prev_ini, prev_fim, data_ref=data_ref)
    elif aba_norm == "resultado":
        dados_aba = aba_resultado(db, d_ini, d_fim, regime_norm)
    elif aba_norm == "estoque":
        from app.services._dashboard_estoque import aba_estoque

        dados_aba = aba_estoque(db)
    else:
        dados_aba = aba_vendas(db, d_ini, d_fim, prev_ini, prev_fim)

    return {
        "periodo": meta_periodo(preset_norm, d_ini, d_fim, prev_ini, prev_fim),
        "preset": preset_norm,
        "regime": regime_norm,
        "aba": aba_norm,
        "presets_opcoes": PRESETS_PERIODO,
        "regimes_opcoes": REGIMES,
        "abas_opcoes": ABAS_DASHBOARD,
        "kpis": kpis,
        "serie": serie,
        "dados_aba": dados_aba,
        "graficos": montar_dados_graficos(serie, dados_aba, aba_norm, regime_norm),
    }
