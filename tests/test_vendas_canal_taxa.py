"""Testes de Canal de Venda (Nuvemshop) e Taxa de Plataforma vinculada (Fase 2)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import CanalVenda, FormaPagamento, MotivoEstoque, StatusParcela
from app.models import ContaBancaria, Despesa, MovimentoEstoque, Parcela, Produto, Venda, Vendedor
from app.services import financeiro as svc_fin
from app.services.vendas import (
    ItemVendaEntrada,
    VendaEntrada,
    VendasFiltro,
    cancelar_venda,
    criar_venda,
    excluir_venda,
    listar_vendas,
    obter_venda_detalhada,
)
from app.util.datas import hoje


def _seed(db: Session) -> tuple[Produto, ContaBancaria, Vendedor]:
    prod = Produto(codigo="NV-01", nome="Perfume Nuvem", preco_cent=8000, custo_cent=2500)
    conta = ContaBancaria(nome="Nuvem Pago", banco="Nuvemshop")
    vend = Vendedor(nome="Vendedor Site", percentual_comissao=20.0)
    db.add_all([prod, conta, vend])
    db.flush()
    db.add(MovimentoEstoque(produto_id=prod.id, quantidade=20, motivo=MotivoEstoque.SALDO_INICIAL.value))
    db.commit()
    return prod, conta, vend


def test_vincular_pedido_ja_pago_com_liquido_recebido_e_saldo_conta(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    """Caso do pedido retroativo já pago (ex.: R$ 80,00 bruto -> R$ 75,50 líquido, taxa R$ 4,50)."""
    prod, conta, vend = _seed(db)
    hoje_iso = hoje().isoformat()

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda=hoje_iso,
            cliente_nome="Fernando Miguel",
            vendedor_id=vend.id,
            itens=[ItemVendaEntrada(produto_id=prod.id, quantidade=1)],
            forma_pagamento=FormaPagamento.PIX,
            recebido_agora=True,
            conta_id=conta.id,
        ),
    )

    r_get = client_autenticado.get(f"/pedidos/{venda.id}/canal-taxa")
    assert r_get.status_code == 200
    assert "Este pedido já está pago" in r_get.text

    r_post = client_autenticado.post(
        f"/pedidos/{venda.id}/canal-taxa",
        data={
            "canal": "SITE",
            "pedido_externo": "#1042",
            "liquido": "75,50",
            "taxa": "4,50",
            "modo_valor": "liquido",
            "pago_em": hoje_iso,
            "conta_id": str(conta.id),
        },
    )
    assert r_post.status_code == 200
    triggers = json.loads(r_post.headers["HX-Trigger"])
    assert triggers["atualizarLista"] is True
    assert triggers["atualizarOffcanvas"] == {"url": f"/pedidos/{venda.id}"}

    db.expire_all()
    det = obter_venda_detalhada(db, venda.id)
    assert det["venda"].total_cent == 8000
    assert det["venda"].canal == CanalVenda.SITE.value
    assert det["venda"].pedido_externo == "#1042"
    assert det["comissao_cent"] == 1600  # 20% sobre os R$ 80,00 cheios
    assert det["taxa_cent"] == 450
    assert det["liquido_cent"] == 7550
    assert det["taxa_despesa"] is not None
    assert "Nuvemshop" in (det["taxa_despesa"].descricao or "")

    # Saldo real da conta fecha exato em R$ 75,50 (+80,00 - 4,50)
    extrato = svc_fin.extrato_conta(db, conta.id)
    assert extrato["entradas_cent"] == 8000
    assert extrato["saidas_cent"] == 450
    assert extrato["saldo_atual_cent"] == 7550

    # Estoque não foi baixado duas vezes (20 - 1 = 19)
    assert db.get(Produto, prod.id).estoque == 19  # type: ignore[union-attr]

    # Zerar taxa remove a despesa vinculada
    r_zerar = client_autenticado.post(
        f"/pedidos/{venda.id}/canal-taxa",
        data={
            "canal": "SITE",
            "pedido_externo": "#1042",
            "taxa": "0,00",
            "modo_valor": "taxa",
            "pago_em": hoje_iso,
            "conta_id": str(conta.id),
        },
    )
    assert r_zerar.status_code == 200
    db.expire_all()
    assert db.get(Venda, venda.id).taxa_despesa_id is None  # type: ignore[union-attr]
    assert db.execute(select(Despesa)).scalars().all() == []


def test_vincular_pedido_em_aberto_quita_parcelas_e_filtra_por_canal(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    """Caso do pedido retroativo ainda em aberto: quita + vincula ao site + lança taxa em 1 clique."""
    prod, conta, _ = _seed(db)
    hoje_iso = hoje().isoformat()

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda=hoje_iso,
            cliente_nome="Cliente Retroativo Aberto",
            itens=[ItemVendaEntrada(produto_id=prod.id, quantidade=1)],
            forma_pagamento=FormaPagamento.A_PRAZO,
            recebido_agora=False,
        ),
    )

    r_post = client_autenticado.post(
        f"/pedidos/{venda.id}/canal-taxa",
        data={
            "canal": "SITE",
            "pedido_externo": "#1099",
            "taxa": "4,50",
            "modo_valor": "taxa",
            "quitar_pendentes": "1",
            "pago_em": hoje_iso,
            "conta_id": str(conta.id),
        },
    )
    assert r_post.status_code == 200

    db.expire_all()
    det = obter_venda_detalhada(db, venda.id)
    assert det["situacao"]["status_pagamento"] == "PAGO"
    assert det["taxa_cent"] == 450
    assert det["liquido_cent"] == 7550

    # Filtro por canal SITE e busca por número externo
    itens_site, res_site = listar_vendas(db, VendasFiltro(canal="SITE"))
    assert res_site.total_pedidos == 1 and itens_site[0]["venda"].id == venda.id
    assert itens_site[0]["taxa_cent"] == 450 and itens_site[0]["liquido_cent"] == 7550

    itens_busca, _ = listar_vendas(db, VendasFiltro(busca="1099"))
    assert [i["venda"].id for i in itens_busca] == [venda.id]

    # Cancelar pedido remove a despesa de taxa vinculada automaticamente
    cancelar_venda(db, venda.id)
    db.expire_all()
    assert db.get(Venda, venda.id).taxa_despesa_id is None  # type: ignore[union-attr]
    assert db.execute(select(Despesa)).scalars().all() == []


def test_pdv_venda_organica_nuvemshop_com_taxa_e_exclusao_limpa(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    prod, conta, _ = _seed(db)
    hoje_iso = hoje().isoformat()

    r = client_autenticado.post(
        "/pdv/finalizar",
        json={
            "data_venda": hoje_iso,
            "cliente_nome": "Compra Orgânica Site",
            "itens": [{"produto_id": prod.id, "quantidade": 1, "preco_unit": "80,00"}],
            "forma_pagamento": "PIX",
            "recebido_agora": True,
            "conta_id": conta.id,
            "canal": "SITE",
            "pedido_externo": "#2001",
            "taxa_plataforma": "4,50",
        },
    )
    assert r.status_code == 200

    db.expire_all()
    venda = db.execute(select(Venda)).scalar_one()
    assert venda.canal == CanalVenda.SITE.value
    assert venda.pedido_externo == "#2001"
    assert venda.taxa_despesa_id is not None

    desp = db.get(Despesa, venda.taxa_despesa_id)
    assert desp is not None and desp.valor_cent == 450
    parcs_desp = db.execute(select(Parcela).where(Parcela.despesa_id == desp.id)).scalars().all()
    assert len(parcs_desp) == 1 and parcs_desp[0].status == StatusParcela.PAGO.value

    # Excluir a venda também remove a despesa de taxa vinculada
    excluir_venda(db, venda.id, f"PED-{venda.numero:04d}")
    db.expire_all()
    assert db.execute(select(Despesa)).scalars().all() == []
