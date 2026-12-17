"""Helpers internos de validação e reconciliação de parcelas para Despesas."""

from __future__ import annotations

from datetime import date
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import selectinload, Session

from app.db import transacao
from app.enums import FormaPagamento, StatusDespesa, StatusParcela, TipoDespesa
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import (
    CartaoCredito,
    CategoriaDespesa,
    ContaBancaria,
    CustoFixo,
    Despesa,
    Parcela,
)
from app.services._despesas_consulta import carregar_despesa_completa
from app.services._despesas_modelos import DespesaEntrada
from app.services.cartoes import primeiro_vencimento_cartao
from app.services.custos_fixos import gerar_para_custo_na_transacao, validar_competencia
from app.services.fornecedores import resolver_fornecedor
from app.services.parcelas import ParcelaItem, gerar_parcelas, validar_parcelas
from app.util.datas import agora, competencia as extrair_competencia, hoje
from app.util.dinheiro import brl


def validar_referencias(
    db: Session,
    *,
    categoria_id: int | None,
    conta_id: int | None,
    cartao_id: int | None,
) -> CartaoCredito | None:
    if categoria_id is not None and db.get(CategoriaDespesa, categoria_id) is None:
        raise RegraNegocioError("Categoria selecionada não existe.", campo="categoria_id")
    if conta_id is not None and db.get(ContaBancaria, conta_id) is None:
        raise RegraNegocioError("Conta bancária selecionada não existe.", campo="conta_id")
    cartao: CartaoCredito | None = None
    if cartao_id is not None:
        cartao = db.get(CartaoCredito, cartao_id)
        if cartao is None:
            raise RegraNegocioError("Cartão de crédito selecionado não existe.", campo="cartao_id")
    return cartao


def resolver_primeiro_vencimento(
    data_compra: str,
    primeiro_vencimento: str | None,
    cartao: CartaoCredito | None,
) -> str:
    if primeiro_vencimento:
        return primeiro_vencimento
    if cartao is not None and cartao.dia_fechamento and cartao.dia_vencimento:
        return primeiro_vencimento_cartao(
            date.fromisoformat(data_compra),
            cartao.dia_fechamento,
            cartao.dia_vencimento,
        ).isoformat()
    return data_compra


def normalizar_data_pagamento(pago_em: date | str | None) -> str:
    if pago_em is None or (isinstance(pago_em, str) and not pago_em.strip()):
        return hoje().isoformat()
    if isinstance(pago_em, date):
        return pago_em.isoformat()
    texto = str(pago_em).strip()
    try:
        return date.fromisoformat(texto[:10]).isoformat()
    except ValueError as exc:
        raise RegraNegocioError(f"Data de pagamento inválida: {texto!r}.", campo="pago_em") from exc


def criar_despesa_fixa(db: Session, dados: DespesaEntrada) -> Despesa:
    comp_inicio = extrair_competencia(dados.data_compra)
    fim_comp = validar_competencia(dados.fim_competencia, "Mês de término") if dados.fim_competencia else None
    if fim_comp and fim_comp < comp_inicio:
        raise RegraNegocioError("Mês de término não pode ser anterior ao início.", campo="fim_competencia")

    if dados.dia_vencimento is not None:
        dia_venc = dados.dia_vencimento
    elif dados.primeiro_vencimento:
        dia_venc = date.fromisoformat(dados.primeiro_vencimento).day
    else:
        dia_venc = date.fromisoformat(dados.data_compra).day

    hoje_iso = hoje().isoformat()
    ate_comp = max(comp_inicio, extrair_competencia(hoje()))
    if fim_comp and ate_comp > fim_comp:
        ate_comp = fim_comp

    with transacao(db):
        fornecedor = resolver_fornecedor(db, dados.fornecedor_id, dados.fornecedor_nome)
        custo = CustoFixo(
            fornecedor_id=fornecedor.id,
            categoria_id=dados.categoria_id,
            descricao=dados.descricao,
            valor_cent=dados.valor_cent,
            dia_vencimento=dia_venc,
            forma_pagamento=dados.forma_pagamento.value,
            conta_id=dados.conta_id,
            cartao_id=dados.cartao_id,
            inicio=comp_inicio,
            fim=fim_comp,
            ativo=1,
        )
        db.add(custo)
        db.flush()
        geradas = gerar_para_custo_na_transacao(
            db,
            custo,
            ate_comp,
            marcar_como_paga_ate=hoje_iso if dados.ja_paga else None,
            pago_em=hoje_iso if dados.ja_paga else None,
        )
        db.flush()

    despesa_ref = geradas[-1]
    db.refresh(despesa_ref)
    return despesa_ref


def reconciliar_parcelas_despesa(
    db: Session,
    despesa: Despesa,
    *,
    valor_novo_cent: int,
    forma: FormaPagamento,
    primeiro_vencimento: str,
    qtd_parcelas: int | None,
    parcelas_customizadas: list[ParcelaItem] | None,
) -> int:
    """Preserva parcelas PAGAS, regenera PENDENTES para o saldo restante e renumera."""
    pagas = [p for p in despesa.parcelas if p.status == StatusParcela.PAGO.value]
    pendentes = [p for p in despesa.parcelas if p.status != StatusParcela.PAGO.value]
    soma_pagas = sum(p.valor_cent for p in pagas)
    if soma_pagas > valor_novo_cent:
        raise RegraNegocioError(
            f"Estorne um pagamento antes de reduzir o valor (já pago: {brl(soma_pagas)}).",
            campo="valor_cent",
        )
    restante = valor_novo_cent - soma_pagas

    for p in pendentes:
        db.delete(p)
    db.flush()

    novas_pendentes: list[ParcelaItem] = []
    if restante > 0 or not pagas:
        if parcelas_customizadas is not None:
            novas_pendentes = validar_parcelas(parcelas_customizadas, restante)
        else:
            qtd = qtd_parcelas if qtd_parcelas is not None else max(1, len(pendentes))
            novas_pendentes = gerar_parcelas(restante, qtd, primeiro_vencimento, forma)
    elif parcelas_customizadas:
        validar_parcelas(parcelas_customizadas, 0)

    for idx, p in enumerate(pagas, start=1):
        p.total_parcelas = 10000 + idx
        p.numero = 10000 + idx
    db.flush()

    for p_item in novas_pendentes:
        nova = Parcela(
            venda_id=None,
            despesa_id=despesa.id,
            numero=20000 + p_item.numero,
            total_parcelas=20000 + p_item.numero,
            valor_cent=p_item.valor_cent,
            vencimento=p_item.vencimento,
            forma_pagamento=p_item.forma_pagamento,
            status=StatusParcela.PENDENTE.value,
            pago_em=None,
            conta_id=None,
        )
        db.add(nova)
        pagas.append(nova)
    db.flush()

    todas = sorted(pagas, key=lambda p: (p.vencimento, p.id))
    for idx, p in enumerate(todas, start=1):
        p.numero = idx
        p.total_parcelas = len(todas)
    return len(todas)


def cancelar_despesa(db: Session, despesa_id: int) -> Despesa:
    """Cancela despesa ativa: mantém o registro no histórico e cancela todas as parcelas."""
    despesa = carregar_despesa_completa(db, despesa_id)
    if despesa.status == StatusDespesa.CANCELADA.value:
        raise RegraNegocioError("Esta despesa já está cancelada.")
    if despesa.tipo == TipoDespesa.COMISSAO.value:
        raise RegraNegocioError(
            "Despesas de comissão não podem ser canceladas. Reabra o fechamento de comissão."
        )

    with transacao(db):
        momento = agora()
        despesa.status = StatusDespesa.CANCELADA.value
        despesa.cancelada_em = momento
        despesa.atualizado_em = momento
        for parc in despesa.parcelas:
            parc.status = StatusParcela.CANCELADO.value
            parc.pago_em = None
            parc.conta_id = None
        db.flush()

    db.expire_all()
    db.refresh(despesa)
    return despesa


def reverter_cancelamento_despesa(db: Session, despesa_id: int) -> Despesa:
    """Reativa uma despesa cancelada, reabrindo suas parcelas como PENDENTE."""
    despesa = carregar_despesa_completa(db, despesa_id)
    if despesa.status != StatusDespesa.CANCELADA.value:
        raise RegraNegocioError("Esta despesa não está cancelada.")

    with transacao(db):
        despesa.status = StatusDespesa.ATIVA.value
        despesa.cancelada_em = None
        despesa.atualizado_em = agora()
        for parc in despesa.parcelas:
            parc.status = StatusParcela.PENDENTE.value
            parc.pago_em = None
            parc.conta_id = None
        db.flush()

    db.expire_all()
    db.refresh(despesa)
    return despesa


def cancelar_despesas_em_lote(db: Session, despesa_ids: Sequence[int]) -> int:
    """Cancela várias despesas ativas em uma transação, recusando incluir COMISSAO."""
    ids_unicos = list(dict.fromkeys(int(did) for did in despesa_ids))
    if not ids_unicos:
        raise RegraNegocioError("Selecione ao menos uma despesa para cancelar em lote.")

    with transacao(db):
        despesas = list(
            db.execute(
                select(Despesa)
                .options(selectinload(Despesa.parcelas))
                .where(Despesa.id.in_(ids_unicos))
            ).scalars()
        )
        mapa = {d.id: d for d in despesas}
        faltando = [did for did in ids_unicos if did not in mapa]
        if faltando:
            raise NaoEncontradoError(f"Despesa não encontrada (ID {faltando[0]}).")

        if any(d.tipo == TipoDespesa.COMISSAO.value for d in despesas):
            raise RegraNegocioError(
                "Despesas de comissão não podem ser canceladas. Reabra o fechamento de comissão."
            )

        ativas = [d for d in despesas if d.status != StatusDespesa.CANCELADA.value]
        if not ativas:
            raise RegraNegocioError("As despesas selecionadas já estão canceladas.")

        momento = agora()
        for desp in ativas:
            desp.status = StatusDespesa.CANCELADA.value
            desp.cancelada_em = momento
            desp.atualizado_em = momento
            for parc in desp.parcelas:
                parc.status = StatusParcela.CANCELADO.value
                parc.pago_em = None
                parc.conta_id = None
        db.flush()

    db.expire_all()
    return len(ativas)


def reverter_despesas_em_lote(db: Session, despesa_ids: Sequence[int]) -> int:
    """Reativa várias despesas canceladas em uma transação (usado ao desfazer lote)."""
    ids_unicos = list(dict.fromkeys(int(did) for did in despesa_ids))
    if not ids_unicos:
        raise RegraNegocioError("Nenhuma despesa informada para reativar.")

    with transacao(db):
        canceladas = list(
            db.execute(
                select(Despesa)
                .options(selectinload(Despesa.parcelas))
                .where(Despesa.id.in_(ids_unicos), Despesa.status == StatusDespesa.CANCELADA.value)
            ).scalars()
        )
        if not canceladas:
            raise RegraNegocioError("As despesas selecionadas não estão mais canceladas.")

        momento = agora()
        for desp in canceladas:
            desp.status = StatusDespesa.ATIVA.value
            desp.cancelada_em = None
            desp.atualizado_em = momento
            for parc in desp.parcelas:
                parc.status = StatusParcela.PENDENTE.value
                parc.pago_em = None
                parc.conta_id = None
        db.flush()

    db.expire_all()
    return len(canceladas)
