"""Testes de Lotes Multi-Fragrância, Status A_PRODUZIR no PDV, Snapshot Imutável e Folha A4."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusLote, StatusProducaoPedido
from app.models import Produto
from app.services.formulas import (
    EnhancerEntrada,
    FormulaEntrada,
    aplicar_template_em_fragrancia,
    listar_templates,
    salvar_formula,
)
from app.services.insumos import obter_insumo_por_codigo
from app.services.integridade import verificar_integridade
from app.services.producao import (
    ItemLoteEntrada,
    LoteEntrada,
    cancelar_lote,
    concluir_lote,
    criar_lote,
    iniciar_maceracao,
    itens_sugeridos_pedidos,
    obter_lote_detalhado,
)
from app.services.vendas import ItemVendaEntrada, VendaEntrada, criar_venda


def test_venda_sem_estoque_nasce_a_produzir_e_lote_libera_automaticamente(
    db: Session,
    db_path,
    client_autenticado: TestClient,
) -> None:
    p_brave = Produto(
        codigo="BRA50", nome="BRAVE 50ML", genero="MASCULINO", colecao="SIGNATURE",
        inspiracao="Sauvage", custo_cent=5170, preco_cent=9990, estoque=0,
    )
    p_sweet = Produto(
        codigo="SWE15", nome="SWEET 15ML", genero="FEMININO", colecao="DREAM",
        inspiracao="La Vie Est Belle", custo_cent=2024, preco_cent=3990, estoque=0,
    )
    db.add_all([p_brave, p_sweet])
    db.commit()
    db.refresh(p_brave)
    db.refresh(p_sweet)

    # Aplica template v1 no BRAVE antes do lote
    tpl_m = next(t for t in listar_templates(db) if t.codigo == "DNA_ATUAL_M")
    f_v1 = aplicar_template_em_fragrancia(db, "BRAVE", tpl_m.id, colecao="SIGNATURE", genero="MASCULINO")
    assert f_v1.versao == 1

    # 1. Venda no PDV com estoque 0 -> nasce automaticamente com status_producao = 'A_PRODUZIR'!
    venda = criar_venda(
        db,
        VendaEntrada(
            cliente_nome="Cliente Teste",
            forma_pagamento=FormaPagamento.PIX,
            itens=[ItemVendaEntrada(produto_id=p_brave.id, quantidade=2, preco_unit_cent=9990)],
        ),
    )
    assert venda.status_producao == StatusProducaoPedido.A_PRODUZIR.value
    db.refresh(p_brave)
    assert p_brave.estoque == -2

    # 2. Importador 1-clique puxa os pedidos A_PRODUZIR
    sug = itens_sugeridos_pedidos(db, somente_a_produzir=True)
    assert len(sug) == 1
    assert sug[0]["produto_id"] == p_brave.id
    assert sug[0]["quantidade"] == 2

    # 3. Cria lote multi-fragrância (2x BRAVE 50ml + 4x SWEET 15ml), mesmo com insumos zerados (não trava!)
    lote = criar_lote(
        db,
        LoteEntrada(
            data_producao="2026-12-17",
            margem_perda_pct=0.0,
            itens=[
                ItemLoteEntrada(produto_id=p_brave.id, fragrancia_nome="BRAVE", volume_unidade_ml=50.0, quantidade_unidades=2, genero="MASCULINO"),
                ItemLoteEntrada(produto_id=p_sweet.id, fragrancia_nome="SWEET", volume_unidade_ml=15.0, quantidade_unidades=4, genero="FEMININO"),
            ],
        ),
    )
    assert lote.codigo == "LVP-2026-001"
    assert len(lote.itens) == 2

    # 4. Edita BRAVE depois do lote -> cria automaticamente v2 e NÃO altera snapshot do LVP-2026-001!
    isoe = obter_insumo_por_codigo(db, "ISOE")
    assert isoe is not None
    f_v2 = salvar_formula(
        db,
        FormulaEntrada(
            fragrancia_nome="BRAVE", colecao="SIGNATURE", genero="MASCULINO",
            volume_base_ml=50.0, essencia_ml=10.0, propileno_ml=1.0, agua_ml=0.0,
            itens=[EnhancerEntrada(isoe.id, "ML", 1.0)],
        ),
    )
    assert f_v2.versao == 2
    det = obter_lote_detalhado(db, lote.id)
    it_brave = next(i for i in det["lote"].itens if i.fragrancia_nome == "BRAVE")
    assert it_brave.formula_versao == 1  # Snapshot preservou v1!
    assert any("Água" in s.insumo_nome for s in it_brave.snapshots)

    # 5. Inicia maceração -> baixa insumos -> conclui lote -> credita produtos -> libera pedido A_PRODUZIR -> PRONTO!
    iniciar_maceracao(db, lote.id, baixar_insumos=True)
    res_conc = concluir_lote(db, lote.id, creditar_produtos=True, baixar_insumos=True)
    assert res_conc["lote"].status == StatusLote.CONCLUIDO.value
    assert res_conc["pedidos_liberados"] == 1

    db.refresh(p_brave)
    db.refresh(p_sweet)
    db.refresh(venda)
    assert p_brave.estoque == 0  # -2 da venda + 2 do lote = 0!
    assert p_sweet.estoque == 4
    assert venda.status_producao == StatusProducaoPedido.PRONTO.value

    # 6. Verifica Folha A4 de Bancada + páginas web + Integridade total do banco
    r_print = client_autenticado.get(f"/producao/lotes/{lote.id}/imprimir")
    assert r_print.status_code == 200
    assert "LVP-2026-001" in r_print.text
    assert "BRAVE" in r_print.text
    assert "SWEET" in r_print.text
    assert "g (balança)" in r_print.text

    for url in ("/producao/lotes", "/producao/lotes/novo?origem=a_produzir", f"/producao/lotes/{lote.id}"):
        assert client_autenticado.get(url).status_code == 200

    # 7. Cancelamento estorna insumos e produtos mantendo integridade 100%
    cancelar_lote(db, lote.id)
    db.refresh(p_sweet)
    assert p_sweet.estoque == 0
    assert verificar_integridade(db_path).ok is True
