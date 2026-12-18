"""Testes do estoque compartilhado em ml no âmbar e aba Valor em Estoque do Dashboard."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, MotivoMovInsumo
from app.models import Produto
from app.services._dashboard_estoque import aba_estoque
from app.services.estoque_ambar import (
    definir_saldo_ambar,
    listar_ambares,
    movimentar_ambar,
    obter_ou_criar_ambar,
)
from app.services.insumos import obter_insumo_por_codigo, registrar_movimento_insumo
from app.services.vendas import ItemVendaEntrada, VendaEntrada, cancelar_venda, criar_venda


def test_ambar_compartilhado_venda_estorno_e_imutable(db: Session, client_autenticado: TestClient) -> None:
    p50 = Produto(codigo="BRA50", nome="BRAVE 50ML", genero="MASCULINO", colecao="SIGNATURE", estoque=10, custo_cent=4700, preco_cent=9990)
    p15 = Produto(codigo="BRA15", nome="BRAVE 15ML", genero="MASCULINO", colecao="SIGNATURE", estoque=10, custo_cent=1800, preco_cent=3990)
    db.add_all([p50, p15])
    db.commit()

    mov = movimentar_ambar(db, "BRAVE", 100.0, "SALDO_INICIAL", observacao="Contagem")
    assert mov is not None

    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE movimentos_ambar SET quantidade_ml = 999 WHERE id = :id"), {"id": mov.id})
    db.rollback()

    # Vende 1x 50ml -> sobra 50ml; vende 1x 15ml -> sobra 35ml
    v1 = criar_venda(db, VendaEntrada(forma_pagamento=FormaPagamento.PIX, itens=[ItemVendaEntrada(produto_id=p50.id, quantidade=1)]))
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(50.0)
    assert v1.status_producao == "PRONTO"

    v2 = criar_venda(db, VendaEntrada(forma_pagamento=FormaPagamento.PIX, itens=[ItemVendaEntrada(produto_id=p15.id, quantidade=1)]))
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(35.0)
    assert v2.status_producao == "PRONTO"

    # Vende 1x 50ml com só 35ml -> marca A_PRODUZIR e saldo fica -15ml
    v3 = criar_venda(db, VendaEntrada(forma_pagamento=FormaPagamento.PIX, itens=[ItemVendaEntrada(produto_id=p50.id, quantidade=1)]))
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(-15.0)
    assert v3.status_producao == "A_PRODUZIR"

    # Cancela v3 -> estorna +50ml -> volta para 35ml
    cancelar_venda(db, v3.id)
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(35.0)

    # Ajusta direto para 120ml
    amb = obter_ou_criar_ambar(db, "BRAVE")
    definir_saldo_ambar(db, amb.id, 120.0)
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(120.0)

    # Aba Valor em Estoque soma âmbar + insumos
    vid50 = obter_insumo_por_codigo(db, "VID50")
    assert vid50 is not None
    registrar_movimento_insumo(db, vid50.id, 10.0, MotivoMovInsumo.SALDO_INICIAL.value)
    est = aba_estoque(db)
    assert est["ambar_cent"] > 0
    assert est["frasco_emb_cent"] >= 7100
    assert est["total_cent"] == est["ambar_cent"] + est["frasco_emb_cent"] + est["insumos_cent"]

    # Hidratante também é controlado em ml (110g -> 110ml)
    hid = Produto(codigo="HID110", nome="HIDRATANTE 110G", genero="FEMININO", estoque=10, custo_cent=1000, preco_cent=2500)
    db.add(hid)
    db.commit()
    movimentar_ambar(db, "HIDRATANTE", 300.0, "SALDO_INICIAL")
    criar_venda(db, VendaEntrada(forma_pagamento=FormaPagamento.PIX, itens=[ItemVendaEntrada(produto_id=hid.id, quantidade=1)]))
    assert obter_ou_criar_ambar(db, "HIDRATANTE").saldo_ml == pytest.approx(190.0)

    # Rotas web abrem HTTP 200 e lançam entrada via modal
    for url in ("/estoque", "/estoque/ambar/entrada", f"/estoque/ambar/entrada?ambar_id={amb.id}", "/?aba=estoque"):
        assert client_autenticado.get(url).status_code == 200, f"Falha em {url}"
    r_ent = client_autenticado.post("/estoque/ambar/entrada", data={"ambar_id": str(amb.id), "motivo": "ENTRADA", "quantidade_ml": "80"})
    assert r_ent.status_code == 200
    db.expire_all()
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(200.0)

    # Entrada em lote (2 itens) e mínimo em lote
    amb_h = obter_ou_criar_ambar(db, "HIDRATANTE")
    r_bulk = client_autenticado.post(
        "/estoque/ambar/entrada",
        data={"motivo": "ENTRADA", "ambar_id": [str(amb.id), str(amb_h.id)], "quantidade_ml": ["50", "110"]},
    )
    assert r_bulk.status_code == 200
    r_min = client_autenticado.post("/estoque/ambar/minimo-lote", data={"minimo_ml": "75", "colecao": ""})
    assert r_min.status_code == 200
    assert client_autenticado.get("/estoque/ambar/minimo-lote").status_code == 200
    db.expire_all()
    assert obter_ou_criar_ambar(db, "BRAVE").saldo_ml == pytest.approx(250.0)
    assert obter_ou_criar_ambar(db, "HIDRATANTE").saldo_ml == pytest.approx(300.0)
    assert obter_ou_criar_ambar(db, "BRAVE").minimo_ml == pytest.approx(75.0)
