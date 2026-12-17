"""Consultas da aba Despesas do Dashboard Executivo (PROJETO §8.10)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, TipoDespesa
from app.models import (
    CategoriaDespesa,
    Despesa,
    Fornecedor,
    Parcela,
    Vendedor,
    vw_situacao_despesa,
)
from app.services._dashboard_periodo import variacao_pct
from app.services.parcelas import montar_descricao_parcela, status_pagamento_exibicao
from app.util.datas import hoje


def _resumo_despesas_periodo(db: Session, d_ini: date, d_fim: date) -> tuple[int, int, int, int]:
    row = db.execute(
        select(
            func.coalesce(func.sum(Despesa.valor_cent), 0),
            func.coalesce(func.sum(vw_situacao_despesa.c.pago_cent), 0),
            func.coalesce(func.sum(vw_situacao_despesa.c.aberto_cent), 0),
            func.count(Despesa.id),
        )
        .outerjoin(vw_situacao_despesa, vw_situacao_despesa.c.despesa_id == Despesa.id)
        .where(
            Despesa.status == StatusDespesa.ATIVA.value,
            Despesa.data_compra >= d_ini.isoformat(),
            Despesa.data_compra <= d_fim.isoformat(),
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0), int(row[3] or 0)


def _rankings_despesas(db: Session, d_ini: date, d_fim: date, total_cent: int) -> dict[str, list[dict[str, Any]]]:
    ini_iso, fim_iso = d_ini.isoformat(), d_fim.isoformat()
    forn = db.execute(
        select(Fornecedor.id, Fornecedor.nome, func.count(Despesa.id).label("qtd"), func.coalesce(func.sum(Despesa.valor_cent), 0).label("total"))
        .join(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .where(
            Despesa.status == StatusDespesa.ATIVA.value,
            Despesa.data_compra >= ini_iso,
            Despesa.data_compra <= fim_iso,
            Despesa.tipo != TipoDespesa.COMISSAO.value,
        )
        .group_by(Fornecedor.id, Fornecedor.nome)
        .order_by(desc("total"), Fornecedor.nome.asc())
        .limit(5)
    ).all()
    nome_cat = func.coalesce(CategoriaDespesa.nome, "Sem categoria")
    cats = db.execute(
        select(Despesa.categoria_id, nome_cat.label("nome"), func.count(Despesa.id).label("qtd"), func.coalesce(func.sum(Despesa.valor_cent), 0).label("total"))
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .where(
            Despesa.status == StatusDespesa.ATIVA.value,
            Despesa.data_compra >= ini_iso,
            Despesa.data_compra <= fim_iso,
        )
        .group_by(Despesa.categoria_id, nome_cat)
        .order_by(desc("total"))
    ).all()
    nome_com = func.coalesce(Vendedor.nome, Fornecedor.nome, "Sem vendedor")
    coms = db.execute(
        select(Despesa.vendedor_id, nome_com.label("nome"), func.count(Despesa.id).label("qtd"), func.coalesce(func.sum(Despesa.valor_cent), 0).label("total"))
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .where(
            Despesa.status == StatusDespesa.ATIVA.value,
            Despesa.data_compra >= ini_iso,
            Despesa.data_compra <= fim_iso,
            Despesa.tipo == TipoDespesa.COMISSAO.value,
        )
        .group_by(Despesa.vendedor_id, nome_com)
        .order_by(desc("total"))
        .limit(5)
    ).all()
    return {
        "top_fornecedores": [{"fornecedor_id": r.id, "nome": r.nome, "qtd": int(r.qtd), "total_cent": int(r.total)} for r in forn],
        "por_categoria": [
            {
                "categoria_id": r.categoria_id,
                "nome": r.nome,
                "qtd": int(r.qtd),
                "total_cent": int(r.total),
                "percentual": round((int(r.total) / total_cent) * 100.0, 1) if total_cent > 0 else 0.0,
            }
            for r in cats
        ],
        "top_comissoes": [{"vendedor_id": r.vendedor_id, "nome": r.nome, "qtd": int(r.qtd), "total_cent": int(r.total)} for r in coms],
    }


def _ultimas_despesas(db: Session, ref: date) -> list[dict[str, Any]]:
    rows = db.execute(
        select(
            Despesa.id, Despesa.data_compra, Despesa.tipo, Despesa.descricao, Despesa.valor_cent,
            Fornecedor.nome.label("forn"), Vendedor.nome.label("vend"), CategoriaDespesa.nome.label("cat"),
            vw_situacao_despesa.c.status_pagamento, vw_situacao_despesa.c.proximo_vencimento,
        )
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(vw_situacao_despesa, vw_situacao_despesa.c.despesa_id == Despesa.id)
        .where(Despesa.status == StatusDespesa.ATIVA.value)
        .order_by(Despesa.data_compra.desc(), Despesa.id.desc())
        .limit(8)
    ).all()
    return [
        {
            "id": r.id,
            "data_compra": r.data_compra,
            "favorecido": r.forn or (f"Comissão · {r.vend}" if r.vend else "—"),
            "categoria": r.cat or "Sem categoria",
            "tipo": r.tipo,
            "descricao": r.descricao or "",
            "valor_cent": int(r.valor_cent or 0),
            "status_exibicao": status_pagamento_exibicao(r.status_pagamento or "PENDENTE", r.proximo_vencimento, data_ref=ref),
        }
        for r in rows
    ]


def _proximos_vencimentos(db: Session, ref: date) -> list[dict[str, Any]]:
    hoje_iso = ref.isoformat()
    rows = db.execute(
        select(
            Parcela.id, Parcela.despesa_id, Parcela.numero, Parcela.total_parcelas, Parcela.valor_cent, Parcela.vencimento,
            Despesa.descricao, Fornecedor.nome.label("forn"), Vendedor.nome.label("vend"), CategoriaDespesa.nome.label("cat"),
        )
        .join(Despesa, Despesa.id == Parcela.despesa_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .where(
            Parcela.despesa_id.is_not(None),
            Parcela.status == StatusParcela.PENDENTE.value,
            Despesa.status == StatusDespesa.ATIVA.value,
        )
        .order_by(Parcela.vencimento.asc(), Parcela.id.asc())
        .limit(8)
    ).all()
    saida: list[dict[str, Any]] = []
    for r in rows:
        fav = (r.forn or r.vend or "—").strip()
        atrasada = r.vencimento < hoje_iso
        saida.append(
            {
                "parcela_id": r.id,
                "despesa_id": r.despesa_id,
                "vencimento": r.vencimento,
                "favorecido": fav,
                "descricao": montar_descricao_parcela(
                    numero_parcela=r.numero, total_parcelas=r.total_parcelas,
                    fornecedor_nome=fav, categoria_nome=r.cat, descricao=r.descricao,
                ),
                "valor_cent": int(r.valor_cent or 0),
                "atrasada": atrasada,
                "dias_atraso": (ref - date.fromisoformat(r.vencimento[:10])).days if atrasada else 0,
            }
        )
    return saida


def aba_despesas(
    db: Session, d_ini: date, d_fim: date, prev_ini: date, prev_fim: date, *, data_ref: date | None = None
) -> dict[str, Any]:
    """Indicadores, rankings, últimas lançadas e próximos vencimentos da aba Despesas."""
    ref = data_ref or hoje()
    total_at, pagas_at, pend_at, qtd_at = _resumo_despesas_periodo(db, d_ini, d_fim)
    total_pr, pagas_pr, pend_pr, _ = _resumo_despesas_periodo(db, prev_ini, prev_fim)
    return {
        "total_cent": total_at,
        "total_var_pct": variacao_pct(total_at, total_pr),
        "pagas_cent": pagas_at,
        "pagas_var_pct": variacao_pct(pagas_at, pagas_pr),
        "pendentes_cent": pend_at,
        "pendentes_var_pct": variacao_pct(pend_at, pend_pr),
        "qtd_despesas": qtd_at,
        "ultimas_despesas": _ultimas_despesas(db, ref),
        "proximos_vencimentos": _proximos_vencimentos(db, ref),
        **_rankings_despesas(db, d_ini, d_fim, total_at),
    }
