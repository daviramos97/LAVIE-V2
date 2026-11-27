"""Regras de negócio de Vendas — cálculos e ciclo de vida completo (PROJETO §8.3)."""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import FormaPagamento, MotivoEstoque, StatusEntrega, StatusParcela, StatusVenda
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import Cliente, Config, ContaBancaria, Produto, Venda, Vendedor
from app.services._vendas_aux import (
    ajustar_estoque_edicao, carregar_produtos_itens, carregar_situacao_venda,
    carregar_venda_completa, compor_data_venda, consumir_proximo_numero,
    lancar_movimentos_itens, persistir_itens_parcelas_criacao, preparar_parcelas,
    reconciliar_parcelas_edicao, resolver_cliente, resolver_vendedor,
    substituir_itens_venda, validar_bloqueio_comissao_edicao, validar_conta,
)
from app.services._vendas_modelos import ItemCalculado, ItemVendaEntrada, TotaisVenda, VendaEntrada
from app.util.datas import agora
from app.util.dinheiro import aplicar_percentual, brl

FORMAS_RECEBIDO_PADRAO: frozenset[str] = frozenset(
    {
        FormaPagamento.PIX.value,
        FormaPagamento.DINHEIRO.value,
        FormaPagamento.CARTAO_DEBITO.value,
    }
)


def calcular_totais(
    itens: Sequence[ItemVendaEntrada | dict[str, Any]],
    desconto_geral_cent: int = 0,
    frete_cent: int = 0,
    *,
    desconto_geral_pct: float | None = None,
) -> TotaisVenda:
    """Única fonte da verdade para subtotal, desconto, frete e total de uma venda."""
    calculados: list[ItemCalculado] = []
    subtotal_cent = 0

    for item_bruto in itens:
        item = (
            item_bruto
            if isinstance(item_bruto, ItemVendaEntrada)
            else ItemVendaEntrada.model_validate(item_bruto)
        )
        if item.quantidade < 1:
            raise RegraNegocioError("A quantidade de cada item deve ser pelo menos 1.", campo="itens")
        if item.preco_unit_cent is None or item.preco_unit_cent < 0:
            raise RegraNegocioError("Preço unitário do item não pode ser negativo.", campo="itens")

        bruto = item.quantidade * item.preco_unit_cent
        if item.desconto_pct is not None and item.desconto_pct > 0:
            if item.desconto_pct > 100:
                raise RegraNegocioError("O desconto percentual do item não pode passar de 100%.", campo="itens")
            desc_item = aplicar_percentual(bruto, item.desconto_pct)
        else:
            desc_item = item.desconto_cent

        if desc_item < 0:
            raise RegraNegocioError("O desconto do item não pode ser negativo.", campo="itens")
        if desc_item > bruto:
            raise RegraNegocioError(
                f"O desconto do item ({brl(desc_item)}) não pode ser maior que o valor do item ({brl(bruto)}).",
                campo="itens",
            )

        sub_item = bruto - desc_item
        subtotal_cent += sub_item
        calculados.append(
            ItemCalculado(item.produto_id, item.quantidade, item.preco_unit_cent, bruto, desc_item, sub_item)
        )

    if desconto_geral_pct is not None:
        if desconto_geral_pct < 0 or desconto_geral_pct > 100:
            raise RegraNegocioError("Desconto geral percentual deve estar entre 0% e 100%.", campo="desconto")
        desconto_cent = aplicar_percentual(subtotal_cent, desconto_geral_pct)
    else:
        desconto_cent = int(desconto_geral_cent)

    if desconto_cent < 0:
        raise RegraNegocioError("Desconto geral não pode ser negativo.", campo="desconto")
    if desconto_cent > subtotal_cent:
        raise RegraNegocioError(
            f"O desconto ({brl(desconto_cent)}) não pode ser maior que o subtotal ({brl(subtotal_cent)}).",
            campo="desconto",
        )
    if frete_cent < 0:
        raise RegraNegocioError("O frete não pode ser negativo.", campo="frete")

    total_cent = subtotal_cent - desconto_cent + int(frete_cent)
    return TotaisVenda(calculados, subtotal_cent, desconto_cent, int(frete_cent), total_cent)


def criar_venda(db: Session, dados: VendaEntrada) -> Venda:
    """Cria venda, itens, parcelas e baixas de estoque em uma única transação atômica."""
    data_venda_str, data_venda_dia = compor_data_venda(dados.data_venda)

    with transacao(db):
        produtos, itens_resolvidos = carregar_produtos_itens(db, dados.itens)
        totais = calcular_totais(
            itens_resolvidos,
            desconto_geral_cent=dados.desconto_geral_cent,
            frete_cent=dados.frete_cent,
            desconto_geral_pct=dados.desconto_geral_pct,
        )
        vendedor_id, pct_comissao = resolver_vendedor(db, dados.vendedor_id, dados.percentual_comissao)
        conta_id = validar_conta(db, dados.conta_id)
        parcelas_planejadas = preparar_parcelas(dados, totais.total_cent, data_venda_dia)
        cliente_id, cliente_avulso = resolver_cliente(db, dados.cliente_id, dados.cliente_nome)
        numero = consumir_proximo_numero(db)

        venda = Venda(
            numero=numero,
            data_venda=data_venda_str,
            cliente_id=cliente_id,
            cliente_nome_avulso=cliente_avulso,
            vendedor_id=vendedor_id,
            percentual_comissao=pct_comissao,
            subtotal_cent=totais.subtotal_cent,
            desconto_cent=totais.desconto_cent,
            frete_cent=totais.frete_cent,
            total_cent=totais.total_cent,
            forma_pagamento=dados.forma_pagamento.value,
            status=StatusVenda.ATIVA.value,
            status_entrega=StatusEntrega.A_ENTREGAR.value,
            observacoes=dados.observacoes,
        )
        db.add(venda)
        db.flush()
        persistir_itens_parcelas_criacao(
            db, venda.id, totais.itens, produtos, parcelas_planejadas,
            recebido_agora=dados.recebido_agora, data_venda_dia=data_venda_dia, conta_id=conta_id,
        )
        db.flush()

    db.expire_all()
    db.refresh(venda)
    return venda


def obter_venda_detalhada(db: Session, venda_id: int) -> dict[str, Any]:
    """Carrega venda com cliente, vendedor, itens, parcelas e linha de vw_situacao_venda."""
    venda = carregar_venda_completa(db, venda_id)
    cliente = db.get(Cliente, venda.cliente_id) if venda.cliente_id else None
    vendedor = db.get(Vendedor, venda.vendedor_id) if venda.vendedor_id else None
    itens = sorted(venda.itens, key=lambda i: i.id)
    parcelas = sorted(venda.parcelas, key=lambda p: p.numero)

    prod_ids = {i.produto_id for i in itens}
    produtos_por_id = (
        {p.id: p for p in db.execute(select(Produto).where(Produto.id.in_(prod_ids))).scalars()}
        if prod_ids else {}
    )
    conta_ids = {p.conta_id for p in parcelas if p.conta_id is not None}
    contas_por_id = (
        {c.id: c for c in db.execute(select(ContaBancaria).where(ContaBancaria.id.in_(conta_ids))).scalars()}
        if conta_ids else {}
    )

    situacao = carregar_situacao_venda(db, venda, len(parcelas))
    cfg_empresa = db.get(Config, "empresa_nome")

    return {
        "venda": venda,
        "cliente": cliente,
        "cliente_nome": cliente.nome if cliente else (venda.cliente_nome_avulso or "Balcão / Avulso"),
        "vendedor": vendedor,
        "vendedor_nome": vendedor.nome if vendedor else None,
        "itens": itens,
        "parcelas": parcelas,
        "produtos_por_id": produtos_por_id,
        "contas_por_id": contas_por_id,
        "situacao": situacao,
        "empresa_nome": cfg_empresa.valor if cfg_empresa else "La Vie en Parfum",
    }


def alternar_entrega(db: Session, venda_id: int) -> Venda:
    """Alterna status de entrega (A_ENTREGAR <-> ENTREGUE) em uma venda ativa."""
    venda = db.get(Venda, venda_id)
    if venda is None:
        raise NaoEncontradoError("Pedido não encontrado.")
    if venda.status == StatusVenda.CANCELADA.value:
        raise RegraNegocioError("Não é possível alterar a entrega de uma venda cancelada.")

    with transacao(db):
        entregue = venda.status_entrega == StatusEntrega.ENTREGUE.value
        venda.status_entrega = StatusEntrega.A_ENTREGAR.value if entregue else StatusEntrega.ENTREGUE.value
        venda.entregue_em = None if entregue else agora()
        venda.atualizado_em = agora()
        db.flush()
    return venda


def cancelar_venda(db: Session, venda_id: int) -> Venda:
    """Cancela venda ativa: lança ESTORNO de estoque e cancela todas as parcelas."""
    venda = carregar_venda_completa(db, venda_id)
    if venda.status == StatusVenda.CANCELADA.value:
        raise RegraNegocioError("Esta venda já está cancelada.")
    if venda.fechamento_comissao_id is not None:
        raise RegraNegocioError("Reabra o fechamento de comissão antes de cancelar esta venda.")

    with transacao(db):
        momento = agora()
        venda.status = StatusVenda.CANCELADA.value
        venda.cancelada_em = momento
        venda.atualizado_em = momento
        lancar_movimentos_itens(
            db, venda.itens, motivo=MotivoEstoque.ESTORNO, sinal=1,
            venda_id=venda.id, observacao="Estorno por cancelamento da venda",
        )
        for parc in venda.parcelas:
            parc.status = StatusParcela.CANCELADO.value
            parc.pago_em = None
            parc.conta_id = None
        db.flush()

    db.expire_all()
    db.refresh(venda)
    return venda


def reverter_cancelamento(db: Session, venda_id: int) -> Venda:
    """Reativa uma venda cancelada: baixa estoque novamente e reabre parcelas como PENDENTE."""
    venda = carregar_venda_completa(db, venda_id)
    if venda.status != StatusVenda.CANCELADA.value:
        raise RegraNegocioError("Esta venda não está cancelada.")

    with transacao(db):
        venda.status = StatusVenda.ATIVA.value
        venda.cancelada_em = None
        venda.atualizado_em = agora()
        lancar_movimentos_itens(
            db, venda.itens, motivo=MotivoEstoque.VENDA, sinal=-1,
            venda_id=venda.id, observacao="Reativação de venda cancelada",
        )
        for parc in venda.parcelas:
            parc.status = StatusParcela.PENDENTE.value
            parc.pago_em = None
        db.flush()

    db.expire_all()
    db.refresh(venda)
    return venda


def excluir_venda(db: Session, venda_id: int) -> None:
    """Exclui venda; se ativa, lança ESTORNO antes da exclusão em cascata."""
    venda = carregar_venda_completa(db, venda_id)
    if venda.fechamento_comissao_id is not None:
        raise RegraNegocioError("Reabra o fechamento de comissão antes de excluir esta venda.")

    with transacao(db):
        if venda.status == StatusVenda.ATIVA.value:
            lancar_movimentos_itens(
                db, venda.itens, motivo=MotivoEstoque.ESTORNO, sinal=1,
                venda_id=None, observacao=f"Estorno por exclusão do pedido #{venda.numero:04d}",
            )
        db.execute(delete(Venda).where(Venda.id == venda.id))
        db.flush()

    db.expire_all()


def editar_venda(db: Session, venda_id: int, dados: VendaEntrada) -> Venda:
    """Edita venda ativa preservando parcelas pagas e ajustando estoque por diferença."""
    venda = carregar_venda_completa(db, venda_id)
    if venda.status == StatusVenda.CANCELADA.value:
        raise RegraNegocioError("Venda cancelada não pode ser editada. Reverta o cancelamento antes.")

    data_venda_str, data_venda_dia = compor_data_venda(dados.data_venda or venda.data_venda)
    ids_existentes = {i.produto_id for i in venda.itens}

    with transacao(db):
        produtos, itens_resolvidos = carregar_produtos_itens(db, dados.itens, permitir_inativos_ids=ids_existentes)
        totais = calcular_totais(
            itens_resolvidos,
            desconto_geral_cent=dados.desconto_geral_cent,
            frete_cent=dados.frete_cent,
            desconto_geral_pct=dados.desconto_geral_pct,
        )
        vendedor_id, pct_comissao = resolver_vendedor(
            db, dados.vendedor_id, dados.percentual_comissao, exigir_ativo=False
        )
        validar_bloqueio_comissao_edicao(venda, totais, vendedor_id, pct_comissao)
        ajustar_estoque_edicao(db, venda, totais.itens)
        reconciliar_parcelas_edicao(db, venda, dados, totais.total_cent, data_venda_dia)
        substituir_itens_venda(db, venda, totais.itens, produtos)

        cliente_id, cliente_avulso = resolver_cliente(db, dados.cliente_id, dados.cliente_nome)
        venda.data_venda = data_venda_str
        venda.cliente_id = cliente_id
        venda.cliente_nome_avulso = cliente_avulso
        venda.vendedor_id = vendedor_id
        venda.percentual_comissao = pct_comissao
        venda.subtotal_cent = totais.subtotal_cent
        venda.desconto_cent = totais.desconto_cent
        venda.frete_cent = totais.frete_cent
        venda.total_cent = totais.total_cent
        venda.forma_pagamento = dados.forma_pagamento.value
        venda.observacoes = dados.observacoes
        venda.atualizado_em = agora()
        db.flush()

    db.expire_all()
    db.refresh(venda)
    return venda


def proximo_numero_pedido_previa(db: Session) -> int:
    """Lê o próximo número de pedido apenas para exibição prévia no PDV (não incrementa)."""
    cfg = db.get(Config, "proximo_numero_pedido")
    return int(cfg.valor) if cfg is not None else 1


__all__ = [
    "FORMAS_RECEBIDO_PADRAO", "ItemCalculado", "ItemVendaEntrada", "TotaisVenda",
    "VendaEntrada", "alternar_entrega", "calcular_totais", "cancelar_venda",
    "criar_venda", "editar_venda", "excluir_venda", "obter_venda_detalhada",
    "proximo_numero_pedido_previa", "reverter_cancelamento",
]
