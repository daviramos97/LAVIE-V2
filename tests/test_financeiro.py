"""Testes do módulo Financeiro: Pagar/Receber, Fluxo, Previsão, Contas, Cartões e rotas."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusPagamento, StatusParcela, TipoDespesa
from app.erros import RegraNegocioError
from app.models import Parcela
from app.services import cartoes as svc_cartoes
from app.services import contas as svc_contas
from app.services import custos_fixos as svc_fixos
from app.services import despesas as svc_desp
from app.services import financeiro as svc_fin
from app.services import fornecedores as svc_forn
from app.services import parcelas as svc_parc
from app.services import produtos as svc_prod
from app.services import vendas as svc_vendas
from app.services._vendas_modelos import ItemVendaEntrada, VendaEntrada


def _criar_produto(db: Session, codigo: str = "P1", preco_cent: int = 10000) -> int:
    prod = svc_prod.criar(
        db,
        svc_prod.ProdutoEntrada(
            codigo=codigo, nome=f"Perfume {codigo}", custo_cent=3000, preco_cent=preco_cent, estoque_inicial=20
        ),
    )
    return prod.id


def _criar_fornecedor(db: Session, nome: str = "Fornecedor Base") -> int:
    return svc_forn.criar(db, svc_forn.FornecedorEntrada(nome=nome)).id


def _criar_venda_simples(
    db: Session,
    produto_id: int,
    *,
    cliente_nome: str = "Maria José",
    valor_cent: int = 10000,
    data_venda: str = "2026-05-01",
    primeiro_vencimento: str = "2026-05-10",
    recebido_agora: bool = False,
    conta_id: int | None = None,
    qtd_parcelas: int = 1,
) -> int:
    venda = svc_vendas.criar_venda(
        db,
        VendaEntrada(
            cliente_nome=cliente_nome,
            data_venda=data_venda,
            forma_pagamento=FormaPagamento.PIX,
            qtd_parcelas=qtd_parcelas,
            primeiro_vencimento=primeiro_vencimento,
            recebido_agora=recebido_agora,
            conta_id=conta_id,
            itens=[ItemVendaEntrada(produto_id=produto_id, quantidade=1, preco_unit_cent=valor_cent)],
        ),
    )
    return venda.id


def _criar_despesa_simples(
    db: Session,
    fornecedor_id: int,
    *,
    valor_cent: int = 5000,
    data_compra: str = "2026-05-01",
    primeiro_vencimento: str = "2026-05-10",
    ja_paga: bool = False,
    conta_id: int | None = None,
    cartao_id: int | None = None,
    qtd_parcelas: int = 1,
    descricao: str = "Compra teste",
) -> int:
    tipo = TipoDespesa.PARCELADA if qtd_parcelas > 1 else TipoDespesa.UNICA
    desp = svc_desp.criar_despesa(
        db,
        svc_desp.DespesaEntrada(
            tipo=tipo,
            fornecedor_id=fornecedor_id,
            data_compra=data_compra,
            valor_cent=valor_cent,
            forma_pagamento=FormaPagamento.CARTAO_CREDITO if cartao_id else FormaPagamento.PIX,
            qtd_parcelas=qtd_parcelas,
            primeiro_vencimento=primeiro_vencimento,
            ja_paga=ja_paga,
            conta_id=conta_id,
            cartao_id=cartao_id,
            descricao=descricao,
        ),
    )
    return desp.id


def test_contas_pagar_e_receber_separam_vencidas_7d_pagas_e_excluem_canceladas(db: Session) -> None:
    ref = date(2026, 5, 10)
    prod_id = _criar_produto(db)
    forn_id = _criar_fornecedor(db, "Vidraçaria Águia")

    # Vendas: vencida (05/05), próx 7d (15/05), futura (28/05), paga (02/05), cancelada (01/05)
    _criar_venda_simples(db, prod_id, cliente_nome="Ana Atrasada", valor_cent=10000, primeiro_vencimento="2026-05-05")
    _criar_venda_simples(db, prod_id, cliente_nome="Bia Semana", valor_cent=20000, primeiro_vencimento="2026-05-15")
    _criar_venda_simples(db, prod_id, cliente_nome="Carla Futura", valor_cent=30000, primeiro_vencimento="2026-05-28")
    v_paga = _criar_venda_simples(
        db, prod_id, cliente_nome="Duda Paga", valor_cent=15000, data_venda="2026-05-02", primeiro_vencimento="2026-05-02", recebido_agora=True
    )
    v_canc = _criar_venda_simples(db, prod_id, cliente_nome="Eva Cancelada", valor_cent=50000, primeiro_vencimento="2026-05-01")
    svc_vendas.cancelar_venda(db, v_canc)

    itens_ab, total_ab, res_rec = svc_fin.contas_a_receber(db, {"status": "ABERTAS"}, data_ref=ref)
    assert total_ab == 3
    assert len(itens_ab) == 3
    assert res_rec.total_vencido_cent == 10000
    assert res_rec.qtd_vencidas == 1
    assert res_rec.vence_7_dias_cent == 20000
    assert res_rec.qtd_7_dias == 1
    assert res_rec.total_aberto_cent == 60000
    assert res_rec.total_pago_cent == 15000

    # TODAS nunca inclui CANCELADO
    itens_todas, total_todas, _ = svc_fin.contas_a_receber(db, {"status": "TODAS"}, data_ref=ref)
    assert total_todas == 4
    assert all(i["status"] != StatusParcela.CANCELADO.value for i in itens_todas)

    # ATRASADAS e busca sem acento via norm()
    itens_atr, _, _ = svc_fin.contas_a_receber(db, {"status": "ATRASADAS"}, data_ref=ref)
    assert [i["cliente_nome"] for i in itens_atr] == ["Ana Atrasada"]
    itens_busca, _, _ = svc_fin.contas_a_receber(db, {"status": "TODAS", "busca": "duda"}, data_ref=ref)
    assert len(itens_busca) == 1 and itens_busca[0]["venda_id"] == v_paga

    # Despesas: vencida, próx 7 dias e paga
    _criar_despesa_simples(db, forn_id, valor_cent=4000, primeiro_vencimento="2026-05-04", descricao="Frasco")
    _criar_despesa_simples(db, forn_id, valor_cent=6000, primeiro_vencimento="2026-05-12", descricao="Álcool")
    d_paga = _criar_despesa_simples(db, forn_id, valor_cent=8000, primeiro_vencimento="2026-05-03", descricao="Essência")
    p_desp = db.execute(select(Parcela).where(Parcela.despesa_id == d_paga)).scalar_one()
    svc_parc.marcar_paga(db, p_desp.id, pago_em="2026-05-03")

    itens_pg, tot_pg, res_pag = svc_fin.contas_a_pagar(db, {"status": "ABERTAS", "busca": "aguia"}, data_ref=ref)
    assert tot_pg == 2
    assert len(itens_pg) == 2
    assert res_pag.total_vencido_cent == 4000
    assert res_pag.vence_7_dias_cent == 6000
    assert res_pag.total_aberto_cent == 10000
    assert res_pag.total_pago_cent == 8000


def test_saldo_conta_bancaria_respeita_saldo_inicial_em_e_extrato(db: Session) -> None:
    conta = svc_contas.criar(
        db,
        svc_contas.ContaBancariaEntrada(
            nome="Nubank PJ", saldo_inicial_cent=100000, saldo_inicial_em="2026-05-10"
        ),
    )
    prod_id = _criar_produto(db)
    forn_id = _criar_fornecedor(db)

    # Parcelas ANTES de saldo_inicial_em (09/05) — NÃO podem somar!
    v_antes = _criar_venda_simples(db, prod_id, valor_cent=50000, data_venda="2026-05-09", primeiro_vencimento="2026-05-09")
    p_v_antes = db.execute(select(Parcela).where(Parcela.venda_id == v_antes)).scalar_one()
    svc_parc.marcar_paga(db, p_v_antes.id, pago_em="2026-05-09", conta_id=conta.id)

    # Parcelas A PARTIR de saldo_inicial_em: entrada +250,00 (10/05) e saída -40,00 (12/05)
    v_dep = _criar_venda_simples(db, prod_id, valor_cent=25000, data_venda="2026-05-10", primeiro_vencimento="2026-05-10")
    p_v_dep = db.execute(select(Parcela).where(Parcela.venda_id == v_dep)).scalar_one()
    svc_parc.marcar_paga(db, p_v_dep.id, pago_em="2026-05-10", conta_id=conta.id)

    d_dep = _criar_despesa_simples(db, forn_id, valor_cent=4000, primeiro_vencimento="2026-05-12")
    p_d_dep = db.execute(select(Parcela).where(Parcela.despesa_id == d_dep)).scalar_one()
    svc_parc.marcar_paga(db, p_d_dep.id, pago_em="2026-05-12", conta_id=conta.id)

    resumos = svc_fin.resumo_contas_bancarias(db)
    assert len(resumos) == 1
    assert resumos[0]["entradas_cent"] == 25000
    assert resumos[0]["saidas_cent"] == 4000
    assert resumos[0]["saldo_atual_cent"] == 100000 + 25000 - 4000

    ext = svc_fin.extrato_conta(db, conta.id)
    assert len(ext["movimentos"]) == 2
    assert ext["movimentos"][0]["saldo_acumulado_cent"] == 125000
    assert ext["movimentos"][1]["saldo_acumulado_cent"] == 121000
    assert ext["saldo_atual_cent"] == 121000


def test_fatura_cartao_agrupa_por_vencimento_e_pagar_fatura_isola_fatura(db: Session) -> None:
    conta = svc_contas.criar(db, svc_contas.ContaBancariaEntrada(nome="Inter", saldo_inicial_cent=50000))
    cartao = svc_cartoes.criar(
        db,
        svc_cartoes.CartaoCreditoEntrada(
            nome="Itaú Black", dia_fechamento=25, dia_vencimento=5, conta_pagamento_id=conta.id
        ),
    )
    forn_id = _criar_fornecedor(db, "Shopee Insumos")

    # Compra 1 em 2x: vencimentos 2026-06-05 e 2026-07-05 (10000 cada)
    _criar_despesa_simples(
        db, forn_id, valor_cent=20000, qtd_parcelas=2, primeiro_vencimento="2026-06-05", cartao_id=cartao.id
    )
    # Compra 2 única em 2026-06-05 (5000)
    _criar_despesa_simples(
        db, forn_id, valor_cent=5000, qtd_parcelas=1, primeiro_vencimento="2026-06-05", cartao_id=cartao.id
    )

    fats = svc_fin.faturas_cartao(db, cartao.id, data_ref=date(2026, 5, 20))
    assert len(fats["faturas"]) == 2
    fat_jun = next(f for f in fats["faturas"] if f["vencimento"] == "2026-06-05")
    fat_jul = next(f for f in fats["faturas"] if f["vencimento"] == "2026-07-05")
    assert fat_jun["total_cent"] == 15000 and fat_jun["qtd_pendentes"] == 2
    assert fat_jul["total_cent"] == 10000 and fat_jul["qtd_pendentes"] == 1

    # Pagar somente a fatura de junho (sem informar conta_id -> usa conta_pagamento_id do cartão)
    pagas = svc_fin.pagar_fatura(db, cartao.id, "2026-06-05", pago_em="2026-06-05")
    assert len(pagas) == 2
    assert all(p.status == StatusParcela.PAGO.value and p.conta_id == conta.id for p in pagas)

    # Fatura de julho continua intacta e conta bancária descontou 150,00
    fats2 = svc_fin.faturas_cartao(db, cartao.id, data_ref=date(2026, 6, 6))
    fat_jun2 = next(f for f in fats2["faturas"] if f["vencimento"] == "2026-06-05")
    fat_jul2 = next(f for f in fats2["faturas"] if f["vencimento"] == "2026-07-05")
    assert fat_jun2["status"] == StatusPagamento.PAGO.value and fat_jun2["aberto_cent"] == 0
    assert fat_jul2["status"] == StatusPagamento.PENDENTE.value and fat_jul2["aberto_cent"] == 10000
    assert svc_fin.resumo_contas_bancarias(db)[0]["saldo_atual_cent"] == 50000 - 15000

    # Pagar de novo a mesma fatura já quitada falha
    with pytest.raises(RegraNegocioError):
        svc_fin.pagar_fatura(db, cartao.id, "2026-06-05", pago_em="2026-06-05")


def test_previsao_mensal_inclui_reais_vencidas_e_fixos_virtuais_sem_duplicar(db: Session) -> None:
    ref = date(2026, 5, 10)
    prod_id = _criar_produto(db)
    forn_id = _criar_fornecedor(db, "NuvemShop")

    # Custo fixo ativo desde 2026-05 (R$ 60,00 dia 15) -> gera 2026-05 real; 2026-06 e 2026-07 serão virtuais
    svc_fixos.criar(
        db,
        svc_fixos.CustoFixoEntrada(
            fornecedor_id=forn_id, descricao="Loja", valor_cent=6000, dia_vencimento=15, inicio="2026-05"
        ),
    )
    assert svc_fixos.gerar_custos_fixos(db, ate_competencia="2026-05") == 1

    # Despesa vencida (2026-05-02) e venda prevista (2026-06-10)
    _criar_despesa_simples(db, forn_id, valor_cent=3500, primeiro_vencimento="2026-05-02", descricao="Atrasada")
    _criar_venda_simples(db, prod_id, valor_cent=20000, primeiro_vencimento="2026-06-10")

    prev = svc_fin.previsao_mensal(db, meses_futuros=2, data_ref=ref)
    assert prev["vencidas"]["total_despesas_cent"] == 3500
    assert prev["proximos_7_dias"]["total_despesas_cent"] == 6000  # 2026-05-15 está em [10..17]

    mes_mai = next(m for m in prev["meses"] if m["competencia"] == "2026-05")
    mes_jun = next(m for m in prev["meses"] if m["competencia"] == "2026-06")
    mes_jul = next(m for m in prev["meses"] if m["competencia"] == "2026-07")

    # Maio já foi gerado -> 1 item REAL, 0 virtuais (sem duplicar!)
    assert mes_mai["saidas_reais_cent"] == 6000
    assert mes_mai["saidas_fixos_virtuais_cent"] == 0
    assert len(mes_mai["itens"]) == 1

    # Junho ainda não gerado -> 1 item VIRTUAL + receita prevista R$ 200 -> saldo projetado +R$ 140
    assert mes_jun["saidas_reais_cent"] == 0
    assert mes_jun["saidas_fixos_virtuais_cent"] == 6000
    assert mes_jun["receitas_previstas_cent"] == 20000
    assert mes_jun["saldo_projetado_cent"] == 14000
    assert mes_jun["itens"][0]["virtual"] is True

    # Julho também tem 1 virtual
    assert mes_jul["saidas_fixos_virtuais_cent"] == 6000


def test_fluxo_de_caixa_realizado_e_previsto(db: Session) -> None:
    conta = svc_contas.criar(db, svc_contas.ContaBancariaEntrada(nome="Caixa", saldo_inicial_cent=10000))
    prod_id = _criar_produto(db)
    forn_id = _criar_fornecedor(db)

    v1 = _criar_venda_simples(db, prod_id, valor_cent=30000, data_venda="2026-05-05", primeiro_vencimento="2026-05-05")
    p_v1 = db.execute(select(Parcela).where(Parcela.venda_id == v1)).scalar_one()
    svc_parc.marcar_paga(db, p_v1.id, pago_em="2026-05-05", conta_id=conta.id)

    d1 = _criar_despesa_simples(db, forn_id, valor_cent=12000, primeiro_vencimento="2026-05-06")
    p_d1 = db.execute(select(Parcela).where(Parcela.despesa_id == d1)).scalar_one()
    svc_parc.marcar_paga(db, p_d1.id, pago_em="2026-05-06", conta_id=conta.id)

    # Pendentes no período
    _criar_venda_simples(db, prod_id, valor_cent=15000, primeiro_vencimento="2026-05-20")
    _criar_despesa_simples(db, forn_id, valor_cent=5000, primeiro_vencimento="2026-05-22")

    fluxo = svc_fin.fluxo_de_caixa(db, inicio="2026-05-01", fim="2026-05-31")
    real = fluxo["realizado"]
    assert real["saldo_anterior_cent"] == 10000
    assert real["entradas_cent"] == 30000
    assert real["saidas_cent"] == 12000
    assert real["saldo_periodo_cent"] == 18000
    assert real["saldo_final_cent"] == 28000
    assert len(real["diario"]) == 2

    prev = fluxo["previsto"]
    assert prev["entradas_cent"] == 15000
    assert prev["saidas_cent"] == 5000
    assert prev["saldo_periodo_cent"] == 10000


def test_rotas_financeiro_e_reflexo_recebimento_em_pedidos_e_conta(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    conta = svc_contas.criar(db, svc_contas.ContaBancariaEntrada(nome="Banco Principal", saldo_inicial_cent=10000))
    cartao = svc_cartoes.criar(
        db, svc_cartoes.CartaoCreditoEntrada(nome="Cartão XP", conta_pagamento_id=conta.id)
    )
    prod_id = _criar_produto(db)
    forn_id = _criar_fornecedor(db, "Essências Sul")
    venda_id = _criar_venda_simples(db, prod_id, cliente_nome="Lucas Cliente", valor_cent=18000, primeiro_vencimento="2026-05-15")
    _criar_despesa_simples(db, forn_id, valor_cent=7000, primeiro_vencimento="2026-05-20", cartao_id=cartao.id)

    parcela_venda = db.execute(select(Parcela).where(Parcela.venda_id == venda_id)).scalar_one()

    # Todas as telas carregam 200 (full e HTMX)
    for url in (
        "/financeiro/pagar",
        "/financeiro/receber",
        "/financeiro/fluxo",
        "/financeiro/previsao",
        "/financeiro/contas",
        f"/financeiro/contas/{conta.id}/extrato",
        "/financeiro/cartoes",
        f"/financeiro/cartoes/{cartao.id}/faturas",
    ):
        assert client_autenticado.get(url).status_code == 200, url
        assert client_autenticado.get(url, headers={"HX-Request": "true"}).status_code == 200, url

    # Pagar parcela via Contas a Receber -> reflete imediatamente em /pedidos e no saldo da conta
    r_modal = client_autenticado.get(f"/financeiro/parcelas/{parcela_venda.id}/pagar")
    assert r_modal.status_code == 200
    r_pag = client_autenticado.post(
        f"/financeiro/parcelas/{parcela_venda.id}/pagar",
        data={"pago_em": "2026-05-15", "conta_id": str(conta.id)},
    )
    assert r_pag.status_code == 200

    db.expire_all()
    detalhe = svc_vendas.obter_venda_detalhada(db, venda_id)
    assert detalhe["situacao"]["status_pagamento"] == StatusPagamento.PAGO.value
    assert "badge-status-pago" in client_autenticado.get("/pedidos").text
    assert svc_fin.resumo_contas_bancarias(db)[0]["saldo_atual_cent"] == 10000 + 18000
    assert "R$ 280,00" in client_autenticado.get("/financeiro/contas").text

    # Pagar fatura do cartão via rota
    r_fat = client_autenticado.post(
        f"/financeiro/cartoes/{cartao.id}/faturas/2026-05-20/pagar",
        data={"pago_em": "2026-05-20", "conta_id": str(conta.id)},
    )
    assert r_fat.status_code == 200
    assert svc_fin.resumo_contas_bancarias(db)[0]["saldo_atual_cent"] == 10000 + 18000 - 7000
