"""Consultas da aba Vendas do Dashboard Executivo (PROJETO §8.10)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.enums import Genero, StatusVenda, rotulo
from app.models import Cliente, Produto, Venda, VendaItem, Vendedor
from app.services._dashboard_periodo import dividir_arredondado, variacao_pct
from app.util.texto import normalizar


def _resumo_vendas_periodo(db: Session, d_ini: date, d_fim: date) -> tuple[int, int]:
    row = db.execute(
        select(func.coalesce(func.sum(Venda.total_cent), 0), func.count(Venda.id)).where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.data_venda >= d_ini.isoformat(),
            Venda.data_venda <= f"{d_fim.isoformat()} 23:59:59",
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0)


def _generos_vendas(db: Session, d_ini: date, d_fim: date) -> list[dict[str, Any]]:
    col_gen = func.coalesce(Produto.genero, Genero.NAO_INFORMADO.value)
    rows = db.execute(
        select(
            col_gen.label("genero"),
            func.coalesce(func.sum(VendaItem.quantidade), 0).label("qtd"),
            func.coalesce(func.sum(VendaItem.subtotal_cent), 0).label("receita_cent"),
        )
        .join(Venda, Venda.id == VendaItem.venda_id)
        .outerjoin(Produto, Produto.id == VendaItem.produto_id)
        .where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.data_venda >= d_ini.isoformat(),
            Venda.data_venda <= f"{d_fim.isoformat()} 23:59:59",
        )
        .group_by(col_gen)
    ).all()
    mapa = {r.genero: (int(r.qtd or 0), int(r.receita_cent or 0)) for r in rows}
    total_qtd = sum(q for q, _ in mapa.values())
    return [
        {
            "codigo": g.value,
            "rotulo": rotulo(g),
            "quantidade": mapa.get(g.value, (0, 0))[0],
            "receita_cent": mapa.get(g.value, (0, 0))[1],
            "percentual": round((mapa.get(g.value, (0, 0))[0] / total_qtd) * 100.0, 1) if total_qtd > 0 else 0.0,
        }
        for g in (Genero.FEMININO, Genero.MASCULINO, Genero.UNISSEX, Genero.NAO_INFORMADO)
    ]


def _taxa_recompra(db: Session, d_ini: date, d_fim: date) -> dict[str, Any]:
    """Dos clientes únicos que compraram no período, % com >= 2 compras ativas no histórico."""
    rows = db.execute(
        select(Venda.cliente_id, Venda.cliente_nome_avulso).where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.data_venda >= d_ini.isoformat(),
            Venda.data_venda <= f"{d_fim.isoformat()} 23:59:59",
        )
    ).all()
    ids_per = {cid for cid, _ in rows if cid is not None}
    avulsos_per = {normalizar(nome) for cid, nome in rows if cid is None and normalizar(nome)}

    recorrentes = 0
    if ids_per:
        hist_ids = db.execute(
            select(Venda.cliente_id, func.count(Venda.id))
            .where(Venda.status == StatusVenda.ATIVA.value, Venda.cliente_id.in_(ids_per))
            .group_by(Venda.cliente_id)
        ).all()
        recorrentes += sum(1 for _, qtd in hist_ids if int(qtd or 0) >= 2)
    if avulsos_per:
        hist_av = db.execute(
            select(func.norm(Venda.cliente_nome_avulso), func.count(Venda.id))
            .where(
                Venda.status == StatusVenda.ATIVA.value,
                Venda.cliente_id.is_(None),
                Venda.cliente_nome_avulso.is_not(None),
                func.norm(Venda.cliente_nome_avulso).in_(avulsos_per),
            )
            .group_by(func.norm(Venda.cliente_nome_avulso))
        ).all()
        recorrentes += sum(1 for _, qtd in hist_av if int(qtd or 0) >= 2)

    unicos = len(ids_per) + len(avulsos_per)
    return {
        "clientes_unicos": unicos,
        "clientes_recorrentes": recorrentes,
        "clientes_primeira_compra": max(0, unicos - recorrentes),
        "taxa_recompra_pct": round((recorrentes / unicos) * 100.0, 1) if unicos > 0 else 0.0,
    }


def _top_produtos(db: Session, ini_iso: str, fim_ts: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nome_p = func.coalesce(Produto.nome, VendaItem.produto_nome)
    base = (
        select(
            VendaItem.produto_id,
            func.coalesce(Produto.codigo, "").label("codigo"),
            nome_p.label("nome"),
            func.coalesce(func.sum(VendaItem.quantidade), 0).label("quantidade"),
            func.coalesce(func.sum(VendaItem.subtotal_cent), 0).label("receita_cent"),
        )
        .join(Venda, Venda.id == VendaItem.venda_id)
        .outerjoin(Produto, Produto.id == VendaItem.produto_id)
        .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
        .group_by(VendaItem.produto_id, Produto.codigo, nome_p)
    )
    por_qtd = [
        {"produto_id": r.produto_id, "codigo": r.codigo, "nome": r.nome, "quantidade": int(r.quantidade), "receita_cent": int(r.receita_cent)}
        for r in db.execute(base.order_by(desc("quantidade"), desc("receita_cent")).limit(10)).all()
    ]
    por_rec = [
        {"produto_id": r.produto_id, "codigo": r.codigo, "nome": r.nome, "quantidade": int(r.quantidade), "receita_cent": int(r.receita_cent)}
        for r in db.execute(base.order_by(desc("receita_cent"), desc("quantidade")).limit(10)).all()
    ]
    return por_qtd, por_rec


def _top_vendedores_clientes(db: Session, ini_iso: str, fim_ts: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nome_v = func.coalesce(Vendedor.nome, "Sem vendedor")
    vends = db.execute(
        select(Venda.vendedor_id, nome_v.label("nome"), func.count(Venda.id).label("qtd"), func.coalesce(func.sum(Venda.total_cent), 0).label("total"))
        .outerjoin(Vendedor, Vendedor.id == Venda.vendedor_id)
        .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
        .group_by(Venda.vendedor_id, nome_v)
        .order_by(desc("total"))
        .limit(5)
    ).all()
    nome_c = func.coalesce(Cliente.nome, func.nullif(func.trim(Venda.cliente_nome_avulso), ""), "Balcão / Avulso")
    clis = db.execute(
        select(Venda.cliente_id, nome_c.label("nome"), func.count(Venda.id).label("qtd"), func.coalesce(func.sum(Venda.total_cent), 0).label("total"))
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .where(Venda.status == StatusVenda.ATIVA.value, Venda.data_venda >= ini_iso, Venda.data_venda <= fim_ts)
        .group_by(Venda.cliente_id, nome_c)
        .order_by(desc("total"))
        .limit(5)
    ).all()
    return (
        [{"vendedor_id": r.vendedor_id, "nome": r.nome, "qtd_pedidos": int(r.qtd), "total_cent": int(r.total)} for r in vends],
        [{"cliente_id": r.cliente_id, "nome": r.nome, "qtd_pedidos": int(r.qtd), "total_cent": int(r.total)} for r in clis],
    )


def aba_vendas(db: Session, d_ini: date, d_fim: date, prev_ini: date, prev_fim: date) -> dict[str, Any]:
    """Indicadores, distribuições e rankings da aba Vendas."""
    fat_at, ped_at = _resumo_vendas_periodo(db, d_ini, d_fim)
    fat_pr, ped_pr = _resumo_vendas_periodo(db, prev_ini, prev_fim)
    ticket_at, ticket_pr = dividir_arredondado(fat_at, ped_at), dividir_arredondado(fat_pr, ped_pr)
    ini_iso, fim_ts = d_ini.isoformat(), f"{d_fim.isoformat()} 23:59:59"
    top_qtd, top_rec = _top_produtos(db, ini_iso, fim_ts)
    top_vends, top_clis = _top_vendedores_clientes(db, ini_iso, fim_ts)
    return {
        "faturamento_cent": fat_at,
        "faturamento_var_pct": variacao_pct(fat_at, fat_pr),
        "total_pedidos": ped_at,
        "total_pedidos_var_pct": variacao_pct(ped_at, ped_pr),
        "ticket_medio_cent": ticket_at,
        "ticket_medio_var_pct": variacao_pct(ticket_at, ticket_pr),
        "generos": _generos_vendas(db, d_ini, d_fim),
        "recompra": _taxa_recompra(db, d_ini, d_fim),
        "top_produtos_qtd": top_qtd,
        "top_produtos_receita": top_rec,
        "top_vendedores": top_vends,
        "top_clientes": top_clis,
    }
