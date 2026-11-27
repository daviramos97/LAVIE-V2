"""Testes do módulo Comissões: prévia, fechamento, bloqueios, reabertura e rotas (PROJETO §8.8)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusPagamento, StatusParcela, TipoDespesa
from app.erros import RegraNegocioError
from app.models import Despesa, FechamentoComissao, Parcela, Venda
from app.services import comissoes as svc_com
from app.services import parcelas as svc_parc
from app.services import produtos as svc_prod
from app.services import vendas as svc_vendas
from app.services import vendedores as svc_vend
from app.services._vendas_modelos import ItemVendaEntrada, VendaEdicaoEntrada, VendaEntrada


def _setup_base(db: Session) -> tuple[int, int]:
    prod = svc_prod.criar(
        db,
        svc_prod.ProdutoEntrada(
            codigo="COM-01", nome="Perfume Comissão", custo_cent=2000, preco_cent=10000, estoque_inicial=50
        ),
    )
    vend = svc_vend.criar(
        db, svc_vend.VendedorEntrada(nome="Carla Vendedora", percentual_comissao=20.0, ativo=True)
    )
    return prod.id, vend.id


def _criar_venda(
    db: Session,
    produto_id: int,
    vendedor_id: int,
    *,
    preco_cent: int = 10000,
    desconto_cent: int = 0,
    frete_cent: int = 0,
    data_venda: str = "2026-01-10",
    primeiro_vencimento: str = "2026-01-10",
    qtd_parcelas: int = 1,
    recebido_agora: bool = False,
) -> Venda:
    return svc_vendas.criar_venda(
        db,
        VendaEntrada(
            cliente_nome="Cliente Teste",
            vendedor_id=vendedor_id,
            data_venda=data_venda,
            desconto_geral_cent=desconto_cent,
            frete_cent=frete_cent,
            forma_pagamento=FormaPagamento.PIX,
            qtd_parcelas=qtd_parcelas,
            primeiro_vencimento=primeiro_vencimento,
            recebido_agora=recebido_agora,
            itens=[ItemVendaEntrada(produto_id=produto_id, quantidade=1, preco_unit_cent=preco_cent)],
        ),
    )


def test_previa_calcula_sem_frete_ignora_canceladas_pendentes_e_respeita_data_quitacao(db: Session) -> None:
    prod_id, vend_id = _setup_base(db)

    # 1) Venda em jan/2026 quitada em jan/2026: subtotal 200, desc 20, frete 30 -> base 180 -> 20% = 36,00
    v_jan_paga = _criar_venda(
        db, prod_id, vend_id, preco_cent=20000, desconto_cent=2000, frete_cent=3000,
        data_venda="2026-01-10", primeiro_vencimento="2026-01-10", recebido_agora=True,
    )

    # 2) Venda em jan/2026 em 2x: 1ª paga em jan, 2ª paga em fev -> NÃO entra em jan, ENTRA em fev!
    v_jan_quit_fev = _criar_venda(
        db, prod_id, vend_id, preco_cent=10000, frete_cent=1500,
        data_venda="2026-01-15", primeiro_vencimento="2026-01-15", qtd_parcelas=2, recebido_agora=False,
    )
    parcs_v2 = list(db.execute(select(Parcela).where(Parcela.venda_id == v_jan_quit_fev.id).order_by(Parcela.numero)).scalars())
    svc_parc.marcar_paga(db, parcs_v2[0].id, pago_em="2026-01-15")
    svc_parc.marcar_paga(db, parcs_v2[1].id, pago_em="2026-02-05")

    # 3) Venda pendente de jan -> vai para bloco informativo 'aguardando', não entra em elegiveis
    v_pendente = _criar_venda(
        db, prod_id, vend_id, preco_cent=15000, data_venda="2026-01-20", primeiro_vencimento="2026-01-25", recebido_agora=False
    )

    # 4) Venda parcial de jan (1/2 paga, 2/2 pendente) -> vai para 'aguardando', não entra em elegiveis
    v_parcial = _criar_venda(
        db, prod_id, vend_id, preco_cent=10000, data_venda="2026-01-22", primeiro_vencimento="2026-01-22", qtd_parcelas=2, recebido_agora=False
    )
    p_parc1 = db.execute(select(Parcela).where(Parcela.venda_id == v_parcial.id, Parcela.numero == 1)).scalar_one()
    svc_parc.marcar_paga(db, p_parc1.id, pago_em="2026-01-22")

    # 5) Venda cancelada de jan -> ignorada completamente
    v_canc = _criar_venda(
        db, prod_id, vend_id, preco_cent=50000, data_venda="2026-01-05", primeiro_vencimento="2026-01-05", recebido_agora=True
    )
    svc_vendas.cancelar_venda(db, v_canc.id)

    # Prévia de JANEIRO: só entra v_jan_paga (base 18000, comissão 3600)
    prev_jan = svc_com.previa_comissao(db, vend_id, "2026-01")
    assert [i["venda_id"] for i in prev_jan["elegiveis"]] == [v_jan_paga.id]
    assert prev_jan["total_base_cent"] == 18000
    assert prev_jan["total_comissao_cent"] == 3600
    assert {i["venda_id"] for i in prev_jan["aguardando"]} == {v_pendente.id, v_parcial.id}
    assert prev_jan["total_aguardando_cent"] == 5000  # (15000 + 10000) * 20%

    # Fecha janeiro -> depois, prévia de FEVEREIRO traz v_jan_quit_fev (base 10000 sem frete -> 2000)
    fech_jan = svc_com.fechar_comissao(db, vend_id, "2026-01", vencimento="2026-02-05")
    assert fech_jan.valor_cent == 3600

    prev_fev = svc_com.previa_comissao(db, vend_id, "2026-02")
    assert [i["venda_id"] for i in prev_fev["elegiveis"]] == [v_jan_quit_fev.id]
    assert prev_fev["total_base_cent"] == 10000
    assert prev_fev["total_comissao_cent"] == 2000


def test_fechar_bloqueia_duplicado_venda_fechada_e_reabrir_libera_tudo(db: Session) -> None:
    prod_id, vend_id = _setup_base(db)
    venda = _criar_venda(
        db, prod_id, vend_id, preco_cent=25000, frete_cent=2000,
        data_venda="2026-03-10", primeiro_vencimento="2026-03-10", recebido_agora=True,
    )

    fech = svc_com.fechar_comissao(db, vend_id, "2026-03", vencimento="2026-04-05", observacao="Pix")
    assert fech.valor_cent == 5000
    assert fech.despesa_id is not None

    desp = db.get(Despesa, fech.despesa_id)
    assert desp is not None
    assert desp.tipo == TipoDespesa.COMISSAO.value
    assert desp.vendedor_id == vend_id
    assert desp.valor_cent == 5000
    parcs = list(db.execute(select(Parcela).where(Parcela.despesa_id == desp.id)).scalars())
    assert len(parcs) == 1
    assert parcs[0].status == StatusParcela.PENDENTE.value
    assert parcs[0].vencimento == "2026-04-05"

    venda_db = db.get(Venda, venda.id)
    assert venda_db is not None and venda_db.fechamento_comissao_id == fech.id

    # Tentar fechar novamente sem novas vendas quitadas falha
    with pytest.raises(RegraNegocioError):
        svc_com.fechar_comissao(db, vend_id, "2026-03", vencimento="2026-04-05")

    # Editar valores ou cancelar venda fechada é bloqueado
    with pytest.raises(RegraNegocioError):
        svc_vendas.atualizar_venda(
            db,
            venda.id,
            VendaEdicaoEntrada(
                desconto_geral_cent=1000,
                frete_cent=2000,
                vendedor_id=vend_id,
                percentual_comissao=20.0,
                forma_pagamento=FormaPagamento.PIX,
            ),
        )
    with pytest.raises(RegraNegocioError):
        svc_vendas.cancelar_venda(db, venda.id)

    # Se despesa de comissão for paga, reabrir exige confirmar_se_paga=True
    svc_parc.marcar_paga(db, parcs[0].id, pago_em="2026-04-05")
    hist_antes = svc_com.listar_fechamentos(db, vendedor_id=vend_id, ano=2026)
    assert len(hist_antes) == 1
    assert hist_antes[0]["status_pagamento"] == StatusPagamento.PAGO.value
    assert hist_antes[0]["despesa_paga"] is True

    with pytest.raises(RegraNegocioError):
        svc_com.reabrir_comissao(db, fech.id, confirmar_se_paga=False)

    # Reabrir com confirmação forte libera venda, apaga despesa/parcela e fechamento
    fech_id = fech.id
    desp_id = desp.id
    svc_com.reabrir_comissao(db, fech_id, confirmar_se_paga=True)
    assert db.get(FechamentoComissao, fech_id) is None
    assert db.get(Despesa, desp_id) is None
    assert db.get(Venda, venda.id).fechamento_comissao_id is None

    # Agora a venda pode ser cancelada novamente
    svc_vendas.cancelar_venda(db, venda.id)


def test_vendedor_com_comissao_zero_nao_gera_fechamento(db: Session) -> None:
    prod = svc_prod.criar(
        db, svc_prod.ProdutoEntrada(codigo="Z1", nome="Item Z", custo_cent=1000, preco_cent=5000, estoque_inicial=10)
    )
    vend_zero = svc_vend.criar(db, svc_vend.VendedorEntrada(nome="Sem Taxa", percentual_comissao=0.0))
    _criar_venda(
        db, prod.id, vend_zero.id, preco_cent=5000, data_venda="2026-04-10", primeiro_vencimento="2026-04-10", recebido_agora=True
    )

    prev = svc_com.previa_comissao(db, vend_zero.id, "2026-04")
    assert prev["qtd_elegiveis"] == 1
    assert prev["total_comissao_cent"] == 0
    assert prev["pode_fechar"] is False

    with pytest.raises(RegraNegocioError):
        svc_com.fechar_comissao(db, vend_zero.id, "2026-04", vencimento="2026-05-05")


def test_rotas_comissoes_resumo_previa_fechar_historico_reabrir_e_link_vendedores(
    client_autenticado: TestClient,
    db: Session,
) -> None:
    prod_id, vend_id = _setup_base(db)
    _criar_venda(
        db, prod_id, vend_id, preco_cent=30000, frete_cent=5000,
        data_venda="2026-06-05", primeiro_vencimento="2026-06-05", recebido_agora=True,
    )

    # Link conectado em /vendedores
    r_vend = client_autenticado.get("/vendedores")
    assert r_vend.status_code == 200
    assert f"/comissoes?vendedor_id={vend_id}" in r_vend.text
    assert "Parte 8" not in r_vend.text

    # Resumo e prévia
    r_res = client_autenticado.get("/comissoes?mes=6&ano=2026")
    assert r_res.status_code == 200
    assert "Carla Vendedora" in r_res.text
    assert "R$ 60,00" in r_res.text

    r_prev = client_autenticado.get(f"/comissoes/previa/{vend_id}?competencia=2026-06")
    assert r_prev.status_code == 200
    assert "R$ 300,00" in r_prev.text
    assert "R$ 60,00" in r_prev.text

    # Fechar via POST
    r_fechar = client_autenticado.post(
        "/comissoes/fechar",
        data={
            "vendedor_id": str(vend_id),
            "competencia": "2026-06",
            "vencimento": "2026-07-05",
            "observacao": "Fechamento mensal",
        },
    )
    assert r_fechar.status_code == 200

    fech = db.execute(select(FechamentoComissao)).scalar_one()
    r_hist = client_autenticado.get("/comissoes?aba=historico")
    assert r_hist.status_code == 200
    assert "Carla Vendedora" in r_hist.text

    # Paga a despesa e testa bloqueio + confirmação forte via confirmacao_numero='REABRIR'
    parc = db.execute(select(Parcela).where(Parcela.despesa_id == fech.despesa_id)).scalar_one()
    svc_parc.marcar_paga(db, parc.id, pago_em="2026-07-05")

    r_reabrir_sem = client_autenticado.post(f"/comissoes/fechamentos/{fech.id}/reabrir")
    assert r_reabrir_sem.status_code == 422

    fech_id = fech.id
    r_reabrir_ok = client_autenticado.post(
        f"/comissoes/fechamentos/{fech_id}/reabrir",
        data={"confirmacao_numero": "REABRIR"},
    )
    assert r_reabrir_ok.status_code == 200
    db.expire_all()
    assert db.get(FechamentoComissao, fech_id) is None
