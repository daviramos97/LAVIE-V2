"""Testes do serviço de Vendas e das rotas do PDV e Recibo (Parte 5)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, MotivoEstoque, StatusEntrega, StatusParcela, StatusVenda
from app.erros import RegraNegocioError
from app.models import Cliente, Config, ContaBancaria, MovimentoEstoque, Parcela, Produto, Venda, Vendedor
from app.services.parcelas import ParcelaItem, marcar_paga
from app.services.vendas import (
    ItemVendaEntrada,
    VendaEntrada,
    alternar_entrega,
    calcular_totais,
    cancelar_venda,
    criar_venda,
    editar_venda,
    excluir_venda,
    obter_venda_detalhada,
    reverter_cancelamento,
)


def _seed_basico(db: Session) -> dict[str, object]:
    p1 = Produto(codigo="LV-01", nome="La Vie Classic", inspiracao="La Vie Est Belle", preco_cent=10000, custo_cent=3500)
    p2 = Produto(codigo="LV-02", nome="Sauvage Noir", inspiracao="Dior Sauvage", preco_cent=12000, custo_cent=4200)
    p_inativo = Produto(codigo="LV-99", nome="Descontinuado", preco_cent=8000, custo_cent=3000, ativo=0)
    vendedor = Vendedor(nome="Ana Paula", percentual_comissao=25.0)
    conta = ContaBancaria(nome="Nubank PJ", banco="Nubank")
    db.add_all([p1, p2, p_inativo, vendedor, conta])
    db.flush()
    db.add(MovimentoEstoque(produto_id=p1.id, quantidade=10, motivo=MotivoEstoque.SALDO_INICIAL.value))
    db.add(MovimentoEstoque(produto_id=p2.id, quantidade=2, motivo=MotivoEstoque.SALDO_INICIAL.value))
    db.commit()
    db.expire_all()
    return {"p1": p1, "p2": p2, "p_inativo": p_inativo, "vendedor": vendedor, "conta": conta}


def test_calcular_totais_desconto_item_geral_e_frete() -> None:
    totais = calcular_totais(
        [
            ItemVendaEntrada(produto_id=1, quantidade=2, preco_unit_cent=10000, desconto_cent=1000),  # 190,00
            ItemVendaEntrada(produto_id=2, quantidade=1, preco_unit_cent=5000, desconto_pct=10.0),    # 45,00
        ],
        desconto_geral_cent=1500,  # -15,00
        frete_cent=2000,           # +20,00
    )
    assert totais.subtotal_cent == 23500
    assert totais.desconto_cent == 1500
    assert totais.frete_cent == 2000
    assert totais.total_cent == 24000

    # Desconto geral em percentual
    totais_pct = calcular_totais(
        [ItemVendaEntrada(produto_id=1, quantidade=1, preco_unit_cent=10000)],
        desconto_geral_pct=12.5,
        frete_cent=500,
    )
    assert totais_pct.desconto_cent == 1250
    assert totais_pct.total_cent == 9250

    # Desconto > subtotal recusado
    with pytest.raises(RegraNegocioError):
        calcular_totais(
            [ItemVendaEntrada(produto_id=1, quantidade=1, preco_unit_cent=5000)],
            desconto_geral_cent=5001,
        )


def test_criar_venda_numeracao_monotonica_estoque_trigger_e_snapshots(db: Session) -> None:
    s = _seed_basico(db)
    p1: Produto = s["p1"]  # type: ignore[assignment]
    p2: Produto = s["p2"]  # type: ignore[assignment]
    vend: Vendedor = s["vendedor"]  # type: ignore[assignment]

    v1 = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-05-10",
            vendedor_id=vend.id,
            itens=[
                ItemVendaEntrada(produto_id=p1.id, quantidade=3, desconto_cent=500),
                ItemVendaEntrada(produto_id=p2.id, quantidade=4),  # estoque 2 -> -2 (negativo permitido)
            ],
            desconto_geral_cent=1000,
            frete_cent=1500,
            forma_pagamento=FormaPagamento.PIX,
            recebido_agora=True,
        ),
    )
    assert v1.numero == 1
    assert v1.percentual_comissao == 25.0  # herdado do vendedor
    assert v1.subtotal_cent == (3 * 10000 - 500) + (4 * 12000)
    assert v1.total_cent == v1.subtotal_cent - 1000 + 1500
    assert v1.data_venda.startswith("2026-05-10 ")

    # Estoque atualizado via trigger e 1 movimento VENDA por item
    assert db.get(Produto, p1.id).estoque == 7  # type: ignore[union-attr]
    assert db.get(Produto, p2.id).estoque == -2  # type: ignore[union-attr]
    movs = db.execute(
        select(MovimentoEstoque).where(MovimentoEstoque.venda_id == v1.id)
    ).scalars().all()
    assert len(movs) == 2
    assert {m.produto_id: (m.motivo, m.quantidade) for m in movs} == {
        p1.id: (MotivoEstoque.VENDA.value, -3),
        p2.id: (MotivoEstoque.VENDA.value, -4),
    }

    # Exclui v1 e garante que o próximo número continua monotônico (não reaproveita 1)
    excluir_venda(db, v1.id, "PED-0001")
    assert db.get(Produto, p1.id).estoque == 10  # type: ignore[union-attr]
    assert db.get(Produto, p2.id).estoque == 2  # type: ignore[union-attr]

    v2 = criar_venda(
        db,
        VendaEntrada(
            vendedor_id=vend.id,
            percentual_comissao=15.0,  # sobrescrita explícita
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)],
        ),
    )
    assert v2.numero == 2
    assert v2.percentual_comissao == 15.0
    assert db.get(Config, "proximo_numero_pedido").valor == "3"  # type: ignore[union-attr]


def test_criar_venda_clientes_decisao_7_e_avulsa(db: Session) -> None:
    s = _seed_basico(db)
    p1: Produto = s["p1"]  # type: ignore[assignment]

    # Cria cliente novo automaticamente
    v1 = criar_venda(
        db,
        VendaEntrada(
            cliente_nome="João da Silva",
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)],
        ),
    )
    assert v1.cliente_id is not None
    cli = db.get(Cliente, v1.cliente_id)
    assert cli is not None and cli.nome == "João da Silva"

    # Reaproveita cliente existente por norm() (sem acentos / caixa diferente)
    v2 = criar_venda(
        db,
        VendaEntrada(
            cliente_nome="  joao   da silva ",
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)],
        ),
    )
    assert v2.cliente_id == v1.cliente_id
    assert db.query(Cliente).count() == 1

    # Venda avulsa (vazio e "Balcão / Avulso")
    v3 = criar_venda(
        db,
        VendaEntrada(cliente_nome="", itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)]),
    )
    v4 = criar_venda(
        db,
        VendaEntrada(cliente_nome="Balcão / Avulso", itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)]),
    )
    assert v3.cliente_id is None and v4.cliente_id is None
    assert obter_venda_detalhada(db, v3.id)["cliente_nome"] == "Balcão / Avulso"
    assert db.query(Cliente).count() == 1


def test_criar_venda_pagamento_flexivel_e_recebido_agora(db: Session) -> None:
    s = _seed_basico(db)
    p1: Produto = s["p1"]  # type: ignore[assignment]
    conta: ContaBancaria = s["conta"]  # type: ignore[assignment]

    # Total = 3 x 100,00 = 300,00 -> entrada 100 Pix hoje + 2x 100 Cartão próximos meses
    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-06-15",
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=3)],
            forma_pagamento=FormaPagamento.PIX,
            recebido_agora=True,
            conta_id=conta.id,
            parcelas_customizadas=[
                ParcelaItem(valor_cent=10000, vencimento="2026-06-15", forma_pagamento="PIX"),
                ParcelaItem(valor_cent=10000, vencimento="2026-07-15", forma_pagamento="CARTAO_CREDITO"),
                ParcelaItem(valor_cent=10000, vencimento="2026-08-15", forma_pagamento="CARTAO_CREDITO"),
            ],
        ),
    )
    det = obter_venda_detalhada(db, venda.id)
    parcs = det["parcelas"]
    assert len(parcs) == 3
    assert parcs[0].status == StatusParcela.PAGO.value
    assert parcs[0].pago_em == "2026-06-15"
    assert parcs[0].conta_id == conta.id
    assert parcs[0].forma_pagamento == "PIX"
    assert parcs[1].status == StatusParcela.PENDENTE.value
    assert parcs[1].pago_em is None
    assert parcs[1].conta_id is None
    assert parcs[1].forma_pagamento == "CARTAO_CREDITO"
    assert parcs[2].status == StatusParcela.PENDENTE.value
    assert det["situacao"]["status_pagamento"] == "PARCIAL"
    assert det["situacao"]["pago_cent"] == 10000
    assert det["situacao"]["aberto_cent"] == 20000


def test_criar_venda_recusa_produto_inativo_desconto_excessivo_e_faz_rollback(db: Session) -> None:
    s = _seed_basico(db)
    p1: Produto = s["p1"]  # type: ignore[assignment]
    p_inativo: Produto = s["p_inativo"]  # type: ignore[assignment]

    with pytest.raises(RegraNegocioError, match="inativo"):
        criar_venda(db, VendaEntrada(itens=[ItemVendaEntrada(produto_id=p_inativo.id, quantidade=1)]))

    with pytest.raises(RegraNegocioError, match="desconto"):
        criar_venda(
            db,
            VendaEntrada(
                itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)],
                desconto_geral_cent=15000,
            ),
        )

    # Erro forçado no meio da transação -> rollback total
    with patch(
        "app.services.vendas.persistir_itens_parcelas_criacao",
        side_effect=RuntimeError("falha simulada no meio"),
    ):
        with pytest.raises(RuntimeError, match="falha simulada"):
            criar_venda(
                db,
                VendaEntrada(cliente_nome="Cliente Rollback", itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=2)]),
            )

    db.expire_all()
    assert db.get(Config, "proximo_numero_pedido").valor == "1"  # type: ignore[union-attr]
    assert db.get(Produto, p1.id).estoque == 10  # type: ignore[union-attr]
    assert db.query(Venda).count() == 0
    assert db.query(Cliente).count() == 0


def test_ciclo_vida_entrega_cancelamento_e_edicao(db: Session) -> None:
    s = _seed_basico(db)
    p1: Produto = s["p1"]  # type: ignore[assignment]

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-07-01",
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=2)],  # 200,00
            forma_pagamento=FormaPagamento.A_PRAZO,
            qtd_parcelas=2,
            primeiro_vencimento="2026-07-01",
            recebido_agora=False,
        ),
    )
    assert alternar_entrega(db, venda.id).status_entrega == StatusEntrega.ENTREGUE.value
    assert alternar_entrega(db, venda.id).status_entrega == StatusEntrega.A_ENTREGAR.value

    # Paga 1ª parcela (100,00) e edita venda para 3 unidades (300,00) -> preserva paga e regenera 200,00 pendente
    p_primeira = sorted(db.query(Parcela).filter(Parcela.venda_id == venda.id).all(), key=lambda x: x.numero)[0]
    marcar_paga(db, p_primeira.id, pago_em="2026-07-02")

    editada = editar_venda(
        db,
        venda.id,
        VendaEntrada(
            data_venda="2026-07-01",
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=3)],
            forma_pagamento=FormaPagamento.A_PRAZO,
            qtd_parcelas=2,
            primeiro_vencimento="2026-08-01",
        ),
    )
    assert editada.total_cent == 30000
    assert db.get(Produto, p1.id).estoque == 7  # type: ignore[union-attr]
    det = obter_venda_detalhada(db, venda.id)
    assert det["situacao"]["pago_cent"] == 10000
    assert det["situacao"]["aberto_cent"] == 20000
    assert [p.numero for p in det["parcelas"]] == [1, 2, 3]

    # Tentar reduzir abaixo do valor já pago -> erro claro
    with pytest.raises(RegraNegocioError, match="Estorne um pagamento"):
        editar_venda(
            db,
            venda.id,
            VendaEntrada(
                itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1, preco_unit_cent=5000)],
            ),
        )

    # Cancelar estorna estoque e cancela parcelas; reverter baixa estoque e reabre pendentes
    cancelar_venda(db, venda.id)
    assert db.get(Produto, p1.id).estoque == 10  # type: ignore[union-attr]
    assert db.get(Venda, venda.id).status == StatusVenda.CANCELADA.value  # type: ignore[union-attr]
    reverter_cancelamento(db, venda.id)
    assert db.get(Produto, p1.id).estoque == 7  # type: ignore[union-attr]
    assert db.get(Venda, venda.id).status == StatusVenda.ATIVA.value  # type: ignore[union-attr]


def test_rotas_pdv_calcular_finalizar_e_recibo(client_autenticado: TestClient, db: Session) -> None:
    s = _seed_basico(db)
    p1: Produto = s["p1"]  # type: ignore[assignment]
    vend: Vendedor = s["vendedor"]  # type: ignore[assignment]
    conta: ContaBancaria = s["conta"]  # type: ignore[assignment]

    # GET /pdv
    r_pdv = client_autenticado.get("/pdv")
    assert r_pdv.status_code == 200
    assert "PDV — Nova Venda" in r_pdv.text
    assert "Ana Paula" in r_pdv.text
    assert "Nubank PJ" in r_pdv.text
    assert "F2" in r_pdv.text and "F4" in r_pdv.text
    assert '@focus="aoFocarBusca()"' in r_pdv.text
    assert '@click="abrirBuscaSeHouver()"' in r_pdv.text

    # GET /pdv/produtos.json (só ativos)
    r_prods = client_autenticado.get("/pdv/produtos.json")
    assert r_prods.status_code == 200
    lista_prods = r_prods.json()
    codigos = {p["codigo"] for p in lista_prods}
    assert codigos == {"LV-01", "LV-02"}

    # POST /pdv/calcular com desconto percentual + frete + 3 parcelas
    r_calc = client_autenticado.post(
        "/pdv/calcular",
        json={
            "data_venda": "2026-08-10",
            "itens": [
                {"produto_id": p1.id, "quantidade": 2, "preco_unit": "100,00", "desconto_tipo": "VALOR", "desconto_valor": "10,00"}
            ],
            "desconto_geral_tipo": "PERCENTUAL",
            "desconto_geral_valor": "10",
            "frete": "19,00",
            "forma_pagamento": "CARTAO_CREDITO",
            "qtd_parcelas": 3,
            "primeiro_vencimento": "2026-08-10",
        },
    )
    assert r_calc.status_code == 200
    # 2*100 - 10 = 190; 10% = 19 -> 171 + 19 frete = 190,00
    assert "R$ 190,00" in r_calc.text
    assert "R$ 63,33" in r_calc.text and "R$ 63,34" in r_calc.text

    # POST /pdv/finalizar com soma de parcelas divergente -> 422 sem gravar
    r_erro = client_autenticado.post(
        "/pdv/finalizar",
        json={
            "data_venda": "2026-08-10",
            "itens": [{"produto_id": p1.id, "quantidade": 1, "preco_unit": "100,00"}],
            "forma_pagamento": "PIX",
            "parcelas_customizadas": [
                {"valor": "80,00", "vencimento": "2026-08-10", "forma_pagamento": "PIX"},
            ],
        },
    )
    assert r_erro.status_code == 422
    assert "R$ 20,00" in r_erro.text

    # POST /pdv/finalizar sucesso -> 200 modal pós-venda + HX-Trigger + recibo
    r_ok = client_autenticado.post(
        "/pdv/finalizar",
        json={
            "data_venda": "2026-08-10",
            "cliente_nome": "Maria Perfumaria",
            "vendedor_id": vend.id,
            "itens": [{"produto_id": p1.id, "quantidade": 2, "preco_unit": "100,00", "desconto_tipo": "VALOR", "desconto_valor": "10,00"}],
            "desconto_geral_tipo": "VALOR",
            "desconto_geral_valor": "5,00",
            "frete": "15,00",
            "forma_pagamento": "PIX",
            "recebido_agora": True,
            "conta_id": conta.id,
            "observacoes": "Embrulhar para presente",
        },
    )
    assert r_ok.status_code == 200
    assert "Venda PED-0001 registrada!" in r_ok.text
    assert "/recibo" in r_ok.text
    triggers = json.loads(r_ok.headers["HX-Trigger"])
    venda_id = triggers["vendaFinalizada"]["venda_id"]
    assert triggers["vendaFinalizada"]["proximo_codigo"] == "PED-0002"

    # GET /pedidos/{id}/recibo
    r_rec = client_autenticado.get(f"/pedidos/{venda_id}/recibo")
    assert r_rec.status_code == 200
    assert "PED-0001" in r_rec.text
    assert "Maria Perfumaria" in r_rec.text
    assert "La Vie Classic" in r_rec.text
    assert "R$ 200,00" in r_rec.text
    assert "Embrulhar para presente" in r_rec.text
    assert "window.print()" in r_rec.text
    assert "/static/img/logo.png" in r_rec.text

    assert client_autenticado.get("/pedidos/999999/recibo").status_code == 404
