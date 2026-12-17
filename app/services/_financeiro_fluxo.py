"""Fluxo de Caixa Realizado (por pago_em) e Previsto (por vencimento) (PROJETO §8.9)."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, StatusVenda
from app.models import (
    CategoriaDespesa,
    Cliente,
    ContaBancaria,
    Despesa,
    Fornecedor,
    Parcela,
    Venda,
    Vendedor,
)
from app.services._financeiro_modelos import normalizar_data_opcional
from app.services.parcelas import montar_descricao_parcela
from app.util.datas import hoje, ultimo_dia_do_mes


def _query_movimentos_parcelas(status: str) -> Any:
    return (
        select(
            Parcela,
            Venda.numero.label("venda_numero"),
            Cliente.nome.label("cliente_cadastrado"),
            Venda.cliente_nome_avulso.label("cliente_avulso"),
            Despesa.id.label("despesa_id"),
            Despesa.descricao.label("despesa_descricao"),
            Despesa.conta_id.label("despesa_conta_id"),
            Fornecedor.nome.label("fornecedor_nome"),
            Vendedor.nome.label("vendedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
            ContaBancaria.nome.label("conta_nome"),
            ContaBancaria.saldo_inicial_em.label("conta_saldo_inicial_em"),
        )
        .outerjoin(Venda, Venda.id == Parcela.venda_id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .outerjoin(Despesa, Despesa.id == Parcela.despesa_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(ContaBancaria, ContaBancaria.id == Parcela.conta_id)
        .where(
            Parcela.status == status,
            or_(Parcela.venda_id.is_(None), Venda.status != StatusVenda.CANCELADA.value),
            or_(Parcela.despesa_id.is_(None), Despesa.status != StatusDespesa.CANCELADA.value),
        )
    )


def _montar_item_fluxo(r: Any, *, campo_data: str) -> dict[str, Any]:
    p: Parcela = r[0]
    eh_entrada = p.venda_id is not None
    if eh_entrada:
        cliente = (r.cliente_cadastrado or r.cliente_avulso or "").strip() or "Balcão / Avulso"
        desc = montar_descricao_parcela(
            numero_parcela=p.numero,
            total_parcelas=p.total_parcelas,
            numero_pedido=r.venda_numero,
            cliente_nome=cliente,
        )
        contraparte = cliente
    else:
        contraparte = (r.fornecedor_nome or r.vendedor_nome or "—").strip()
        desc = montar_descricao_parcela(
            numero_parcela=p.numero,
            total_parcelas=p.total_parcelas,
            fornecedor_nome=contraparte,
            categoria_nome=r.categoria_nome,
            descricao=r.despesa_descricao,
        )

    valor_assinado = p.valor_cent if eh_entrada else -p.valor_cent
    return {
        "parcela_id": p.id,
        "venda_id": p.venda_id,
        "despesa_id": p.despesa_id,
        "tipo": "ENTRADA" if eh_entrada else "SAIDA",
        "data": p.pago_em if campo_data == "pago_em" else p.vencimento,
        "vencimento": p.vencimento,
        "pago_em": p.pago_em,
        "descricao": desc,
        "contraparte": contraparte,
        "forma_pagamento": p.forma_pagamento,
        "conta_id": p.conta_id,
        "conta_nome": r.conta_nome or "Sem conta",
        "valor_cent": p.valor_cent,
        "valor_assinado_cent": valor_assinado,
        "saldo_acumulado_cent": 0,
    }


def _agrupar_diario(itens: list[dict[str, Any]], saldo_base: int) -> list[dict[str, Any]]:
    por_dia: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for it in itens:
        dia = it["data"] or ""
        bloco = por_dia.get(dia)
        if bloco is None:
            bloco = {
                "data": dia,
                "entradas_cent": 0,
                "saidas_cent": 0,
                "saldo_dia_cent": 0,
                "saldo_acumulado_cent": saldo_base,
                "qtd": 0,
            }
            por_dia[dia] = bloco
        if it["tipo"] == "ENTRADA":
            bloco["entradas_cent"] += it["valor_cent"]
        else:
            bloco["saidas_cent"] += it["valor_cent"]
        bloco["saldo_dia_cent"] = bloco["entradas_cent"] - bloco["saidas_cent"]
        bloco["saldo_acumulado_cent"] = it["saldo_acumulado_cent"]
        bloco["qtd"] += 1
    return list(por_dia.values())


def _calcular_saldo_anterior_realizado(
    db: Session,
    inicio_iso: str,
    conta_id: int | None,
) -> int:
    contas_stmt = select(ContaBancaria)
    if conta_id is not None:
        contas_stmt = contas_stmt.where(ContaBancaria.id == conta_id)
    contas = list(db.execute(contas_stmt).scalars())
    mapa_inicial = {c.id: c.saldo_inicial_em for c in contas}

    saldo = 0
    for c in contas:
        if c.saldo_inicial_em is None or c.saldo_inicial_em <= inicio_iso:
            saldo += c.saldo_inicial_cent

    mov_stmt = select(Parcela.venda_id, Parcela.valor_cent, Parcela.conta_id, Parcela.pago_em).where(
        Parcela.status == StatusParcela.PAGO.value,
        Parcela.pago_em < inicio_iso,
    )
    if conta_id is not None:
        mov_stmt = mov_stmt.where(Parcela.conta_id == conta_id)

    for venda_id, valor_cent, cid, pago_em in db.execute(mov_stmt).all():
        piso = mapa_inicial.get(cid) if cid is not None else None
        if piso and pago_em and pago_em < piso:
            continue
        saldo += valor_cent if venda_id is not None else -valor_cent
    return saldo


def fluxo_de_caixa(
    db: Session,
    inicio: date | str | None = None,
    fim: date | str | None = None,
    conta_id: int | None = None,
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Calcula Fluxo de Caixa Realizado (por pago_em) e Previsto (por vencimento)."""
    ref = data_ref or hoje()
    inicio_padrao = date(ref.year, ref.month, 1).isoformat()
    fim_padrao = date(ref.year, ref.month, ultimo_dia_do_mes(ref.year, ref.month)).isoformat()
    inicio_iso = normalizar_data_opcional(inicio) or inicio_padrao
    fim_iso = normalizar_data_opcional(fim) or fim_padrao

    saldo_anterior = _calcular_saldo_anterior_realizado(db, inicio_iso, conta_id)
    stmt_real = _query_movimentos_parcelas(StatusParcela.PAGO.value).where(
        Parcela.pago_em >= inicio_iso,
        Parcela.pago_em <= fim_iso,
    )
    if conta_id is not None:
        stmt_real = stmt_real.where(Parcela.conta_id == conta_id)
    rows_real = db.execute(stmt_real.order_by(Parcela.pago_em.asc(), Parcela.id.asc())).all()

    itens_real: list[dict[str, Any]] = []
    entradas_real = 0
    saidas_real = 0
    acum_real = saldo_anterior
    for r in rows_real:
        p: Parcela = r[0]
        if conta_id is not None and r.conta_saldo_inicial_em and p.pago_em < r.conta_saldo_inicial_em:
            continue
        item = _montar_item_fluxo(r, campo_data="pago_em")
        if item["tipo"] == "ENTRADA":
            entradas_real += item["valor_cent"]
        else:
            saidas_real += item["valor_cent"]
        acum_real += item["valor_assinado_cent"]
        item["saldo_acumulado_cent"] = acum_real
        itens_real.append(item)

    stmt_prev = _query_movimentos_parcelas(StatusParcela.PENDENTE.value).where(
        Parcela.vencimento >= inicio_iso,
        Parcela.vencimento <= fim_iso,
    )
    if conta_id is not None:
        stmt_prev = stmt_prev.where(
            or_(
                Parcela.conta_id == conta_id,
                and_(Parcela.conta_id.is_(None), Despesa.conta_id == conta_id),
            )
        )
    rows_prev = db.execute(stmt_prev.order_by(Parcela.vencimento.asc(), Parcela.id.asc())).all()

    itens_prev: list[dict[str, Any]] = []
    entradas_prev = 0
    saidas_prev = 0
    acum_prev = 0
    for r in rows_prev:
        item = _montar_item_fluxo(r, campo_data="vencimento")
        if item["tipo"] == "ENTRADA":
            entradas_prev += item["valor_cent"]
        else:
            saidas_prev += item["valor_cent"]
        acum_prev += item["valor_assinado_cent"]
        item["saldo_acumulado_cent"] = acum_prev
        itens_prev.append(item)

    return {
        "inicio": inicio_iso,
        "fim": fim_iso,
        "conta_id": conta_id,
        "realizado": {
            "saldo_anterior_cent": saldo_anterior,
            "entradas_cent": entradas_real,
            "saidas_cent": saidas_real,
            "saldo_periodo_cent": entradas_real - saidas_real,
            "saldo_final_cent": acum_real,
            "itens": itens_real,
            "diario": _agrupar_diario(itens_real, saldo_anterior),
        },
        "previsto": {
            "entradas_cent": entradas_prev,
            "saidas_cent": saidas_prev,
            "saldo_periodo_cent": entradas_prev - saidas_prev,
            "saldo_final_cent": acum_prev,
            "itens": itens_prev,
            "diario": _agrupar_diario(itens_prev, 0),
        },
    }
