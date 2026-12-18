"""Helpers da camada de rotas da Central de Pedidos (filtros, contexto de edição e OOB)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import CanalVenda, FormaPagamento, StatusEntrega, StatusParcela
from app.models import ContaBancaria, Produto, Vendedor
from app.services._validacao import LIMITE_PADRAO
from app.services.vendas import VendasFiltro, obter_linha_venda, obter_venda_detalhada
from app.util.datas import hoje
from app.web import centavos_input, opcoes_select, render, toast

OPCOES_STATUS_PAGAMENTO: list[tuple[str, str]] = [
    ("TODOS", "Pagamento: Todos"),
    ("PENDENTE", "Pendente"),
    ("PARCIAL", "Parcial"),
    ("PAGO", "Pago"),
    ("ATRASADO", "Atrasado"),
    ("CANCELADO", "Cancelado"),
]

OPCOES_STATUS_ENTREGA: list[tuple[str, str]] = [
    ("TODOS", "Entrega: Todos"),
    ("A_ENTREGAR", "A entregar"),
    ("ENTREGUE", "Entregue"),
]

OPCOES_STATUS_PRODUCAO: list[tuple[str, str]] = [
    ("TODOS", "Produção: Todos"),
    ("A_PRODUZIR", "A produzir"),
    ("EM_PRODUCAO", "Em produção"),
    ("PRONTO", "Pronto"),
]

OPCOES_CANAL: list[tuple[str, str]] = [
    ("TODOS", "Canal: Todos"),
    ("PRESENCIAL", "Presencial"),
    ("WHATSAPP", "WhatsApp"),
    ("SITE", "Site (Nuvemshop)"),
    ("MARKETPLACE", "Marketplace"),
]


def parse_vendedor_filtro(valor: str | None) -> int | None:
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return int(texto)
    except ValueError:
        return None


def url_proxima_pagina(filtros: VendasFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {
        "q": filtros.busca,
        "inicio": filtros.inicio,
        "fim": filtros.fim,
        "status_pagamento": filtros.status_pagamento if filtros.status_pagamento != "TODOS" else "",
        "status_entrega": filtros.status_entrega if filtros.status_entrega != "TODOS" else "",
        "status_producao": filtros.status_producao if filtros.status_producao != "TODOS" else "",
        "vendedor_id": "" if filtros.vendedor_id is None else str(filtros.vendedor_id),
        "canal": filtros.canal if filtros.canal != "TODOS" else "",
        "offset": proximo,
    }
    limpos = {k: v for k, v in params.items() if v != ""}
    return f"/pedidos/linhas?{urlencode(limpos)}"


def listar_contas_ativas(db: Session) -> list[ContaBancaria]:
    return list(
        db.execute(
            select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))
        ).scalars()
    )


def listar_vendedores_filtro(db: Session) -> list[Vendedor]:
    return list(
        db.execute(select(Vendedor).order_by(Vendedor.ativo.desc(), func.norm(Vendedor.nome))).scalars()
    )


def erro_json_htmx(mensagem: str, status: int = 422) -> Response:
    resp = JSONResponse({"erro": mensagem}, status_code=status)
    return toast(resp, mensagem, tipo="erro")


def _alvo_detalhe(request: Request, em_painel: bool | None = None) -> tuple[str, bool]:
    eh_painel = (
        em_painel
        if em_painel is not None
        else request.headers.get("HX-Target", "").strip() == "pedido-detalhe-painel"
    )
    return ("#pedido-detalhe-painel" if eh_painel else "#offcanvas-conteudo"), eh_painel


def render_detalhe_com_linha(
    request: Request,
    db: Session,
    venda_id: int,
    *,
    incluir_linha_oob: bool = True,
    em_painel: bool | None = None,
) -> Response:
    detalhe = obter_venda_detalhada(db, venda_id)
    linha_oob = obter_linha_venda(db, venda_id) if incluir_linha_oob else None
    contas = listar_contas_ativas(db)
    alvo, eh_painel = _alvo_detalhe(request, em_painel)
    return render(
        request,
        "pedidos/_detalhe.html",
        {
            "detalhe": detalhe,
            "linha_oob": linha_oob,
            "contas": contas,
            "data_hoje": hoje().isoformat(),
            "alvo_detalhe": alvo,
            "em_painel": eh_painel,
            "selecionado_id": venda_id if eh_painel else None,
        },
    )


def contexto_detalhe_inicial(
    db: Session, itens: list[dict[str, Any]], selecionado_raw: str = ""
) -> dict[str, Any]:
    sel_id = parse_vendedor_filtro(selecionado_raw)
    ids = [it["venda"].id for it in itens]
    alvo_id = sel_id if (sel_id in ids) else (ids[0] if ids else None)
    if alvo_id is None:
        return {"selecionado_id": None, "detalhe": None, "contas": [], "data_hoje": hoje().isoformat(), "alvo_detalhe": "#pedido-detalhe-painel", "em_painel": True}
    return {
        "selecionado_id": alvo_id,
        "detalhe": obter_venda_detalhada(db, alvo_id),
        "contas": listar_contas_ativas(db),
        "data_hoje": hoje().isoformat(),
        "alvo_detalhe": "#pedido-detalhe-painel",
        "em_painel": True,
    }


def montar_contexto_edicao(db: Session, venda_id: int) -> dict[str, Any]:
    """Prepara contexto e payload JSON inicial para o modal de edição completa do pedido."""
    detalhe = obter_venda_detalhada(db, venda_id)
    venda = detalhe["venda"]
    vendedores = list(
        db.execute(
            select(Vendedor)
            .where((Vendedor.ativo == 1) | (Vendedor.id == venda.vendedor_id))
            .order_by(func.norm(Vendedor.nome))
        ).scalars()
    )
    produtos_inativos = [
        {
            "id": p.id,
            "codigo": p.codigo,
            "nome": p.nome,
            "inspiracao": p.inspiracao or "",
            "genero": p.genero,
            "preco_cent": p.preco_cent,
            "estoque": p.estoque,
            "estoque_minimo": p.estoque_minimo,
            "ativo": False,
        }
        for p in detalhe["produtos_por_id"].values()
        if not p.ativo
    ]

    parcelas_pagas = [p for p in detalhe["parcelas"] if p.status == StatusParcela.PAGO.value]
    parcelas_pendentes = [p for p in detalhe["parcelas"] if p.status == StatusParcela.PENDENTE.value]
    valor_ja_pago_cent = sum(p.valor_cent for p in parcelas_pagas)

    itens_iniciais = []
    for idx, it in enumerate(detalhe["itens"], start=1):
        prod = detalhe["produtos_por_id"].get(it.produto_id)
        itens_iniciais.append(
            {
                "chave": idx,
                "produto_id": it.produto_id,
                "codigo": prod.codigo if prod else f"#{it.produto_id}",
                "nome": it.produto_nome,
                "estoque_atual": prod.estoque if prod else 0,
                "estoque_minimo": prod.estoque_minimo if prod else 0,
                "qtd_original": it.quantidade,
                "quantidade": it.quantidade,
                "preco_unit": centavos_input(it.preco_unit_cent),
                "desconto_tipo": "VALOR",
                "desconto_valor": centavos_input(it.desconto_cent) if it.desconto_cent > 0 else "",
                "subtotal_fmt": "",
            }
        )

    pendentes_iniciais = [
        {
            "valor": centavos_input(p.valor_cent),
            "vencimento": p.vencimento,
            "forma_pagamento": p.forma_pagamento,
        }
        for p in parcelas_pendentes
    ]

    pct_str = f"{venda.percentual_comissao:g}".replace(".", ",") if venda.vendedor_id else ""
    cfg_js = {
        "vendaId": venda.id,
        "bloqueadoComissao": venda.fechamento_comissao_id is not None,
        "dataVenda": venda.data_venda[:10],
        "clienteId": str(venda.cliente_id) if venda.cliente_id else "",
        "clienteNome": detalhe["cliente_nome"] if (venda.cliente_id or venda.cliente_nome_avulso) else "",
        "vendedorId": str(venda.vendedor_id) if venda.vendedor_id else "",
        "percentualComissao": pct_str,
        "statusEntrega": venda.status_entrega,
        "observacoes": venda.observacoes or "",
        "descontoGeralValor": centavos_input(venda.desconto_cent) if venda.desconto_cent > 0 else "",
        "frete": centavos_input(venda.frete_cent) if venda.frete_cent > 0 else "",
        "formaPagamento": venda.forma_pagamento,
        "valorJaPagoCent": valor_ja_pago_cent,
        "primeiroVencimento": (
            parcelas_pendentes[0].vencimento if parcelas_pendentes else venda.data_venda[:10]
        ),
        "itens": itens_iniciais,
        "parcelasPendentes": pendentes_iniciais,
        "produtosExtras": produtos_inativos,
        "formasOpcoes": opcoes_select(FormaPagamento),
    }

    return {
        "detalhe": detalhe,
        "vendedores": vendedores,
        "parcelas_pagas": parcelas_pagas,
        "valor_ja_pago_cent": valor_ja_pago_cent,
        "bloqueado_comissao": venda.fechamento_comissao_id is not None,
        "formas_pagamento": opcoes_select(FormaPagamento),
        "opcoes_entrega": opcoes_select(StatusEntrega),
        "cfg_json": json.dumps(cfg_js, ensure_ascii=False),
    }


def montar_contexto_canal_taxa(
    db: Session,
    venda_id: int,
    *,
    form: dict[str, Any] | None = None,
    erro: str = "",
) -> dict[str, Any]:
    """Prepara contexto do modal 'Site / Taxa' para vincular canal e taxa de plataforma."""
    detalhe = obter_venda_detalhada(db, venda_id)
    venda = detalhe["venda"]
    pendentes = [p for p in detalhe["parcelas"] if p.status == StatusParcela.PENDENTE.value]
    pagas = [p for p in detalhe["parcelas"] if p.status == StatusParcela.PAGO.value]
    ultima_paga = pagas[-1] if pagas else None
    taxa_desp = detalhe["taxa_despesa"]
    taxa_cent = detalhe["taxa_cent"]

    data_padrao = (
        (taxa_desp.data_compra if taxa_desp else None)
        or (ultima_paga.pago_em if ultima_paga and ultima_paga.pago_em else None)
        or hoje().isoformat()
    )
    conta_padrao = (
        (taxa_desp.conta_id if taxa_desp else None)
        or (ultima_paga.conta_id if ultima_paga else None)
    )
    canal_padrao = (
        CanalVenda.SITE.value
        if venda.canal == CanalVenda.PRESENCIAL.value and taxa_cent == 0
        else venda.canal
    )

    dados_form = form or {
        "canal": canal_padrao,
        "pedido_externo": venda.pedido_externo or "",
        "taxa": centavos_input(taxa_cent) if taxa_cent > 0 else "",
        "liquido": centavos_input(max(0, venda.total_cent - taxa_cent)),
        "quitar_pendentes": bool(pendentes),
        "pago_em": data_padrao,
        "conta_id": str(conta_padrao) if conta_padrao else "",
    }
    return {
        "detalhe": detalhe,
        "tem_pendentes": bool(pendentes),
        "qtd_pendentes": len(pendentes),
        "contas": listar_contas_ativas(db),
        "opcoes_canal": opcoes_select(CanalVenda),
        "form": dados_form,
        "erro": erro,
    }


def calcular_taxa_do_form(total_cent: int, taxa: str, liquido: str, modo_valor: str) -> int:
    """Calcula a taxa em centavos a partir do campo alterado pelo usuário (líquido ou taxa)."""
    from app.erros import RegraNegocioError
    from app.services._validacao import converter_centavos
    from app.util.dinheiro import brl

    if modo_valor.strip().lower() == "liquido" and liquido.strip():
        liq_cent = converter_centavos(liquido, padrao_zero=True)
        if liq_cent > total_cent:
            raise RegraNegocioError(
                f"O líquido recebido ({brl(liq_cent)}) não pode ser maior que o total do pedido ({brl(total_cent)})."
            )
        return total_cent - liq_cent
    return converter_centavos(taxa, padrao_zero=True)
