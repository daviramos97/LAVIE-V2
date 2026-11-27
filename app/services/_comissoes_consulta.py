"""Consultas auxiliares do módulo de Comissões (PROJETO §8.8)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import StatusPagamento, StatusParcela, StatusVenda
from app.models import (
    Cliente,
    FechamentoComissao,
    Parcela,
    Venda,
    Vendedor,
    vw_situacao_despesa,
    vw_situacao_venda,
)
from app.services._financeiro_modelos import rotulo_competencia
from app.services.parcelas import status_pagamento_exibicao
from app.util.datas import ultimo_dia_do_mes
from app.util.dinheiro import aplicar_percentual


def ultimo_dia_competencia_iso(comp: str) -> str:
    ano_s, mes_s = comp.split("-")
    ano, mes = int(ano_s), int(mes_s)
    dia = ultimo_dia_do_mes(ano, mes)
    return f"{ano:04d}-{mes:02d}-{dia:02d}"


def _subquery_data_quitacao() -> Any:
    return (
        select(
            Parcela.venda_id.label("venda_id"),
            func.max(Parcela.pago_em).label("data_quitacao"),
        )
        .where(
            Parcela.venda_id.is_not(None),
            Parcela.status == StatusParcela.PAGO.value,
        )
        .group_by(Parcela.venda_id)
        .subquery()
    )


def consultar_elegiveis(
    db: Session,
    *,
    data_limite: str,
    vendedor_id: int | None = None,
) -> list[dict[str, Any]]:
    """Retorna vendas ATIVA sem fechamento, totalmente PAGO e quitadas até data_limite."""
    sub_quit = _subquery_data_quitacao()
    stmt = (
        select(
            Venda,
            sub_quit.c.data_quitacao.label("data_quitacao"),
            Cliente.nome.label("cliente_cadastrado"),
        )
        .join(vw_situacao_venda, vw_situacao_venda.c.venda_id == Venda.id)
        .join(sub_quit, sub_quit.c.venda_id == Venda.id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.vendedor_id.is_not(None),
            Venda.fechamento_comissao_id.is_(None),
            vw_situacao_venda.c.status_pagamento == StatusPagamento.PAGO.value,
            sub_quit.c.data_quitacao.is_not(None),
            sub_quit.c.data_quitacao <= data_limite,
        )
        .order_by(sub_quit.c.data_quitacao.asc(), Venda.numero.asc())
    )
    if vendedor_id is not None:
        stmt = stmt.where(Venda.vendedor_id == vendedor_id)

    itens: list[dict[str, Any]] = []
    for venda, data_quitacao, cliente_cad in db.execute(stmt).all():
        base_cent = venda.subtotal_cent - venda.desconto_cent
        comissao_cent = aplicar_percentual(base_cent, venda.percentual_comissao)
        cliente_nome = (cliente_cad or venda.cliente_nome_avulso or "").strip() or "Balcão / Avulso"
        itens.append(
            {
                "venda_id": venda.id,
                "vendedor_id": venda.vendedor_id,
                "numero": venda.numero,
                "data_venda": venda.data_venda,
                "data_quitacao": data_quitacao,
                "cliente_nome": cliente_nome,
                "subtotal_cent": venda.subtotal_cent,
                "desconto_cent": venda.desconto_cent,
                "frete_cent": venda.frete_cent,
                "total_cent": venda.total_cent,
                "base_cent": base_cent,
                "percentual_comissao": venda.percentual_comissao,
                "comissao_cent": comissao_cent,
            }
        )
    return itens


def consultar_aguardando_mes(
    db: Session,
    *,
    comp: str,
    vendedor_id: int | None = None,
) -> list[dict[str, Any]]:
    """Retorna vendas ATIVA do mês ainda pendentes/parciais (informativo — não entram no fechamento)."""
    stmt = (
        select(
            Venda,
            vw_situacao_venda.c.status_pagamento.label("status_pagamento"),
            vw_situacao_venda.c.pago_cent.label("pago_cent"),
            vw_situacao_venda.c.aberto_cent.label("aberto_cent"),
            vw_situacao_venda.c.proximo_vencimento.label("proximo_vencimento"),
            Cliente.nome.label("cliente_cadastrado"),
        )
        .join(vw_situacao_venda, vw_situacao_venda.c.venda_id == Venda.id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .where(
            Venda.status == StatusVenda.ATIVA.value,
            Venda.vendedor_id.is_not(None),
            Venda.fechamento_comissao_id.is_(None),
            func.substr(Venda.data_venda, 1, 7) == comp,
            vw_situacao_venda.c.status_pagamento.in_(
                (StatusPagamento.PENDENTE.value, StatusPagamento.PARCIAL.value)
            ),
        )
        .order_by(Venda.data_venda.asc(), Venda.numero.asc())
    )
    if vendedor_id is not None:
        stmt = stmt.where(Venda.vendedor_id == vendedor_id)

    itens: list[dict[str, Any]] = []
    for venda, st_pgto, pago_cent, aberto_cent, prox_venc, cliente_cad in db.execute(stmt).all():
        base_cent = venda.subtotal_cent - venda.desconto_cent
        comissao_cent = aplicar_percentual(base_cent, venda.percentual_comissao)
        cliente_nome = (cliente_cad or venda.cliente_nome_avulso or "").strip() or "Balcão / Avulso"
        itens.append(
            {
                "venda_id": venda.id,
                "vendedor_id": venda.vendedor_id,
                "numero": venda.numero,
                "data_venda": venda.data_venda,
                "cliente_nome": cliente_nome,
                "base_cent": base_cent,
                "percentual_comissao": venda.percentual_comissao,
                "comissao_cent": comissao_cent,
                "status_pagamento": status_pagamento_exibicao(st_pgto, prox_venc),
                "pago_cent": int(pago_cent or 0),
                "aberto_cent": int(aberto_cent or 0),
            }
        )
    return itens


def listar_fechamentos(
    db: Session,
    vendedor_id: int | None = None,
    ano: int | None = None,
) -> list[dict[str, Any]]:
    """Lista histórico de fechamentos com status de pagamento da despesa vinculada."""
    sub_vendas = (
        select(
            Venda.fechamento_comissao_id.label("fech_id"),
            func.count(Venda.id).label("qtd_vendas"),
        )
        .where(Venda.fechamento_comissao_id.is_not(None))
        .group_by(Venda.fechamento_comissao_id)
        .subquery()
    )

    sub_venc = (
        select(
            Parcela.despesa_id.label("despesa_id"),
            func.min(Parcela.vencimento).label("vencimento"),
            func.max(Parcela.pago_em).label("pago_em"),
        )
        .where(Parcela.despesa_id.is_not(None))
        .group_by(Parcela.despesa_id)
        .subquery()
    )

    stmt = (
        select(
            FechamentoComissao,
            Vendedor.nome.label("vendedor_nome"),
            func.coalesce(sub_vendas.c.qtd_vendas, 0).label("qtd_vendas"),
            vw_situacao_despesa.c.status_pagamento.label("status_pagamento"),
            vw_situacao_despesa.c.pago_cent.label("pago_cent"),
            vw_situacao_despesa.c.aberto_cent.label("aberto_cent"),
            vw_situacao_despesa.c.proximo_vencimento.label("proximo_vencimento"),
            sub_venc.c.vencimento.label("vencimento_parcela"),
            sub_venc.c.pago_em.label("pago_em"),
        )
        .join(Vendedor, Vendedor.id == FechamentoComissao.vendedor_id)
        .outerjoin(sub_vendas, sub_vendas.c.fech_id == FechamentoComissao.id)
        .outerjoin(
            vw_situacao_despesa,
            vw_situacao_despesa.c.despesa_id == FechamentoComissao.despesa_id,
        )
        .outerjoin(sub_venc, sub_venc.c.despesa_id == FechamentoComissao.despesa_id)
    )

    if vendedor_id is not None:
        stmt = stmt.where(FechamentoComissao.vendedor_id == vendedor_id)
    if ano is not None:
        stmt = stmt.where(func.substr(FechamentoComissao.competencia, 1, 4) == f"{int(ano):04d}")

    rows = db.execute(
        stmt.order_by(FechamentoComissao.competencia.desc(), FechamentoComissao.id.desc())
    ).all()

    itens: list[dict[str, Any]] = []
    for r in rows:
        fech: FechamentoComissao = r[0]
        if fech.despesa_id is None:
            status_exib = "SEM_DESPESA"
            despesa_paga = False
        else:
            status_exib = status_pagamento_exibicao(r.status_pagamento, r.proximo_vencimento)
            despesa_paga = int(r.pago_cent or 0) > 0

        itens.append(
            {
                "fechamento": fech,
                "id": fech.id,
                "vendedor_id": fech.vendedor_id,
                "vendedor_nome": r.vendedor_nome,
                "competencia": fech.competencia,
                "competencia_titulo": rotulo_competencia(fech.competencia),
                "valor_cent": fech.valor_cent,
                "despesa_id": fech.despesa_id,
                "observacao": fech.observacao,
                "criado_em": fech.criado_em,
                "qtd_vendas": int(r.qtd_vendas or 0),
                "status_pagamento": status_exib,
                "despesa_paga": despesa_paga,
                "pago_cent": int(r.pago_cent or 0),
                "aberto_cent": int(r.aberto_cent or 0),
                "vencimento": r.vencimento_parcela,
                "pago_em": r.pago_em,
            }
        )
    return itens
