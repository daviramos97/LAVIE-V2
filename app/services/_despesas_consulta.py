"""Consultas filtradas, paginação, linha e detalhe de Despesas (PROJETO §8.5)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.enums import StatusDespesa, StatusPagamento, TipoDespesa
from app.erros import NaoEncontradoError
from app.models import (
    CartaoCredito,
    CategoriaDespesa,
    ContaBancaria,
    CustoFixo,
    Despesa,
    FechamentoComissao,
    Fornecedor,
    Vendedor,
    vw_situacao_despesa,
)
from app.services._despesas_modelos import DespesasFiltro, ResumoDespesas
from app.services.parcelas import status_pagamento_exibicao
from app.util.datas import hoje
from app.util.texto import normalizar


def _parse_int_opcional(valor: Any) -> int | None:
    if valor is None or str(valor).strip() == "":
        return None
    try:
        num = int(str(valor).strip())
        return num if num > 0 else None
    except ValueError:
        return None


def normalizar_filtros_despesas(filtros: DespesasFiltro | dict[str, Any] | None) -> DespesasFiltro:
    """Aceita DespesasFiltro, dict ou None e devolve DespesasFiltro normalizado."""
    if isinstance(filtros, DespesasFiltro):
        return filtros
    if not filtros:
        return DespesasFiltro()

    return DespesasFiltro(
        busca=str(filtros.get("busca") or filtros.get("q") or "").strip(),
        inicio=str(filtros.get("inicio") or "").strip(),
        fim=str(filtros.get("fim") or "").strip(),
        status_pagamento=str(filtros.get("status_pagamento") or "TODOS").strip().upper() or "TODOS",
        categoria_id=_parse_int_opcional(filtros.get("categoria_id")),
        tipo=str(filtros.get("tipo") or "TODOS").strip().upper() or "TODOS",
        fornecedor_id=_parse_int_opcional(filtros.get("fornecedor_id")),
        cartao_id=_parse_int_opcional(filtros.get("cartao_id")),
    )


def _aplicar_filtros(stmt: Any, f: DespesasFiltro, hoje_iso: str) -> Any:
    norm_q = normalizar(f.busca)
    if norm_q:
        padrao = f"%{norm_q}%"
        stmt = stmt.where(
            or_(
                func.norm(func.coalesce(Fornecedor.nome, "")).like(padrao),
                func.norm(func.coalesce(Vendedor.nome, "")).like(padrao),
                func.norm(func.coalesce(Despesa.descricao, "")).like(padrao),
                func.norm(func.coalesce(CategoriaDespesa.nome, "")).like(padrao),
            )
        )

    inicio = f.inicio.strip()[:10]
    if inicio:
        stmt = stmt.where(Despesa.data_compra >= inicio)

    fim = f.fim.strip()[:10]
    if fim:
        stmt = stmt.where(Despesa.data_compra <= fim)

    st = (f.status_pagamento or "TODOS").strip().upper()
    if st == StatusPagamento.ATRASADO.value:
        stmt = stmt.where(
            vw_situacao_despesa.c.status_pagamento.in_(("PENDENTE", "PARCIAL")),
            vw_situacao_despesa.c.proximo_vencimento.is_not(None),
            vw_situacao_despesa.c.proximo_vencimento < hoje_iso,
        )
    elif st in (
        StatusPagamento.PENDENTE.value,
        StatusPagamento.PARCIAL.value,
        StatusPagamento.PAGO.value,
        StatusPagamento.CANCELADO.value,
    ):
        stmt = stmt.where(vw_situacao_despesa.c.status_pagamento == st)

    if f.categoria_id is not None:
        stmt = stmt.where(Despesa.categoria_id == f.categoria_id)

    tipo = (f.tipo or "TODOS").strip().upper()
    if tipo in {t.value for t in TipoDespesa}:
        stmt = stmt.where(Despesa.tipo == tipo)

    if f.fornecedor_id is not None:
        stmt = stmt.where(Despesa.fornecedor_id == f.fornecedor_id)

    if f.cartao_id is not None:
        stmt = stmt.where(Despesa.cartao_id == f.cartao_id)

    return stmt


def _select_base_linha() -> Any:
    return (
        select(
            Despesa,
            Fornecedor.nome.label("fornecedor_nome"),
            Vendedor.nome.label("vendedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
            ContaBancaria.nome.label("conta_nome"),
            CartaoCredito.nome.label("cartao_nome"),
            vw_situacao_despesa.c.qtd_parcelas,
            vw_situacao_despesa.c.qtd_pagas,
            vw_situacao_despesa.c.pago_cent,
            vw_situacao_despesa.c.aberto_cent,
            vw_situacao_despesa.c.proximo_vencimento,
            vw_situacao_despesa.c.status_pagamento,
        )
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(ContaBancaria, ContaBancaria.id == Despesa.conta_id)
        .outerjoin(CartaoCredito, CartaoCredito.id == Despesa.cartao_id)
        .outerjoin(vw_situacao_despesa, vw_situacao_despesa.c.despesa_id == Despesa.id)
    )


def _montar_item_lista(row: Any, data_ref: date) -> dict[str, Any]:
    desp: Despesa = row.Despesa
    status_base = row.status_pagamento or StatusPagamento.PENDENTE.value
    status_exib = status_pagamento_exibicao(status_base, row.proximo_vencimento, data_ref=data_ref)
    favorecido = row.fornecedor_nome or (f"Comissão · {row.vendedor_nome}" if row.vendedor_nome else "—")
    situacao = {
        "despesa_id": desp.id,
        "qtd_parcelas": int(row.qtd_parcelas or 0),
        "qtd_pagas": int(row.qtd_pagas or 0),
        "pago_cent": int(row.pago_cent or 0),
        "aberto_cent": int(row.aberto_cent or 0),
        "proximo_vencimento": row.proximo_vencimento,
        "status_pagamento": status_base,
        "status_exibicao": status_exib,
    }
    return {
        "despesa": desp,
        "favorecido_nome": favorecido,
        "fornecedor_nome": row.fornecedor_nome,
        "vendedor_nome": row.vendedor_nome,
        "categoria_nome": row.categoria_nome,
        "conta_nome": row.conta_nome,
        "cartao_nome": row.cartao_nome,
        "situacao": situacao,
    }


def listar_despesas(
    db: Session,
    filtros: DespesasFiltro | dict[str, Any] | None = None,
    offset: int = 0,
    limite: int = 50,
    *,
    data_ref: date | None = None,
) -> tuple[list[dict[str, Any]], ResumoDespesas]:
    """Lista despesas filtradas com paginação e resumo consolidado."""
    f = normalizar_filtros_despesas(filtros)
    ref = data_ref or hoje()
    hoje_iso = ref.isoformat()

    stmt_resumo = (
        select(
            Despesa.status,
            Despesa.valor_cent,
            vw_situacao_despesa.c.pago_cent,
            vw_situacao_despesa.c.aberto_cent,
            vw_situacao_despesa.c.status_pagamento,
            vw_situacao_despesa.c.proximo_vencimento,
        )
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(vw_situacao_despesa, vw_situacao_despesa.c.despesa_id == Despesa.id)
    )
    linhas_resumo = db.execute(_aplicar_filtros(stmt_resumo, f, hoje_iso)).all()

    inclui_canceladas = (f.status_pagamento or "").strip().upper() == StatusPagamento.CANCELADO.value
    total_ativas = 0
    total_canceladas = 0
    soma_valor = 0
    soma_pago = 0
    soma_aberto = 0
    soma_atrasado = 0
    qtd_atrasadas = 0
    for lr in linhas_resumo:
        eh_canc = lr.status == StatusDespesa.CANCELADA.value
        if eh_canc:
            total_canceladas += 1
        else:
            total_ativas += 1
        if inclui_canceladas or not eh_canc:
            soma_valor += int(lr.valor_cent or 0)
            soma_pago += int(lr.pago_cent or 0)
            aberto = int(lr.aberto_cent or 0)
            soma_aberto += aberto
            if status_pagamento_exibicao(lr.status_pagamento, lr.proximo_vencimento, data_ref=ref) == "ATRASADO":
                soma_atrasado += aberto
                qtd_atrasadas += 1

    resumo = ResumoDespesas(
        total_despesas=len(linhas_resumo),
        soma_valor_cent=soma_valor,
        soma_pago_cent=soma_pago,
        soma_aberto_cent=soma_aberto,
        soma_atrasado_cent=soma_atrasado,
        qtd_atrasadas=qtd_atrasadas,
        total_ativas=total_ativas,
        total_canceladas=total_canceladas,
        inclui_canceladas=inclui_canceladas,
    )

    stmt_pagina = (
        _aplicar_filtros(_select_base_linha(), f, hoje_iso)
        .order_by(Despesa.data_compra.desc(), Despesa.id.desc())
        .offset(max(0, offset))
        .limit(max(1, limite))
    )
    rows = db.execute(stmt_pagina).all()
    itens = [_montar_item_lista(r, ref) for r in rows]
    return itens, resumo


def obter_linha_despesa(
    db: Session,
    despesa_id: int,
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Carrega dados de uma única linha da tabela de despesas (para OOB swap HTMX)."""
    ref = data_ref or hoje()
    row = db.execute(_select_base_linha().where(Despesa.id == despesa_id)).one_or_none()
    if row is None:
        raise NaoEncontradoError("Despesa não encontrada.")
    return _montar_item_lista(row, ref)


def carregar_despesa_completa(db: Session, despesa_id: int) -> Despesa:
    despesa = db.execute(
        select(Despesa)
        .options(selectinload(Despesa.parcelas))
        .where(Despesa.id == despesa_id)
    ).scalar_one_or_none()
    if despesa is None:
        raise NaoEncontradoError("Despesa não encontrada.")
    return despesa


def obter_despesa_detalhada(
    db: Session,
    despesa_id: int,
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Carrega despesa completa com parcelas, relações, fechamento (se comissão) e situação."""
    ref = data_ref or hoje()
    despesa = carregar_despesa_completa(db, despesa_id)
    fornecedor = db.get(Fornecedor, despesa.fornecedor_id) if despesa.fornecedor_id else None
    vendedor = db.get(Vendedor, despesa.vendedor_id) if despesa.vendedor_id else None
    categoria = db.get(CategoriaDespesa, despesa.categoria_id) if despesa.categoria_id else None
    conta = db.get(ContaBancaria, despesa.conta_id) if despesa.conta_id else None
    cartao = db.get(CartaoCredito, despesa.cartao_id) if despesa.cartao_id else None
    custo_fixo = db.get(CustoFixo, despesa.custo_fixo_id) if despesa.custo_fixo_id else None
    fechamento = (
        db.execute(
            select(FechamentoComissao).where(FechamentoComissao.despesa_id == despesa.id)
        ).scalar_one_or_none()
        if despesa.tipo == TipoDespesa.COMISSAO.value
        else None
    )

    parcelas = sorted(despesa.parcelas, key=lambda p: p.numero)
    conta_ids = {p.conta_id for p in parcelas if p.conta_id is not None}
    contas_por_id = (
        {c.id: c for c in db.execute(select(ContaBancaria).where(ContaBancaria.id.in_(conta_ids))).scalars()}
        if conta_ids else {}
    )
    contas_ativas = list(
        db.execute(
            select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))
        ).scalars()
    )

    sit_row = db.execute(
        select(vw_situacao_despesa).where(vw_situacao_despesa.c.despesa_id == despesa.id)
    ).mappings().one_or_none()
    eh_canc = despesa.status == StatusDespesa.CANCELADA.value
    situacao = dict(sit_row) if sit_row else {
        "despesa_id": despesa.id,
        "qtd_parcelas": len(parcelas),
        "qtd_pagas": 0,
        "pago_cent": 0,
        "aberto_cent": 0 if eh_canc else despesa.valor_cent,
        "proximo_vencimento": None,
        "status_pagamento": StatusPagamento.CANCELADO.value if eh_canc else StatusPagamento.PENDENTE.value,
    }
    situacao["status_exibicao"] = status_pagamento_exibicao(
        situacao["status_pagamento"], situacao.get("proximo_vencimento"), data_ref=ref
    )

    favorecido = (
        fornecedor.nome
        if fornecedor
        else (f"Comissão · {vendedor.nome}" if vendedor else "—")
    )
    return {
        "despesa": despesa,
        "favorecido_nome": favorecido,
        "fornecedor": fornecedor,
        "vendedor": vendedor,
        "categoria": categoria,
        "conta": conta,
        "cartao": cartao,
        "custo_fixo": custo_fixo,
        "fechamento_comissao": fechamento,
        "parcelas": parcelas,
        "contas_por_id": contas_por_id,
        "contas_ativas": contas_ativas,
        "situacao": situacao,
    }
