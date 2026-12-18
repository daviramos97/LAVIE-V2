"""Consultas filtradas, paginação e resumo da Central de Pedidos (PROJETO §8.3)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import String, cast, exists, func, or_, select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusEntrega, StatusVenda
from app.erros import NaoEncontradoError
from app.models import Cliente, Config, ContaBancaria, Despesa, Produto, Venda, VendaItem, Vendedor, vw_situacao_venda
from app.services._vendas_aux import carregar_situacao_venda, carregar_venda_completa
from app.services._vendas_canal import carregar_taxas_vendas
from app.services._vendas_modelos import ResumoVendas, VendasFiltro
from app.services.parcelas import status_pagamento_exibicao
from app.util.datas import agora, hoje
from app.util.dinheiro import aplicar_percentual
from app.util.texto import normalizar

_RE_NUMERO_PEDIDO = re.compile(r"^(?:ped[-\s]*)?0*(\d+)$")


def normalizar_filtros_vendas(filtros: VendasFiltro | dict[str, Any] | None) -> VendasFiltro:
    """Aceita VendasFiltro, dict ou None e devolve um VendasFiltro normalizado."""
    if isinstance(filtros, VendasFiltro):
        return filtros
    if not filtros:
        return VendasFiltro()

    busca = str(filtros.get("busca") or filtros.get("q") or "").strip()
    inicio = str(filtros.get("inicio") or "").strip()
    fim = str(filtros.get("fim") or "").strip()
    st_pgto = str(filtros.get("status_pagamento") or "TODOS").strip().upper() or "TODOS"
    st_ent = str(filtros.get("status_entrega") or "TODOS").strip().upper() or "TODOS"
    st_prod = str(filtros.get("status_producao") or "TODOS").strip().upper() or "TODOS"
    canal = str(filtros.get("canal") or "TODOS").strip().upper() or "TODOS"
    vend_raw = filtros.get("vendedor_id")
    vendedor_id: int | None = None
    if vend_raw is not None and str(vend_raw).strip() != "":
        try:
            vendedor_id = int(str(vend_raw).strip())
        except ValueError:
            vendedor_id = None

    return VendasFiltro(
        busca=busca,
        inicio=inicio,
        fim=fim,
        status_pagamento=st_pgto,
        status_entrega=st_ent,
        status_producao=st_prod,
        vendedor_id=vendedor_id,
        canal=canal,
    )


def _aplicar_filtros(stmt: Any, filtros: VendasFiltro, hoje_iso: str) -> Any:
    norm_q = normalizar(filtros.busca)
    if norm_q:
        padrao = f"%{norm_q}%"
        condicoes = [
            func.norm(Cliente.nome).like(padrao),
            func.norm(Venda.cliente_nome_avulso).like(padrao),
            func.norm(Vendedor.nome).like(padrao),
            func.norm(Venda.pedido_externo).like(padrao),
            func.printf("ped-%04d", Venda.numero).like(padrao),
            exists(
                select(1)
                .select_from(VendaItem)
                .outerjoin(Produto, Produto.id == VendaItem.produto_id)
                .where(
                    VendaItem.venda_id == Venda.id,
                    or_(
                        func.norm(VendaItem.produto_nome).like(padrao),
                        func.norm(Produto.nome).like(padrao),
                        func.norm(Produto.codigo).like(padrao),
                    ),
                )
            ),
        ]
        m_num = _RE_NUMERO_PEDIDO.match(norm_q)
        if m_num:
            condicoes.append(Venda.numero == int(m_num.group(1)))
        if norm_q.isdigit():
            condicoes.append(cast(Venda.numero, String).like(f"%{norm_q}%"))
        stmt = stmt.where(or_(*condicoes))

    inicio = filtros.inicio.strip()[:10]
    if inicio:
        stmt = stmt.where(Venda.data_venda >= inicio)

    fim = filtros.fim.strip()[:10]
    if fim:
        stmt = stmt.where(Venda.data_venda <= f"{fim} 23:59:59")

    st_pgto = (filtros.status_pagamento or "TODOS").strip().upper()
    if st_pgto == "ATRASADO":
        stmt = stmt.where(
            vw_situacao_venda.c.status_pagamento.in_(("PENDENTE", "PARCIAL")),
            vw_situacao_venda.c.proximo_vencimento.is_not(None),
            vw_situacao_venda.c.proximo_vencimento < hoje_iso,
        )
    elif st_pgto in ("PENDENTE", "PARCIAL", "PAGO", "CANCELADO"):
        stmt = stmt.where(vw_situacao_venda.c.status_pagamento == st_pgto)

    st_ent = (filtros.status_entrega or "TODOS").strip().upper()
    if st_ent in ("A_ENTREGAR", "ENTREGUE"):
        stmt = stmt.where(Venda.status_entrega == st_ent)

    st_prod = (filtros.status_producao or "TODOS").strip().upper()
    if st_prod in ("PRONTO", "A_PRODUZIR", "EM_PRODUCAO"):
        stmt = stmt.where(Venda.status_producao == st_prod)

    if filtros.vendedor_id is not None:
        if filtros.vendedor_id == 0:
            stmt = stmt.where(Venda.vendedor_id.is_(None))
        elif filtros.vendedor_id > 0:
            stmt = stmt.where(Venda.vendedor_id == filtros.vendedor_id)

    canal = (filtros.canal or "TODOS").strip().upper()
    if canal in ("PRESENCIAL", "WHATSAPP", "SITE", "MARKETPLACE"):
        stmt = stmt.where(Venda.canal == canal)

    return stmt


def _carregar_itens_em_lote(db: Session, venda_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Carrega produtos de toda a página em 1 única consulta (evita N+1)."""
    if not venda_ids:
        return {}
    rows = db.execute(
        select(
            VendaItem.venda_id,
            VendaItem.produto_nome,
            VendaItem.quantidade,
            Produto.codigo.label("produto_codigo"),
        )
        .outerjoin(Produto, Produto.id == VendaItem.produto_id)
        .where(VendaItem.venda_id.in_(venda_ids))
        .order_by(VendaItem.venda_id, VendaItem.id)
    ).all()

    mapa: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        mapa[row.venda_id].append(
            {
                "produto_nome": row.produto_nome,
                "quantidade": row.quantidade,
                "codigo": row.produto_codigo or "",
            }
        )
    return mapa


def _montar_item_lista(
    row: Any,
    itens_venda: list[dict[str, Any]],
    data_ref: date,
    taxa_cent: int = 0,
) -> dict[str, Any]:
    venda: Venda = row.Venda
    cliente_nome = row.cliente_nome or venda.cliente_nome_avulso or "Balcão / Avulso"
    status_base = row.status_pagamento or (
        "CANCELADO" if venda.status == StatusVenda.CANCELADA.value else "PENDENTE"
    )
    situacao = {
        "venda_id": venda.id,
        "qtd_parcelas": int(row.qtd_parcelas or 0),
        "qtd_pagas": int(row.qtd_pagas or 0),
        "pago_cent": int(row.pago_cent or 0),
        "aberto_cent": int(row.aberto_cent or 0),
        "proximo_vencimento": row.proximo_vencimento,
        "status_pagamento": status_base,
        "status_exibicao": status_pagamento_exibicao(status_base, row.proximo_vencimento, data_ref=data_ref),
    }
    partes_produtos = [f"{it['quantidade']}× {it['produto_nome']}" for it in itens_venda]
    resumo_curto = ", ".join(partes_produtos[:2])
    extras = max(0, len(partes_produtos) - 2)
    if extras:
        resumo_curto = f"{resumo_curto} +{extras}"

    base_comissao = venda.subtotal_cent - venda.desconto_cent
    return {
        "venda": venda,
        "cliente_nome": cliente_nome,
        "cliente_telefone": row.cliente_telefone,
        "vendedor_nome": row.vendedor_nome,
        "comissao_cent": aplicar_percentual(base_comissao, venda.percentual_comissao),
        "taxa_cent": taxa_cent,
        "liquido_cent": max(0, venda.total_cent - taxa_cent),
        "itens_resumo": itens_venda,
        "produtos_resumo": resumo_curto or "—",
        "produtos_completo": ", ".join(partes_produtos),
        "qtd_itens_total": sum(it["quantidade"] for it in itens_venda),
        "situacao": situacao,
    }


def _select_base_linha() -> Any:
    return (
        select(
            Venda,
            Cliente.nome.label("cliente_nome"),
            Cliente.telefone.label("cliente_telefone"),
            Vendedor.nome.label("vendedor_nome"),
            vw_situacao_venda.c.qtd_parcelas,
            vw_situacao_venda.c.qtd_pagas,
            vw_situacao_venda.c.pago_cent,
            vw_situacao_venda.c.aberto_cent,
            vw_situacao_venda.c.proximo_vencimento,
            vw_situacao_venda.c.status_pagamento,
        )
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .outerjoin(Vendedor, Vendedor.id == Venda.vendedor_id)
        .outerjoin(vw_situacao_venda, vw_situacao_venda.c.venda_id == Venda.id)
    )


def listar_vendas(
    db: Session,
    filtros: VendasFiltro | dict[str, Any] | None = None,
    offset: int = 0,
    limite: int = 50,
    *,
    data_ref: date | None = None,
) -> tuple[list[dict[str, Any]], ResumoVendas]:
    """Lista vendas filtradas (sem N+1) e calcula totais consolidados da busca."""
    f = normalizar_filtros_vendas(filtros)
    ref = data_ref or hoje()
    hoje_iso = ref.isoformat()

    stmt_resumo = (
        select(
            Venda.status,
            Venda.subtotal_cent,
            Venda.desconto_cent,
            Venda.total_cent,
            Venda.percentual_comissao,
            vw_situacao_venda.c.pago_cent,
            vw_situacao_venda.c.aberto_cent,
        )
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .outerjoin(Vendedor, Vendedor.id == Venda.vendedor_id)
        .outerjoin(vw_situacao_venda, vw_situacao_venda.c.venda_id == Venda.id)
    )
    stmt_resumo = _aplicar_filtros(stmt_resumo, f, hoje_iso)
    linhas_resumo = db.execute(stmt_resumo).all()

    inclui_canceladas = f.status_pagamento == "CANCELADO"
    total_pedidos = len(linhas_resumo)
    total_ativos = 0
    total_cancelados = 0
    soma_valor = 0
    soma_comissao = 0
    soma_pago = 0
    soma_aberto = 0

    for lr in linhas_resumo:
        eh_canc = lr.status == StatusVenda.CANCELADA.value
        if eh_canc:
            total_cancelados += 1
        else:
            total_ativos += 1
        if inclui_canceladas or not eh_canc:
            soma_valor += int(lr.total_cent or 0)
            soma_comissao += aplicar_percentual(
                int(lr.subtotal_cent or 0) - int(lr.desconto_cent or 0),
                float(lr.percentual_comissao or 0.0),
            )
            soma_pago += int(lr.pago_cent or 0)
            soma_aberto += int(lr.aberto_cent or 0)

    resumo = ResumoVendas(
        total_pedidos=total_pedidos,
        total_ativos=total_ativos,
        total_cancelados=total_cancelados,
        soma_valor_cent=soma_valor,
        soma_comissao_cent=soma_comissao,
        soma_pago_cent=soma_pago,
        soma_aberto_cent=soma_aberto,
        inclui_canceladas=inclui_canceladas,
    )

    stmt_pagina = (
        _aplicar_filtros(_select_base_linha(), f, hoje_iso)
        .order_by(Venda.data_venda.desc(), Venda.numero.desc(), Venda.id.desc())
        .offset(max(0, offset))
        .limit(max(1, limite))
    )
    rows = db.execute(stmt_pagina).all()
    mapa_itens = _carregar_itens_em_lote(db, [r.Venda.id for r in rows])
    mapa_taxas = carregar_taxas_vendas(db, [r.Venda for r in rows])
    itens = [_montar_item_lista(r, mapa_itens.get(r.Venda.id, []), ref, mapa_taxas.get(r.Venda.id, 0)) for r in rows]
    return itens, resumo


def obter_linha_venda(
    db: Session,
    venda_id: int,
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Carrega os dados de uma única linha da tabela de pedidos (para atualização parcial HTMX)."""
    ref = data_ref or hoje()
    row = db.execute(_select_base_linha().where(Venda.id == venda_id)).one_or_none()
    if row is None:
        raise NaoEncontradoError("Pedido não encontrado.")
    mapa_itens = _carregar_itens_em_lote(db, [venda_id])
    mapa_taxas = carregar_taxas_vendas(db, [row.Venda])
    return _montar_item_lista(row, mapa_itens.get(venda_id, []), ref, mapa_taxas.get(venda_id, 0))


def obter_venda_detalhada(db: Session, venda_id: int) -> dict[str, Any]:
    """Carrega venda com cliente, vendedor, itens, parcelas, comissão e vw_situacao_venda."""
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
    base_comissao_cent = venda.subtotal_cent - venda.desconto_cent
    taxa_despesa = db.get(Despesa, venda.taxa_despesa_id) if venda.taxa_despesa_id else None
    taxa_cent = (
        int(taxa_despesa.valor_cent)
        if taxa_despesa is not None and taxa_despesa.status == StatusDespesa.ATIVA.value
        else 0
    )

    return {
        "venda": venda,
        "cliente": cliente,
        "cliente_nome": cliente.nome if cliente else (venda.cliente_nome_avulso or "Balcão / Avulso"),
        "vendedor": vendedor,
        "vendedor_nome": vendedor.nome if vendedor else None,
        "base_comissao_cent": base_comissao_cent,
        "comissao_cent": aplicar_percentual(base_comissao_cent, venda.percentual_comissao),
        "taxa_despesa": taxa_despesa,
        "taxa_cent": taxa_cent,
        "liquido_cent": max(0, venda.total_cent - taxa_cent),
        "itens": itens,
        "parcelas": parcelas,
        "produtos_por_id": produtos_por_id,
        "contas_por_id": contas_por_id,
        "situacao": situacao,
        "empresa_nome": cfg_empresa.valor if cfg_empresa else "La Vie en Parfum",
    }


def obter_lista_producao(db: Session, somente_a_produzir: bool = False) -> dict[str, Any]:
    """Consolida produtos e pedidos ativos pendentes (A_ENTREGAR ou apenas A_PRODUZIR)."""
    conds = [
        Venda.status == StatusVenda.ATIVA.value,
        Venda.status_entrega == StatusEntrega.A_ENTREGAR.value,
    ]
    if somente_a_produzir:
        conds.append(Venda.status_producao == "A_PRODUZIR")
    rows = db.execute(
        select(
            Venda.id.label("venda_id"),
            Venda.numero.label("venda_numero"),
            Venda.data_venda,
            Venda.cliente_nome_avulso,
            Venda.observacoes,
            Cliente.nome.label("cliente_nome"),
            VendaItem.id.label("item_id"),
            VendaItem.produto_id,
            VendaItem.produto_nome,
            VendaItem.quantidade,
            Produto.codigo.label("produto_codigo"),
            Produto.inspiracao.label("produto_inspiracao"),
        )
        .join(VendaItem, VendaItem.venda_id == Venda.id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .outerjoin(Produto, Produto.id == VendaItem.produto_id)
        .where(*conds)
        .order_by(Venda.data_venda.asc(), Venda.numero.asc(), VendaItem.id.asc())
    ).all()

    produtos_mapa: dict[tuple[int | None, str], dict[str, Any]] = {}
    pedidos_mapa: dict[int, dict[str, Any]] = {}
    total_unidades = 0

    for row in rows:
        qtd = int(row.quantidade or 0)
        if qtd <= 0:
            continue
        total_unidades += qtd
        cliente_nome = row.cliente_nome or row.cliente_nome_avulso or "Balcão / Avulso"
        codigo = row.produto_codigo or ""
        inspiracao = row.produto_inspiracao or ""

        chave_prod: tuple[int | None, str] = (
            (row.produto_id, "") if row.produto_id is not None else (None, normalizar(row.produto_nome))
        )
        prod_entry = produtos_mapa.get(chave_prod)
        if prod_entry is None:
            prod_entry = {
                "produto_id": row.produto_id,
                "codigo": codigo,
                "nome": row.produto_nome,
                "inspiracao": inspiracao,
                "quantidade_total": 0,
                "_pedidos_por_venda": {},
            }
            produtos_mapa[chave_prod] = prod_entry
        prod_entry["quantidade_total"] += qtd

        ped_ref = prod_entry["_pedidos_por_venda"].get(row.venda_id)
        if ped_ref is None:
            ped_ref = {
                "venda_id": row.venda_id,
                "numero": row.venda_numero,
                "cliente_nome": cliente_nome,
                "quantidade": 0,
            }
            prod_entry["_pedidos_por_venda"][row.venda_id] = ped_ref
        ped_ref["quantidade"] += qtd

        ped_entry = pedidos_mapa.get(row.venda_id)
        if ped_entry is None:
            ped_entry = {
                "venda_id": row.venda_id,
                "numero": row.venda_numero,
                "data_venda": row.data_venda,
                "cliente_nome": cliente_nome,
                "observacoes": (row.observacoes or "").strip(),
                "qtd_unidades": 0,
                "itens": [],
            }
            pedidos_mapa[row.venda_id] = ped_entry
        ped_entry["qtd_unidades"] += qtd
        ped_entry["itens"].append(
            {
                "codigo": codigo,
                "nome": row.produto_nome,
                "inspiracao": inspiracao,
                "quantidade": qtd,
            }
        )

    itens_consolidados: list[dict[str, Any]] = []
    for entry in produtos_mapa.values():
        pedidos_prod = list(entry.pop("_pedidos_por_venda").values())
        entry["pedidos"] = pedidos_prod
        itens_consolidados.append(entry)

    itens_consolidados.sort(key=lambda it: (normalizar(it["nome"]), normalizar(it["codigo"])))
    pedidos_lista = list(pedidos_mapa.values())

    cfg_empresa = db.get(Config, "empresa_nome")
    return {
        "empresa_nome": cfg_empresa.valor if cfg_empresa else "La Vie en Parfum",
        "emitido_em": agora(),
        "itens": itens_consolidados,
        "pedidos": pedidos_lista,
        "total_unidades": total_unidades,
        "total_produtos": len(itens_consolidados),
        "total_pedidos": len(pedidos_lista),
        "data_mais_antiga": pedidos_lista[0]["data_venda"] if pedidos_lista else None,
        "data_mais_recente": pedidos_lista[-1]["data_venda"] if pedidos_lista else None,
    }
