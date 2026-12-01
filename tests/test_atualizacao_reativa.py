"""Testes de atualização reativa (zero F5) em rotas HTMX, offcanvas e templates."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, MotivoEstoque
from app.models import CartaoCredito, Cliente, ContaBancaria, Fornecedor, MovimentoEstoque, Produto, Vendedor
from app.services.vendas import ItemVendaEntrada, VendaEntrada, criar_venda, obter_venda_detalhada
from app.util.datas import add_meses, hoje


def _triggers(resp) -> dict:
    raw = resp.headers.get("HX-Trigger", "")
    assert raw, f"Esperado header HX-Trigger na resposta ({resp.status_code})"
    return json.loads(raw)


def test_pedidos_acoes_emitem_atualizar_lista_e_offcanvas(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    prod = Produto(codigo="RT-01", nome="Perfume Teste", preco_cent=12000, custo_cent=4000)
    conta = ContaBancaria(nome="Conta Teste", banco="Banco")
    db.add_all([prod, conta])
    db.flush()
    db.add(MovimentoEstoque(produto_id=prod.id, quantidade=10, motivo=MotivoEstoque.SALDO_INICIAL.value))
    db.commit()

    hoje_iso = hoje().isoformat()
    prox_mes = add_meses(hoje(), 1).isoformat()
    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda=hoje_iso,
            cliente_nome="Cliente Reativo",
            itens=[ItemVendaEntrada(produto_id=prod.id, quantidade=2)],
            forma_pagamento=FormaPagamento.A_PRAZO,
            qtd_parcelas=2,
            primeiro_vencimento=prox_mes,
        ),
    )
    parcelas = obter_venda_detalhada(db, venda.id)["parcelas"]

    r_ent = client_autenticado.post(f"/pedidos/{venda.id}/entrega", data={"origem": "linha"})
    assert r_ent.status_code == 200
    assert _triggers(r_ent).get("atualizarLista") is True

    r_pag = client_autenticado.post(
        f"/pedidos/{venda.id}/parcelas/{parcelas[0].id}/pagar",
        data={"pago_em": hoje_iso, "conta_id": str(conta.id)},
    )
    assert r_pag.status_code == 200
    assert _triggers(r_pag).get("atualizarLista") is True

    r_tudo = client_autenticado.post(
        f"/pedidos/{venda.id}/pagar-tudo",
        data={"pago_em": hoje_iso, "conta_id": str(conta.id)},
    )
    assert r_tudo.status_code == 200
    assert _triggers(r_tudo).get("atualizarLista") is True

    r_est = client_autenticado.post(f"/pedidos/{venda.id}/parcelas/{parcelas[1].id}/estornar")
    assert r_est.status_code == 200
    assert _triggers(r_est).get("atualizarLista") is True

    r_ed = client_autenticado.post(
        f"/pedidos/{venda.id}/editar",
        json={
            "data_venda": hoje_iso,
            "cliente_nome": "Cliente Reativo",
            "itens": [{"produto_id": prod.id, "quantidade": 2, "preco_unit": "120,00"}],
            "forma_pagamento": "A_PRAZO",
            "qtd_parcelas": 1,
            "primeiro_vencimento": prox_mes,
            "observacoes": "Atualizado sem F5",
        },
    )
    assert r_ed.status_code == 200
    tr_ed = _triggers(r_ed)
    assert tr_ed.get("atualizarLista") is True
    assert tr_ed.get("atualizarOffcanvas") == {"url": f"/pedidos/{venda.id}"}


def test_cadastros_e_cartoes_emitem_atualizar_offcanvas_e_faturas(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    cli = Cliente(nome="Ana Silva")
    vend = Vendedor(nome="Carlos Souza", percentual_comissao=15.0)
    forn = Fornecedor(nome="Frascos BR")
    conta = ContaBancaria(nome="Itaú PJ")
    cartao = CartaoCredito(nome="Nubank Corp", dia_fechamento=10, dia_vencimento=20)
    prod = Produto(codigo="RT-02", nome="Essência Gold", preco_cent=15000, custo_cent=5000)
    db.add_all([cli, vend, forn, conta, cartao, prod])
    db.commit()

    r_cli = client_autenticado.post(f"/clientes/{cli.id}", data={"nome": "Ana Silva Editada"})
    assert _triggers(r_cli).get("atualizarOffcanvas") == {"url": f"/clientes/{cli.id}"}

    r_vend = client_autenticado.post(
        f"/vendedores/{vend.id}",
        data={"nome": "Carlos Editado", "percentual_comissao": "15", "ativo": "1"},
    )
    assert _triggers(r_vend).get("atualizarOffcanvas") == {"url": f"/vendedores/{vend.id}"}

    r_forn = client_autenticado.post(
        f"/fornecedores/{forn.id}",
        data={"nome": "Frascos BR Ltda", "ativo": "1"},
    )
    assert _triggers(r_forn).get("atualizarOffcanvas") == {"url": f"/fornecedores/{forn.id}"}

    r_conta = client_autenticado.post(
        f"/financeiro/contas/{conta.id}",
        data={"nome": "Itaú Empresas", "saldo_inicial_cent": "0,00", "ativo": "1"},
    )
    assert _triggers(r_conta).get("atualizarOffcanvas") == {"url": f"/financeiro/contas/{conta.id}"}

    r_cartao = client_autenticado.post(
        f"/financeiro/cartoes/{cartao.id}",
        data={"nome": "Nubank Black", "dia_fechamento": "10", "dia_vencimento": "20", "ativo": "1"},
    )
    tr_c = _triggers(r_cartao)
    assert tr_c.get("atualizarLista") is True
    assert tr_c.get("atualizarFaturas") is True
    assert tr_c.get("atualizarOffcanvas") == {"url": f"/financeiro/cartoes/{cartao.id}"}

    r_prod = client_autenticado.post(
        f"/produtos/{prod.id}",
        data={
            "codigo": "RT-02",
            "nome": "Essência Gold Editada",
            "genero": "FEMININO",
            "custo_cent": "50,00",
            "preco_cent": "160,00",
            "estoque_minimo": "5",
            "ativo": "1",
        },
    )
    assert _triggers(r_prod).get("atualizarOffcanvas") == {"url": f"/produtos/{prod.id}"}


def test_templates_ouvem_atualizar_lista_e_detalhes_tem_offcanvas_url(
    client_autenticado: TestClient,
) -> None:
    raiz = Path(__file__).resolve().parent.parent / "app" / "templates"

    # Todas as telas com ações dinâmicas fora de barra_filtros escutam atualizarLista from:body
    for rel in (
        "financeiro/previsao.html",
        "financeiro/fluxo.html",
        "comissoes/pagina.html",
        "cartoes/faturas.html",
        "contas/extrato.html",
    ):
        txt = (raiz / rel).read_text(encoding="utf-8")
        assert "atualizarLista from:body" in txt, f"Falta atualizarLista from:body em {rel}"

    # Todos os offcanvas de detalhe expõem data-offcanvas-url para recarga automática
    for rel in (
        "pedidos/_detalhe.html",
        "despesas/_detalhe.html",
        "produtos/_detalhe.html",
        "clientes/_detalhe.html",
        "vendedores/_detalhe.html",
        "fornecedores/_detalhe.html",
        "contas/_detalhe.html",
        "cartoes/_detalhe.html",
    ):
        txt = (raiz / rel).read_text(encoding="utf-8")
        assert "data-offcanvas-url=" in txt, f"Falta data-offcanvas-url em {rel}"

    # Respostas HTML dinâmicas têm Cache-Control: no-store e carregam despesas.js globalmente
    r = client_autenticado.get("/pedidos")
    assert r.status_code == 200
    assert r.headers.get("Cache-Control") == "no-store"
    assert "componentes/despesas.js" in r.text
