"""Consultas de Contas a Receber e Contas a Pagar diretamente sobre `parcelas`."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, StatusVenda
from app.models import (
    CartaoCredito,
    CategoriaDespesa,
    Cliente,
    ContaBancaria,
    Despesa,
    Fornecedor,
    Parcela,
    Venda,
    Vendedor,
)
from app.services._financeiro_modelos import (
    ParcelasFinanceiroFiltro,
    ResumoParcelas,
    aplicar_filtro_status_parcela,
    aplicar_periodo_parcela,
    calcular_resumo_parcelas,
    normalizar_filtro_parcelas,
    status_parcela_exibicao,
)
from app.services._validacao import LIMITE_PADRAO
from app.services.parcelas import montar_descricao_parcela
from app.util.datas import hoje

_RE_NUMERO_PEDIDO = re.compile(r"^(?:ped[- ]?)?0*(\d+)$", re.IGNORECASE)


def contas_a_receber(
    db: Session,
    filtros: ParcelasFinanceiroFiltro | dict[str, Any] | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
    *,
    data_ref: date | None = None,
) -> tuple[list[dict[str, Any]], int, ResumoParcelas]:
    """Lista parcelas de vendas (contas a receber), sempre excluindo CANCELADO."""
    f = normalizar_filtro_parcelas(filtros)
    ref = data_ref or hoje()
    hoje_iso = ref.isoformat()
    limite_7_iso = (ref + timedelta(days=7)).isoformat()

    base = (
        select(
            Parcela,
            Venda.id.label("venda_id"),
            Venda.numero.label("venda_numero"),
            Venda.data_venda.label("data_venda"),
            Cliente.nome.label("cliente_cadastrado"),
            Venda.cliente_nome_avulso.label("cliente_avulso"),
            Vendedor.nome.label("vendedor_nome"),
            ContaBancaria.nome.label("conta_nome"),
        )
        .join(Venda, Venda.id == Parcela.venda_id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .outerjoin(Vendedor, Vendedor.id == Venda.vendedor_id)
        .outerjoin(ContaBancaria, ContaBancaria.id == Parcela.conta_id)
        .where(
            Parcela.venda_id.is_not(None),
            Parcela.status != StatusParcela.CANCELADO.value,
            Venda.status != StatusVenda.CANCELADA.value,
        )
    )

    if f.busca:
        termo_like = func.norm(f.busca)
        conds = [
            func.norm(func.coalesce(Cliente.nome, "")).like("%" + termo_like + "%"),
            func.norm(func.coalesce(Venda.cliente_nome_avulso, "")).like("%" + termo_like + "%"),
            func.norm(func.coalesce(Vendedor.nome, "")).like("%" + termo_like + "%"),
            func.norm(func.coalesce(Venda.observacoes, "")).like("%" + termo_like + "%"),
        ]
        m = _RE_NUMERO_PEDIDO.match(f.busca)
        if m:
            conds.append(Venda.numero == int(m.group(1)))
        base = base.where(or_(*conds))

    if f.conta_id is not None:
        base = base.where(Parcela.conta_id == f.conta_id)

    resumo = calcular_resumo_parcelas(
        db,
        base.with_only_columns(Parcela.id, Parcela.status, Parcela.vencimento, Parcela.valor_cent),
        f.inicio,
        f.fim,
        hoje_iso,
        limite_7_iso,
    )

    filtrada = aplicar_filtro_status_parcela(
        aplicar_periodo_parcela(base, f.inicio, f.fim), f.status, hoje_iso
    )
    total = int(db.execute(select(func.count()).select_from(filtrada.subquery())).scalar_one())

    ordenacao = (
        (Parcela.pago_em.desc(), Parcela.id.desc())
        if f.status == "PAGAS"
        else (Parcela.vencimento.asc(), Parcela.id.asc())
    )
    rows = db.execute(filtrada.order_by(*ordenacao).offset(offset).limit(limite)).all()

    itens: list[dict[str, Any]] = []
    for r in rows:
        p: Parcela = r[0]
        cliente_nome = (r.cliente_cadastrado or r.cliente_avulso or "").strip() or "Balcão / Avulso"
        atrasada = p.status == StatusParcela.PENDENTE.value and p.vencimento < hoje_iso
        vence_7 = p.status == StatusParcela.PENDENTE.value and hoje_iso <= p.vencimento <= limite_7_iso
        itens.append(
            {
                "parcela": p,
                "id": p.id,
                "origem": "VENDA",
                "venda_id": r.venda_id,
                "venda_numero": r.venda_numero,
                "cliente_nome": cliente_nome,
                "vendedor_nome": r.vendedor_nome,
                "contraparte": cliente_nome,
                "descricao": montar_descricao_parcela(
                    numero_parcela=p.numero,
                    total_parcelas=p.total_parcelas,
                    numero_pedido=r.venda_numero,
                    cliente_nome=cliente_nome,
                ),
                "numero": p.numero,
                "total_parcelas": p.total_parcelas,
                "valor_cent": p.valor_cent,
                "vencimento": p.vencimento,
                "forma_pagamento": p.forma_pagamento,
                "status": p.status,
                "status_exibicao": status_parcela_exibicao(p.status, p.vencimento, hoje_iso),
                "pago_em": p.pago_em,
                "conta_id": p.conta_id,
                "conta_nome": r.conta_nome,
                "conta_sugerida_id": p.conta_id,
                "atrasada": atrasada,
                "vence_7_dias": vence_7,
            }
        )

    return itens, total, resumo


def contas_a_pagar(
    db: Session,
    filtros: ParcelasFinanceiroFiltro | dict[str, Any] | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
    *,
    data_ref: date | None = None,
) -> tuple[list[dict[str, Any]], int, ResumoParcelas]:
    """Lista parcelas de despesas (contas a pagar), sempre excluindo CANCELADO."""
    f = normalizar_filtro_parcelas(filtros)
    ref = data_ref or hoje()
    hoje_iso = ref.isoformat()
    limite_7_iso = (ref + timedelta(days=7)).isoformat()

    base = (
        select(
            Parcela,
            Despesa.id.label("despesa_id"),
            Despesa.tipo.label("despesa_tipo"),
            Despesa.descricao.label("despesa_descricao"),
            Despesa.conta_id.label("despesa_conta_id"),
            Despesa.cartao_id.label("cartao_id"),
            Fornecedor.nome.label("fornecedor_nome"),
            Vendedor.nome.label("vendedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
            ContaBancaria.nome.label("conta_nome"),
            CartaoCredito.nome.label("cartao_nome"),
            CartaoCredito.conta_pagamento_id.label("cartao_conta_id"),
        )
        .join(Despesa, Despesa.id == Parcela.despesa_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(ContaBancaria, ContaBancaria.id == Parcela.conta_id)
        .outerjoin(CartaoCredito, CartaoCredito.id == Despesa.cartao_id)
        .where(
            Parcela.despesa_id.is_not(None),
            Parcela.status != StatusParcela.CANCELADO.value,
            Despesa.status != StatusDespesa.CANCELADA.value,
        )
    )

    if f.busca:
        termo_like = func.norm(f.busca)
        base = base.where(
            or_(
                func.norm(func.coalesce(Fornecedor.nome, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Vendedor.nome, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Despesa.descricao, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(CategoriaDespesa.nome, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(CartaoCredito.nome, "")).like("%" + termo_like + "%"),
            )
        )

    if f.conta_id is not None:
        base = base.where(
            or_(
                Parcela.conta_id == f.conta_id,
                and_(Parcela.conta_id.is_(None), Despesa.conta_id == f.conta_id),
            )
        )
    if f.cartao_id is not None:
        base = base.where(Despesa.cartao_id == f.cartao_id)

    resumo = calcular_resumo_parcelas(
        db,
        base.with_only_columns(Parcela.id, Parcela.status, Parcela.vencimento, Parcela.valor_cent),
        f.inicio,
        f.fim,
        hoje_iso,
        limite_7_iso,
    )

    filtrada = aplicar_filtro_status_parcela(
        aplicar_periodo_parcela(base, f.inicio, f.fim), f.status, hoje_iso
    )
    total = int(db.execute(select(func.count()).select_from(filtrada.subquery())).scalar_one())

    ordenacao = (
        (Parcela.pago_em.desc(), Parcela.id.desc())
        if f.status == "PAGAS"
        else (Parcela.vencimento.asc(), Parcela.id.asc())
    )
    rows = db.execute(filtrada.order_by(*ordenacao).offset(offset).limit(limite)).all()

    itens: list[dict[str, Any]] = []
    for r in rows:
        p: Parcela = r[0]
        contraparte = (r.fornecedor_nome or r.vendedor_nome or "—").strip()
        atrasada = p.status == StatusParcela.PENDENTE.value and p.vencimento < hoje_iso
        vence_7 = p.status == StatusParcela.PENDENTE.value and hoje_iso <= p.vencimento <= limite_7_iso
        conta_sugerida = p.conta_id or r.cartao_conta_id or r.despesa_conta_id
        itens.append(
            {
                "parcela": p,
                "id": p.id,
                "origem": "DESPESA",
                "despesa_id": r.despesa_id,
                "despesa_tipo": r.despesa_tipo,
                "despesa_descricao": r.despesa_descricao,
                "fornecedor_nome": r.fornecedor_nome,
                "vendedor_nome": r.vendedor_nome,
                "categoria_nome": r.categoria_nome,
                "cartao_id": r.cartao_id,
                "cartao_nome": r.cartao_nome,
                "contraparte": contraparte,
                "descricao": montar_descricao_parcela(
                    numero_parcela=p.numero,
                    total_parcelas=p.total_parcelas,
                    fornecedor_nome=contraparte,
                    categoria_nome=r.categoria_nome,
                    descricao=r.despesa_descricao,
                ),
                "numero": p.numero,
                "total_parcelas": p.total_parcelas,
                "valor_cent": p.valor_cent,
                "vencimento": p.vencimento,
                "forma_pagamento": p.forma_pagamento,
                "status": p.status,
                "status_exibicao": status_parcela_exibicao(p.status, p.vencimento, hoje_iso),
                "pago_em": p.pago_em,
                "conta_id": p.conta_id,
                "conta_nome": r.conta_nome,
                "conta_sugerida_id": conta_sugerida,
                "atrasada": atrasada,
                "vence_7_dias": vence_7,
            }
        )

    return itens, total, resumo
