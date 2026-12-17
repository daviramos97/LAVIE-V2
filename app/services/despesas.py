"""Regras de negócio de Despesas (PROJETO §8.5)."""

from __future__ import annotations

from datetime import date
from typing import Sequence

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import FormaPagamento, StatusDespesa, StatusParcela, TipoDespesa
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import Despesa, FechamentoComissao, Parcela, Venda
from app.services._despesas_aux import (
    cancelar_despesa,
    cancelar_despesas_em_lote,
    criar_despesa_fixa,
    normalizar_data_pagamento,
    reconciliar_parcelas_despesa,
    resolver_primeiro_vencimento,
    reverter_cancelamento_despesa,
    reverter_despesas_em_lote,
    validar_referencias,
)
from app.services._despesas_consulta import (
    carregar_despesa_completa,
    listar_despesas,
    normalizar_filtros_despesas,
    obter_despesa_detalhada,
    obter_linha_despesa,
)
from app.services._despesas_modelos import (
    DespesaEdicaoEntrada,
    DespesaEntrada,
    DespesasFiltro,
    ResumoDespesas,
)
from app.services.fornecedores import resolver_fornecedor
from app.services.parcelas import (
    atualizar_conta_despesas,
    estornar_pagamento,
    gerar_parcelas,
    marcar_paga,
    pagar_em_lote,
    validar_parcelas,
)
from app.util.datas import agora, hoje

__all__ = [
    "DespesaEdicaoEntrada",
    "DespesaEntrada",
    "DespesasFiltro",
    "ResumoDespesas",
    "atualizar_despesa",
    "cancelar_despesa",
    "cancelar_despesas_em_lote",
    "criar_despesa",
    "estornar_parcela_despesa",
    "excluir_despesa",
    "excluir_despesas_em_lote",
    "listar_despesas",
    "normalizar_filtros_despesas",
    "obter_despesa_detalhada",
    "obter_linha_despesa",
    "pagar_despesas_em_lote",
    "pagar_parcela_despesa",
    "pagar_todas_parcelas_despesa",
    "reverter_cancelamento_despesa",
    "reverter_despesas_em_lote",
]


def criar_despesa(db: Session, dados: DespesaEntrada) -> Despesa:
    """Cria despesa Única, Parcelada ou Fixa (criando CustoFixo + gerando competência)."""
    if dados.tipo == TipoDespesa.COMISSAO:
        raise RegraNegocioError(
            "Despesas de comissão são geradas automaticamente pelo fechamento de comissões.",
            campo="tipo",
        )

    cartao = validar_referencias(
        db, categoria_id=dados.categoria_id, conta_id=dados.conta_id, cartao_id=dados.cartao_id
    )
    if dados.tipo == TipoDespesa.FIXA:
        return criar_despesa_fixa(db, dados)

    primeiro_venc = resolver_primeiro_vencimento(dados.data_compra, dados.primeiro_vencimento, cartao)

    if dados.parcelas_customizadas is not None:
        parcelas_planejadas = validar_parcelas(dados.parcelas_customizadas, dados.valor_cent)
    elif dados.tipo == TipoDespesa.UNICA:
        parcelas_planejadas = gerar_parcelas(dados.valor_cent, 1, primeiro_venc, dados.forma_pagamento)
    else:
        if dados.qtd_parcelas < 2:
            raise RegraNegocioError(
                "Para despesa parcelada, informe 2 ou mais parcelas.", campo="qtd_parcelas"
            )
        parcelas_planejadas = gerar_parcelas(
            dados.valor_cent, dados.qtd_parcelas, primeiro_venc, dados.forma_pagamento
        )

    hoje_iso = hoje().isoformat()
    with transacao(db):
        fornecedor = resolver_fornecedor(db, dados.fornecedor_id, dados.fornecedor_nome)
        despesa = Despesa(
            tipo=dados.tipo.value,
            data_compra=dados.data_compra,
            fornecedor_id=fornecedor.id,
            vendedor_id=None,
            categoria_id=dados.categoria_id,
            descricao=dados.descricao,
            valor_cent=dados.valor_cent,
            forma_pagamento=dados.forma_pagamento.value,
            conta_id=dados.conta_id,
            cartao_id=dados.cartao_id,
        )
        db.add(despesa)
        db.flush()

        total_n = len(parcelas_planejadas)
        for idx, parc in enumerate(parcelas_planejadas, start=1):
            paga = bool(dados.ja_paga and parc.vencimento <= hoje_iso)
            db.add(
                Parcela(
                    venda_id=None,
                    despesa_id=despesa.id,
                    numero=idx,
                    total_parcelas=total_n,
                    valor_cent=parc.valor_cent,
                    vencimento=parc.vencimento,
                    forma_pagamento=parc.forma_pagamento,
                    status=StatusParcela.PAGO.value if paga else StatusParcela.PENDENTE.value,
                    pago_em=hoje_iso if paga else None,
                    conta_id=dados.conta_id if paga else None,
                )
            )
        db.flush()

    db.refresh(despesa)
    return despesa


def atualizar_despesa(
    db: Session,
    despesa_id: int,
    dados: DespesaEdicaoEntrada | DespesaEntrada,
) -> Despesa:
    """Atualiza despesa preservando parcelas pagas; bloqueia valor/vendedor em COMISSAO."""
    despesa = carregar_despesa_completa(db, despesa_id)
    if despesa.status == StatusDespesa.CANCELADA.value:
        raise RegraNegocioError(
            "Despesa cancelada não pode ser editada. Reverta o cancelamento antes."
        )
    campos = dados.model_fields_set

    if despesa.tipo == TipoDespesa.COMISSAO.value:
        if dados.valor_cent is not None and dados.valor_cent != despesa.valor_cent:
            raise RegraNegocioError(
                "Não é possível alterar o valor de uma despesa de comissão. "
                "Reabra o fechamento de comissão para recalcular.",
                campo="valor_cent",
            )
        if isinstance(dados, DespesaEdicaoEntrada) and "vendedor_id" in campos:
            if dados.vendedor_id != despesa.vendedor_id:
                raise RegraNegocioError(
                    "Não é possível alterar o vendedor de uma despesa de comissão. "
                    "Reabra o fechamento de comissão.",
                    campo="vendedor_id",
                )

    categoria_id = dados.categoria_id if "categoria_id" in campos else despesa.categoria_id
    conta_id = dados.conta_id if "conta_id" in campos else despesa.conta_id
    cartao_id = dados.cartao_id if "cartao_id" in campos else despesa.cartao_id
    cartao = validar_referencias(db, categoria_id=categoria_id, conta_id=conta_id, cartao_id=cartao_id)

    data_compra = dados.data_compra or despesa.data_compra
    valor_novo = dados.valor_cent if dados.valor_cent is not None else despesa.valor_cent
    forma_nova = dados.forma_pagamento or FormaPagamento(despesa.forma_pagamento)
    descricao_nova = dados.descricao if "descricao" in campos else despesa.descricao

    pendentes_atuais = sorted(
        [p for p in despesa.parcelas if p.status != StatusParcela.PAGO.value],
        key=lambda p: p.numero,
    )
    venc_fallback = pendentes_atuais[0].vencimento if pendentes_atuais else data_compra
    primeiro_venc = dados.primeiro_vencimento or (
        resolver_primeiro_vencimento(data_compra, None, cartao)
        if "cartao_id" in campos and cartao is not None and cartao.dia_fechamento and cartao.dia_vencimento
        else venc_fallback
    )

    recalcular_parcelas = bool(
        valor_novo != despesa.valor_cent
        or dados.parcelas_customizadas is not None
        or dados.primeiro_vencimento is not None
        or (dados.qtd_parcelas is not None and dados.qtd_parcelas != len(pendentes_atuais))
        or forma_nova.value != despesa.forma_pagamento
    )

    with transacao(db):
        if despesa.tipo != TipoDespesa.COMISSAO.value and (
            "fornecedor_id" in campos or "fornecedor_nome" in campos
        ):
            fornecedor = resolver_fornecedor(db, dados.fornecedor_id, dados.fornecedor_nome)
            despesa.fornecedor_id = fornecedor.id

        conta_alterada = "conta_id" in campos and conta_id != despesa.conta_id
        despesa.data_compra = data_compra
        despesa.categoria_id = categoria_id
        despesa.descricao = descricao_nova
        despesa.valor_cent = valor_novo
        despesa.forma_pagamento = forma_nova.value
        despesa.conta_id = conta_id
        despesa.cartao_id = cartao_id
        despesa.atualizado_em = agora()

        if recalcular_parcelas:
            total_parcelas = reconciliar_parcelas_despesa(
                db,
                despesa,
                valor_novo_cent=valor_novo,
                forma=forma_nova,
                primeiro_vencimento=primeiro_venc,
                qtd_parcelas=dados.qtd_parcelas,
                parcelas_customizadas=dados.parcelas_customizadas,
            )
            if despesa.tipo in (TipoDespesa.UNICA.value, TipoDespesa.PARCELADA.value):
                despesa.tipo = (
                    TipoDespesa.PARCELADA.value if total_parcelas > 1 else TipoDespesa.UNICA.value
                )
        if "conta_id" in campos and conta_id is not None and cartao_id is None:
            todas_parcs = list(db.execute(select(Parcela).where(Parcela.despesa_id == despesa.id)).scalars())
            unica = len(todas_parcs) == 1
            for p in todas_parcs:
                if p.status == StatusParcela.PAGO.value and (p.conta_id is None or (unica and conta_alterada)):
                    p.conta_id = conta_id
        db.flush()

    db.expire_all()
    db.refresh(despesa)
    return despesa


def excluir_despesa(db: Session, despesa_id: int) -> None:
    """Exclui despesa (parcelas em cascata); se COMISSAO, exclui fechamento e solta vendas."""
    despesa = db.get(Despesa, despesa_id)
    if despesa is None:
        raise NaoEncontradoError("Despesa não encontrada.")

    with transacao(db):
        if despesa.tipo == TipoDespesa.COMISSAO.value:
            fechamento = db.execute(
                select(FechamentoComissao).where(FechamentoComissao.despesa_id == despesa.id)
            ).scalar_one_or_none()
            if fechamento is not None:
                db.execute(
                    update(Venda)
                    .where(Venda.fechamento_comissao_id == fechamento.id)
                    .values(fechamento_comissao_id=None)
                )
                db.delete(fechamento)
                db.flush()

        db.execute(delete(Despesa).where(Despesa.id == despesa.id))
        db.flush()

    db.expire_all()


def pagar_parcela_despesa(
    db: Session,
    despesa_id: int,
    parcela_id: int,
    *,
    pago_em: date | str | None = None,
    conta_id: int | None = None,
    valor_cent: int | None = None,
) -> Parcela:
    despesa = db.get(Despesa, despesa_id)
    if despesa is None:
        raise NaoEncontradoError("Despesa não encontrada.")
    if despesa.status == StatusDespesa.CANCELADA.value:
        raise RegraNegocioError("Não é possível pagar parcelas de uma despesa cancelada.")
    parcela = db.get(Parcela, parcela_id)
    if parcela is None or parcela.despesa_id != despesa_id:
        raise NaoEncontradoError("Parcela não encontrada nesta despesa.")
    return marcar_paga(db, parcela_id, pago_em=pago_em, conta_id=conta_id, valor_cent=valor_cent)


def estornar_parcela_despesa(
    db: Session,
    despesa_id: int,
    parcela_id: int,
    *,
    valor_cent: int | None = None,
) -> Parcela:
    despesa = db.get(Despesa, despesa_id)
    if despesa is None:
        raise NaoEncontradoError("Despesa não encontrada.")
    if despesa.status == StatusDespesa.CANCELADA.value:
        raise RegraNegocioError("Não é possível estornar parcelas de uma despesa cancelada.")
    parcela = db.get(Parcela, parcela_id)
    if parcela is None or parcela.despesa_id != despesa_id:
        raise NaoEncontradoError("Parcela não encontrada nesta despesa.")
    return estornar_pagamento(db, parcela_id, valor_cent=valor_cent)


def pagar_todas_parcelas_despesa(
    db: Session,
    despesa_id: int,
    *,
    pago_em: date | str | None = None,
    conta_id: int | None = None,
) -> list[Parcela]:
    despesa = carregar_despesa_completa(db, despesa_id)
    if despesa.status == StatusDespesa.CANCELADA.value:
        raise RegraNegocioError("Não é possível quitar uma despesa cancelada.")
    pendentes = [p.id for p in despesa.parcelas if p.status == StatusParcela.PENDENTE.value]
    if not pendentes:
        raise RegraNegocioError("Esta despesa não possui parcelas pendentes.")
    return pagar_em_lote(db, pendentes, pago_em=pago_em, conta_id=conta_id)


def pagar_despesas_em_lote(
    db: Session,
    despesa_ids: Sequence[int],
    pago_em: date | str | None = None,
    conta_id: int | None = None,
) -> int:
    """Marca como pagas todas as parcelas pendentes das despesas selecionadas em uma transação."""
    ids_unicos = list(dict.fromkeys(int(did) for did in despesa_ids))
    if not ids_unicos:
        raise RegraNegocioError("Selecione ao menos uma despesa para pagar em lote.")

    data_pagamento = normalizar_data_pagamento(pago_em)
    validar_referencias(db, categoria_id=None, conta_id=conta_id, cartao_id=None)

    with transacao(db):
        encontradas = set(db.execute(select(Despesa.id).where(Despesa.id.in_(ids_unicos))).scalars())
        faltando = [did for did in ids_unicos if did not in encontradas]
        if faltando:
            raise NaoEncontradoError(f"Despesa não encontrada (ID {faltando[0]}).")

        pendentes = list(
            db.execute(
                select(Parcela).where(
                    Parcela.despesa_id.in_(ids_unicos),
                    Parcela.status == StatusParcela.PENDENTE.value,
                )
            ).scalars()
        )
        if not pendentes:
            raise RegraNegocioError("As despesas selecionadas não possuem parcelas pendentes.")

        for parc in pendentes:
            parc.status = StatusParcela.PAGO.value
            parc.pago_em = data_pagamento
            parc.conta_id = conta_id
        atualizar_conta_despesas(db, {p.despesa_id for p in pendentes if p.despesa_id is not None}, conta_id)
        db.flush()

    return len(pendentes)


def excluir_despesas_em_lote(db: Session, despesa_ids: Sequence[int]) -> int:
    """Exclui várias despesas em uma transação, recusando incluir despesas COMISSAO."""
    ids_unicos = list(dict.fromkeys(int(did) for did in despesa_ids))
    if not ids_unicos:
        raise RegraNegocioError("Selecione ao menos uma despesa para excluir em lote.")

    with transacao(db):
        despesas = list(db.execute(select(Despesa).where(Despesa.id.in_(ids_unicos))).scalars())
        mapa = {d.id: d for d in despesas}
        faltando = [did for did in ids_unicos if did not in mapa]
        if faltando:
            raise NaoEncontradoError(f"Despesa não encontrada (ID {faltando[0]}).")

        if any(d.tipo == TipoDespesa.COMISSAO.value for d in despesas):
            raise RegraNegocioError(
                "Despesas de comissão não podem ser excluídas em lote. "
                "Exclua-as individualmente para confirmar a reabertura do fechamento de comissão."
            )

        db.execute(delete(Despesa).where(Despesa.id.in_(ids_unicos)))
        db.flush()

    db.expire_all()
    return len(ids_unicos)
