"""Helpers internos do domínio de Vendas (resolução, estoque e reconciliação de parcelas)."""

from __future__ import annotations

from collections import Counter
import re
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.enums import MotivoEstoque, StatusEntrega, StatusParcela
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import (
    Cliente,
    Config,
    ContaBancaria,
    MovimentoEstoque,
    Parcela,
    Produto,
    Venda,
    VendaItem,
    Vendedor,
    vw_situacao_venda,
)
from app.services._vendas_modelos import ItemCalculado, ItemVendaEntrada, TotaisVenda, VendaEntrada
from app.services.estoque_ambar import movimentar_ambar_por_produto
from app.services.parcelas import ParcelaItem, gerar_parcelas, status_pagamento_exibicao, validar_parcelas
from app.util.datas import agora, formatar_pedido
from app.util.texto import normalizar

_ROTULOS_AVULSO = frozenset({"balcao / avulso", "balcao/avulso"})
_RE_CONFIRMACAO_PEDIDO = re.compile(r"^(?:PED[-\s]*)?0*(\d+)$")


def carregar_venda_completa(db: Session, venda_id: int) -> Venda:
    venda = db.execute(
        select(Venda)
        .options(selectinload(Venda.itens), selectinload(Venda.parcelas))
        .where(Venda.id == venda_id)
    ).scalar_one_or_none()
    if venda is None:
        raise NaoEncontradoError("Pedido não encontrado.")
    return venda


def compor_data_venda(valor: str | None, *, data_atual: str | None = None) -> tuple[str, str]:
    """Retorna (YYYY-MM-DD HH:MM:SS, YYYY-MM-DD) combinando data escolhida com hora de Brasília."""
    momento_atual = agora()
    if not valor:
        if data_atual:
            return data_atual[:19], data_atual[:10]
        return momento_atual, momento_atual[:10]
    if len(valor) == 10:
        if data_atual and data_atual[:10] == valor and len(data_atual) >= 19:
            return data_atual[:19], valor
        return f"{valor} {momento_atual[11:]}", valor
    return valor[:19], valor[:10]


def validar_confirmacao_exclusao(venda_numero: int, confirmacao_numero: str) -> None:
    """Exige confirmação explícita igual ao número do pedido (ex.: 'PED-0910' ou '910')."""
    texto = (confirmacao_numero or "").strip().upper()
    match = _RE_CONFIRMACAO_PEDIDO.match(texto)
    if not match or int(match.group(1)) != venda_numero:
        codigo = formatar_pedido(venda_numero)
        raise RegraNegocioError(
            f"Confirmação inválida. Digite {codigo} (ou {venda_numero}) para excluir este pedido.",
            campo="confirmacao_numero",
        )


def aplicar_entrega_edicao(venda: Venda, status_entrega: StatusEntrega | None) -> None:
    """Atualiza status_entrega e entregue_em apenas quando solicitado na edição."""
    if status_entrega is None or status_entrega.value == venda.status_entrega:
        return
    venda.status_entrega = status_entrega.value
    venda.entregue_em = agora() if status_entrega == StatusEntrega.ENTREGUE else None


def resolver_cliente(
    db: Session,
    cliente_id: int | None,
    cliente_nome: str | None,
) -> tuple[int | None, str | None]:
    """Resolve cliente conforme [DECISÃO 7]: ID explícito, reaproveitamento por norm() ou criação."""
    if cliente_id is not None:
        cli = db.get(Cliente, cliente_id)
        if cli is None:
            raise RegraNegocioError("Cliente selecionado não foi encontrado.", campo="cliente")
        return cli.id, None

    nome = (cliente_nome or "").strip()
    norm_nome = normalizar(nome)
    if not norm_nome or norm_nome in _ROTULOS_AVULSO:
        return None, None

    existente = db.execute(
        select(Cliente).where(func.norm(Cliente.nome) == norm_nome).limit(1)
    ).scalar_one_or_none()
    if existente is not None:
        return existente.id, None

    novo = Cliente(nome=nome)
    db.add(novo)
    db.flush()
    return novo.id, None


def resolver_vendedor(
    db: Session,
    vendedor_id: int | None,
    percentual_comissao: float | None,
    *,
    exigir_ativo: bool = True,
) -> tuple[int | None, float]:
    """Valida vendedor e resolve percentual de comissão (herda do vendedor se não sobrescrito)."""
    if vendedor_id is None:
        return None, float(percentual_comissao) if percentual_comissao is not None else 0.0
    vendedor = db.get(Vendedor, vendedor_id)
    if vendedor is None:
        raise RegraNegocioError("Vendedor selecionado não foi encontrado.", campo="vendedor_id")
    if exigir_ativo and not vendedor.ativo:
        raise RegraNegocioError(f"O vendedor '{vendedor.nome}' está inativo.", campo="vendedor_id")
    pct = vendedor.percentual_comissao if percentual_comissao is None else float(percentual_comissao)
    return vendedor.id, pct


def carregar_produtos_itens(
    db: Session,
    itens: Sequence[ItemVendaEntrada],
    *,
    permitir_inativos_ids: set[int] | None = None,
) -> tuple[dict[int, Produto], list[ItemVendaEntrada]]:
    """Valida produtos dos itens (ativos) e preenche preco_unit_cent padrão quando omitido."""
    if not itens:
        raise RegraNegocioError("Adicione pelo menos um produto à venda.", campo="itens")

    ids = list({it.produto_id for it in itens})
    produtos = {
        p.id: p for p in db.execute(select(Produto).where(Produto.id.in_(ids))).scalars()
    }
    permitidos = permitir_inativos_ids or set()
    itens_resolvidos: list[ItemVendaEntrada] = []

    for it in itens:
        prod = produtos.get(it.produto_id)
        if prod is None:
            raise RegraNegocioError(f"Produto #{it.produto_id} não encontrado.", campo="itens")
        if not prod.ativo and prod.id not in permitidos:
            raise RegraNegocioError(
                f"O produto '{prod.nome}' está inativo e não pode ser vendido.",
                campo="itens",
            )
        preco = prod.preco_cent if it.preco_unit_cent is None else it.preco_unit_cent
        itens_resolvidos.append(it.model_copy(update={"preco_unit_cent": preco}))

    return produtos, itens_resolvidos


def consumir_proximo_numero(db: Session) -> int:
    """Lê e incrementa config.proximo_numero_pedido dentro da transação atual."""
    cfg = db.get(Config, "proximo_numero_pedido")
    if cfg is None:
        cfg = Config(chave="proximo_numero_pedido", valor="2")
        db.add(cfg)
        db.flush()
        return 1
    numero = int(cfg.valor)
    cfg.valor = str(numero + 1)
    db.flush()
    return numero


def validar_conta(db: Session, conta_id: int | None) -> int | None:
    if conta_id is None:
        return None
    if db.get(ContaBancaria, conta_id) is None:
        raise RegraNegocioError("Conta bancária selecionada não foi encontrada.", campo="conta_id")
    return conta_id


def preparar_parcelas(dados: VendaEntrada, total_cent: int, data_venda_dia: str) -> list[ParcelaItem]:
    if dados.parcelas_customizadas is not None:
        return validar_parcelas(dados.parcelas_customizadas, total_cent)
    primeiro = dados.primeiro_vencimento or data_venda_dia
    return gerar_parcelas(total_cent, dados.qtd_parcelas, primeiro, dados.forma_pagamento)


def lancar_movimentos_itens(
    db: Session,
    itens: Sequence[VendaItem],
    *,
    motivo: MotivoEstoque,
    sinal: int,
    venda_id: int | None,
    observacao: str | None = None,
) -> None:
    for it in itens:
        db.add(
            MovimentoEstoque(
                produto_id=it.produto_id,
                quantidade=sinal * it.quantidade,
                motivo=motivo.value,
                venda_id=venda_id,
                observacao=observacao,
            )
        )
        mot_a = "VENDA" if motivo == MotivoEstoque.VENDA else "ESTORNO"
        movimentar_ambar_por_produto(db, it.produto_nome, sinal * it.quantidade, mot_a, venda_id=venda_id, observacao=observacao or "")


def validar_bloqueio_comissao_edicao(
    venda: Venda,
    totais: TotaisVenda,
    vendedor_id: int | None,
    pct_comissao: float,
) -> None:
    if venda.fechamento_comissao_id is None:
        return
    antiga = [
        (i.produto_id, i.quantidade, i.preco_unit_cent, i.desconto_cent)
        for i in sorted(venda.itens, key=lambda x: x.id)
    ]
    nova = [(i.produto_id, i.quantidade, i.preco_unit_cent, i.desconto_cent) for i in totais.itens]
    if (
        antiga != nova
        or venda.desconto_cent != totais.desconto_cent
        or venda.frete_cent != totais.frete_cent
        or venda.vendedor_id != vendedor_id
        or abs(venda.percentual_comissao - pct_comissao) > 1e-6
    ):
        raise RegraNegocioError(
            "Esta venda pertence a um fechamento de comissão. Reabra o fechamento antes de editar valores."
        )


def ajustar_estoque_edicao(db: Session, venda: Venda, novos_itens: Sequence[ItemCalculado]) -> None:
    """Lança movimentos de diferença (VENDA ou ESTORNO) ao editar itens de uma venda."""
    qtd_antes: Counter[int] = Counter()
    for it in venda.itens:
        qtd_antes[it.produto_id] += it.quantidade
    qtd_depois: Counter[int] = Counter()
    for it in novos_itens:
        qtd_depois[it.produto_id] += it.quantidade

    for pid in set(qtd_antes) | set(qtd_depois):
        delta = qtd_depois[pid] - qtd_antes[pid]
        if delta > 0:
            db.add(MovimentoEstoque(produto_id=pid, quantidade=-delta, motivo=MotivoEstoque.VENDA.value, venda_id=venda.id))
            p_ref = db.get(Produto, pid)
            if p_ref:
                movimentar_ambar_por_produto(db, p_ref.nome, -delta, "VENDA", venda_id=venda.id)
        elif delta < 0:
            db.add(MovimentoEstoque(produto_id=pid, quantidade=-delta, motivo=MotivoEstoque.ESTORNO.value, venda_id=venda.id))
            p_ref = db.get(Produto, pid)
            if p_ref:
                movimentar_ambar_por_produto(db, p_ref.nome, -delta, "ESTORNO", venda_id=venda.id)


def substituir_itens_venda(
    db: Session,
    venda: Venda,
    itens_calc: Sequence[ItemCalculado],
    produtos: dict[int, Produto],
) -> None:
    custo_anterior = {i.produto_id: i.custo_unit_cent for i in venda.itens}
    for it in list(venda.itens):
        db.delete(it)
    db.flush()
    for it in itens_calc:
        prod = produtos[it.produto_id]
        db.add(
            VendaItem(
                venda_id=venda.id,
                produto_id=prod.id,
                produto_nome=prod.nome,
                quantidade=it.quantidade,
                preco_unit_cent=it.preco_unit_cent,
                custo_unit_cent=custo_anterior.get(prod.id, prod.custo_cent),
                desconto_cent=it.desconto_cent,
                subtotal_cent=it.subtotal_cent,
            )
        )


def reconciliar_parcelas_edicao(
    db: Session,
    venda: Venda,
    dados: VendaEntrada,
    total_novo_cent: int,
    data_venda_dia: str,
) -> None:
    """Preserva parcelas PAGAS, substitui PENDENTES pelo saldo restante e renumera por vencimento."""
    pagas = [p for p in venda.parcelas if p.status == StatusParcela.PAGO.value]
    pendentes = [p for p in venda.parcelas if p.status != StatusParcela.PAGO.value]
    soma_pagas = sum(p.valor_cent for p in pagas)
    if soma_pagas > total_novo_cent:
        raise RegraNegocioError("Estorne um pagamento antes de reduzir o valor.")
    restante = total_novo_cent - soma_pagas

    for p in pendentes:
        db.delete(p)
    db.flush()

    novas_pendentes: list[ParcelaItem] = []
    if restante > 0 or not pagas:
        if dados.parcelas_customizadas is not None:
            novas_pendentes = validar_parcelas(dados.parcelas_customizadas, restante)
        else:
            novas_pendentes = gerar_parcelas(
                restante, dados.qtd_parcelas, dados.primeiro_vencimento or data_venda_dia, dados.forma_pagamento
            )

    for idx, p in enumerate(pagas, start=1):
        p.total_parcelas = 10000 + idx
        p.numero = 10000 + idx
    db.flush()

    for p_item in novas_pendentes:
        nova = Parcela(
            venda_id=venda.id, despesa_id=None,
            numero=20000 + p_item.numero, total_parcelas=20000 + p_item.numero,
            valor_cent=p_item.valor_cent, vencimento=p_item.vencimento,
            forma_pagamento=p_item.forma_pagamento, status=StatusParcela.PENDENTE.value,
            pago_em=None, conta_id=None,
        )
        db.add(nova)
        pagas.append(nova)
    db.flush()

    todas = sorted(pagas, key=lambda p: (p.vencimento, p.id))
    for idx, p in enumerate(todas, start=1):
        p.numero = idx
        p.total_parcelas = len(todas)


def persistir_itens_parcelas_criacao(
    db: Session,
    venda_id: int,
    itens_calc: Sequence[ItemCalculado],
    produtos: dict[int, Produto],
    parcelas_planejadas: Sequence[ParcelaItem],
    *,
    recebido_agora: bool,
    data_venda_dia: str,
    conta_id: int | None,
) -> None:
    """Insere venda_itens, movimentos VENDA e parcelas de uma venda recém-criada."""
    for it in itens_calc:
        prod = produtos[it.produto_id]
        db.add(
            VendaItem(
                venda_id=venda_id, produto_id=prod.id, produto_nome=prod.nome,
                quantidade=it.quantidade, preco_unit_cent=it.preco_unit_cent,
                custo_unit_cent=prod.custo_cent, desconto_cent=it.desconto_cent,
                subtotal_cent=it.subtotal_cent,
            )
        )
        db.add(
            MovimentoEstoque(
                produto_id=prod.id, quantidade=-it.quantidade,
                motivo=MotivoEstoque.VENDA.value, venda_id=venda_id,
            )
        )
        movimentar_ambar_por_produto(db, prod.nome, -it.quantidade, "VENDA", venda_id=venda_id)

    total_n = len(parcelas_planejadas)
    for idx, parc in enumerate(parcelas_planejadas, start=1):
        paga = bool(recebido_agora and parc.vencimento <= data_venda_dia)
        db.add(
            Parcela(
                venda_id=venda_id, despesa_id=None, numero=idx, total_parcelas=total_n,
                valor_cent=parc.valor_cent, vencimento=parc.vencimento,
                forma_pagamento=parc.forma_pagamento,
                status=StatusParcela.PAGO.value if paga else StatusParcela.PENDENTE.value,
                pago_em=data_venda_dia if paga else None,
                conta_id=conta_id if paga else None,
            )
        )


def carregar_situacao_venda(db: Session, venda: Venda, qtd_parcelas: int) -> dict[str, object]:
    sit_row = db.execute(
        select(vw_situacao_venda).where(vw_situacao_venda.c.venda_id == venda.id)
    ).mappings().one_or_none()
    situacao = dict(sit_row) if sit_row else {
        "venda_id": venda.id, "qtd_parcelas": qtd_parcelas, "qtd_pagas": 0,
        "pago_cent": 0, "aberto_cent": venda.total_cent, "proximo_vencimento": None,
        "status_pagamento": "CANCELADO" if venda.status == "CANCELADA" else "PENDENTE",
    }
    situacao["status_exibicao"] = status_pagamento_exibicao(
        situacao["status_pagamento"], situacao.get("proximo_vencimento")
    )
    return situacao
