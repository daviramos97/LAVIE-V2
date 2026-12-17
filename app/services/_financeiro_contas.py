"""Saldos e extratos de Contas Bancárias e Faturas de Cartões de Crédito (PROJETO §8.7 / §8.9)."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import StatusDespesa, StatusPagamento, StatusParcela, StatusVenda
from app.erros import NaoEncontradoError, RegraNegocioError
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
    normalizar_data_obrigatoria,
    normalizar_data_opcional,
    rotulo_competencia,
)
from app.services.parcelas import montar_descricao_parcela
from app.util.datas import hoje


def resumo_contas_bancarias(
    db: Session,
    *,
    incluir_inativas: bool = True,
) -> list[dict[str, Any]]:
    """Calcula saldo atual de cada conta bancária respeitando saldo_inicial e saldo_inicial_em."""
    stmt_contas = select(ContaBancaria).order_by(
        ContaBancaria.ativo.desc(), func.norm(ContaBancaria.nome)
    )
    if not incluir_inativas:
        stmt_contas = stmt_contas.where(ContaBancaria.ativo == 1)
    contas = list(db.execute(stmt_contas).scalars())
    if not contas:
        return []

    mapa_contas = {c.id: c for c in contas}
    entradas: dict[int, int] = {c.id: 0 for c in contas}
    saidas: dict[int, int] = {c.id: 0 for c in contas}
    qtds: dict[int, int] = {c.id: 0 for c in contas}

    rows = db.execute(
        select(Parcela.conta_id, Parcela.venda_id, Parcela.valor_cent, Parcela.pago_em).where(
            Parcela.status == StatusParcela.PAGO.value,
            Parcela.conta_id.in_(list(mapa_contas.keys())),
        )
    ).all()

    for cid, venda_id, valor_cent, pago_em in rows:
        conta = mapa_contas.get(cid)
        if conta is None:
            continue
        if conta.saldo_inicial_em and (not pago_em or pago_em < conta.saldo_inicial_em):
            continue
        qtds[cid] += 1
        if venda_id is not None:
            entradas[cid] += int(valor_cent)
        else:
            saidas[cid] += int(valor_cent)

    resultado: list[dict[str, Any]] = []
    for c in contas:
        ent = entradas[c.id]
        sai = saidas[c.id]
        resultado.append(
            {
                "conta": c,
                "id": c.id,
                "nome": c.nome,
                "banco": c.banco,
                "titular": c.titular,
                "ativo": bool(c.ativo),
                "saldo_inicial_cent": c.saldo_inicial_cent,
                "saldo_inicial_em": c.saldo_inicial_em,
                "entradas_cent": ent,
                "saidas_cent": sai,
                "saldo_atual_cent": c.saldo_inicial_cent + ent - sai,
                "qtd_movimentos": qtds[c.id],
            }
        )
    return resultado


def extrato_conta(
    db: Session,
    conta_id: int,
    inicio: date | str | None = None,
    fim: date | str | None = None,
) -> dict[str, Any]:
    """Retorna extrato cronológico de uma conta bancária com saldo acumulado linha a linha."""
    conta = db.get(ContaBancaria, conta_id)
    if conta is None:
        raise NaoEncontradoError("Conta bancária não encontrada.")

    inicio_iso = normalizar_data_opcional(inicio)
    fim_iso = normalizar_data_opcional(fim)

    stmt = (
        select(
            Parcela,
            Venda.numero.label("venda_numero"),
            Cliente.nome.label("cliente_cadastrado"),
            Venda.cliente_nome_avulso.label("cliente_avulso"),
            Despesa.descricao.label("despesa_descricao"),
            Fornecedor.nome.label("fornecedor_nome"),
            Vendedor.nome.label("vendedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
        )
        .outerjoin(Venda, Venda.id == Parcela.venda_id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .outerjoin(Despesa, Despesa.id == Parcela.despesa_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .where(
            Parcela.conta_id == conta_id,
            Parcela.status == StatusParcela.PAGO.value,
            or_(Parcela.venda_id.is_(None), Venda.status != StatusVenda.CANCELADA.value),
            or_(Parcela.despesa_id.is_(None), Despesa.status != StatusDespesa.CANCELADA.value),
        )
    )
    if conta.saldo_inicial_em:
        stmt = stmt.where(Parcela.pago_em >= conta.saldo_inicial_em)

    rows = db.execute(stmt.order_by(Parcela.pago_em.asc(), Parcela.id.asc())).all()

    saldo_atual = conta.saldo_inicial_cent
    saldo_anterior = conta.saldo_inicial_cent
    entradas_per = 0
    saidas_per = 0
    movimentos: list[dict[str, Any]] = []

    for r in rows:
        p: Parcela = r[0]
        eh_entrada = p.venda_id is not None
        assinado = p.valor_cent if eh_entrada else -p.valor_cent
        saldo_atual += assinado

        if inicio_iso and p.pago_em and p.pago_em < inicio_iso:
            saldo_anterior += assinado
            continue
        if fim_iso and p.pago_em and p.pago_em > fim_iso:
            continue

        if eh_entrada:
            cliente = (r.cliente_cadastrado or r.cliente_avulso or "").strip() or "Balcão / Avulso"
            desc = montar_descricao_parcela(
                numero_parcela=p.numero,
                total_parcelas=p.total_parcelas,
                numero_pedido=r.venda_numero,
                cliente_nome=cliente,
            )
            entradas_per += p.valor_cent
        else:
            contraparte = (r.fornecedor_nome or r.vendedor_nome or "—").strip()
            desc = montar_descricao_parcela(
                numero_parcela=p.numero,
                total_parcelas=p.total_parcelas,
                fornecedor_nome=contraparte,
                categoria_nome=r.categoria_nome,
                descricao=r.despesa_descricao,
            )
            saidas_per += p.valor_cent

        movimentos.append(
            {
                "parcela_id": p.id,
                "venda_id": p.venda_id,
                "despesa_id": p.despesa_id,
                "tipo": "ENTRADA" if eh_entrada else "SAIDA",
                "data": p.pago_em,
                "vencimento": p.vencimento,
                "descricao": desc,
                "forma_pagamento": p.forma_pagamento,
                "valor_cent": p.valor_cent,
                "valor_assinado_cent": assinado,
                "saldo_acumulado_cent": 0,
            }
        )

    acum = saldo_anterior
    for mov in movimentos:
        acum += mov["valor_assinado_cent"]
        mov["saldo_acumulado_cent"] = acum

    return {
        "conta": conta,
        "inicio": inicio_iso or "",
        "fim": fim_iso or "",
        "saldo_inicial_cent": conta.saldo_inicial_cent,
        "saldo_inicial_em": conta.saldo_inicial_em,
        "saldo_anterior_cent": saldo_anterior,
        "entradas_cent": entradas_per,
        "saidas_cent": saidas_per,
        "saldo_periodo_cent": entradas_per - saidas_per,
        "saldo_final_cent": acum,
        "saldo_atual_cent": saldo_atual,
        "movimentos": movimentos,
    }


def resumo_cartoes_aberto(db: Session) -> dict[int, int]:
    """Retorna mapa {cartao_id: total_em_aberto_cent} para listagem de cartões."""
    rows = db.execute(
        select(Despesa.cartao_id, func.coalesce(func.sum(Parcela.valor_cent), 0))
        .join(Parcela, Parcela.despesa_id == Despesa.id)
        .where(
            Despesa.cartao_id.is_not(None),
            Despesa.status != StatusDespesa.CANCELADA.value,
            Parcela.status == StatusParcela.PENDENTE.value,
        )
        .group_by(Despesa.cartao_id)
    ).all()
    return {int(cid): int(val or 0) for cid, val in rows if cid is not None}


def faturas_cartao(
    db: Session,
    cartao_id: int,
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Agrupa parcelas de despesas vinculadas a um cartão pela data de vencimento (PROJETO §8.7)."""
    cartao = db.get(CartaoCredito, cartao_id)
    if cartao is None:
        raise NaoEncontradoError("Cartão de crédito não encontrado.")

    conta_pgto = (
        db.get(ContaBancaria, cartao.conta_pagamento_id) if cartao.conta_pagamento_id else None
    )
    hoje_iso = (data_ref or hoje()).isoformat()

    rows = db.execute(
        select(
            Parcela,
            Despesa.id.label("despesa_id"),
            Despesa.data_compra.label("data_compra"),
            Despesa.descricao.label("despesa_descricao"),
            Fornecedor.nome.label("fornecedor_nome"),
            Vendedor.nome.label("vendedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
            ContaBancaria.nome.label("conta_nome"),
        )
        .join(Despesa, Despesa.id == Parcela.despesa_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(ContaBancaria, ContaBancaria.id == Parcela.conta_id)
        .where(
            Despesa.cartao_id == cartao_id,
            Despesa.status != StatusDespesa.CANCELADA.value,
            Parcela.status != StatusParcela.CANCELADO.value,
        )
        .order_by(Parcela.vencimento.desc(), Despesa.data_compra.asc(), Parcela.id.asc())
    ).all()

    grupos: OrderedDict[str, dict[str, Any]] = OrderedDict()
    total_aberto_geral = 0
    total_pago_geral = 0

    for r in rows:
        p: Parcela = r[0]
        venc = p.vencimento
        fatura = grupos.get(venc)
        if fatura is None:
            fatura = {
                "vencimento": venc,
                "competencia": venc[:7],
                "titulo": rotulo_competencia(venc[:7]),
                "total_cent": 0,
                "pago_cent": 0,
                "aberto_cent": 0,
                "qtd_itens": 0,
                "qtd_pendentes": 0,
                "qtd_pagas": 0,
                "status": StatusPagamento.PENDENTE.value,
                "itens": [],
            }
            grupos[venc] = fatura

        contraparte = (r.fornecedor_nome or r.vendedor_nome or "—").strip()
        item = {
            "parcela_id": p.id,
            "despesa_id": r.despesa_id,
            "data_compra": r.data_compra,
            "fornecedor_nome": contraparte,
            "categoria_nome": r.categoria_nome,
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
            "status": p.status,
            "pago_em": p.pago_em,
            "conta_nome": r.conta_nome,
        }
        fatura["itens"].append(item)
        fatura["qtd_itens"] += 1
        fatura["total_cent"] += p.valor_cent
        if p.status == StatusParcela.PAGO.value:
            fatura["pago_cent"] += p.valor_cent
            fatura["qtd_pagas"] += 1
            total_pago_geral += p.valor_cent
        else:
            fatura["aberto_cent"] += p.valor_cent
            fatura["qtd_pendentes"] += 1
            total_aberto_geral += p.valor_cent

    faturas = list(grupos.values())
    for fat in faturas:
        if fat["qtd_pendentes"] == 0:
            fat["status"] = StatusPagamento.PAGO.value
        elif fat["vencimento"] < hoje_iso:
            fat["status"] = StatusPagamento.ATRASADO.value
        elif fat["qtd_pagas"] > 0:
            fat["status"] = StatusPagamento.PARCIAL.value
        else:
            fat["status"] = StatusPagamento.PENDENTE.value

    return {
        "cartao": cartao,
        "conta_pagamento_nome": conta_pgto.nome if conta_pgto else None,
        "faturas": faturas,
        "total_em_aberto_cent": total_aberto_geral,
        "total_pago_cent": total_pago_geral,
        "qtd_faturas_abertas": sum(1 for f in faturas if f["qtd_pendentes"] > 0),
    }


def pagar_fatura(
    db: Session,
    cartao_id: int,
    vencimento: date | str,
    pago_em: date | str | None = None,
    conta_id: int | None = None,
) -> list[Parcela]:
    """Quita todas as parcelas PENDENTE de uma fatura (cartao_id + vencimento) em uma transação."""
    cartao = db.get(CartaoCredito, cartao_id)
    if cartao is None:
        raise NaoEncontradoError("Cartão de crédito não encontrado.")

    venc_iso = normalizar_data_obrigatoria(vencimento, campo="vencimento")
    pago_iso = normalizar_data_obrigatoria(pago_em, campo="pago_em", padrao=hoje())
    conta_efetiva = conta_id if conta_id is not None else cartao.conta_pagamento_id
    if conta_efetiva is not None and db.get(ContaBancaria, conta_efetiva) is None:
        raise RegraNegocioError("Conta bancária informada não foi encontrada.", campo="conta_id")

    with transacao(db):
        pendentes = list(
            db.execute(
                select(Parcela)
                .join(Despesa, Despesa.id == Parcela.despesa_id)
                .where(
                    Despesa.cartao_id == cartao_id,
                    Despesa.status != StatusDespesa.CANCELADA.value,
                    Parcela.vencimento == venc_iso,
                    Parcela.status == StatusParcela.PENDENTE.value,
                )
                .order_by(Parcela.id.asc())
            ).scalars()
        )
        if not pendentes:
            raise RegraNegocioError("Não há parcelas pendentes nesta fatura.")

        for parc in pendentes:
            parc.status = StatusParcela.PAGO.value
            parc.pago_em = pago_iso
            parc.conta_id = conta_efetiva
        db.flush()

    return pendentes
