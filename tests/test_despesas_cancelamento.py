"""Testes de cancelamento e reversão de Despesas (incluindo custos fixos, relatórios e integridade)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusDespesa, StatusParcela, TipoDespesa
from app.erros import RegraNegocioError
from app.models import Despesa, Parcela, vw_situacao_despesa
from app.services import custos_fixos as svc_fixos
from app.services import dashboard as svc_dash
from app.services import despesas as svc
from app.services import financeiro as svc_fin
from app.services import fornecedores as svc_forn
from app.services.contas import ContaBancariaEntrada, criar as criar_conta
from app.services.fornecedores import FornecedorEntrada, criar as criar_fornecedor
from app.services.integridade import verificar_integridade
from app.services.vendedores import VendedorEntrada, criar as criar_vendedor


def _criar_mei_fixo(db: Session) -> tuple[int, Despesa]:
    forn = criar_fornecedor(db, FornecedorEntrada(nome="MEI"))
    cf = svc_fixos.criar(
        db,
        svc_fixos.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="DAS MEI",
            valor_cent=7590,
            dia_vencimento=20,
            forma_pagamento="BOLETO",
            inicio="2026-01",
            fim="2026-03",
        ),
    )
    geradas = svc_fixos.gerar_custos_fixos(db, ate_competencia="2026-02")
    assert geradas == 2
    desp_jan = db.execute(
        select(Despesa).where(Despesa.custo_fixo_id == cf.id, Despesa.competencia == "2026-01")
    ).scalar_one()
    return forn.id, desp_jan


def test_cancelar_despesa_fixa_nao_relanca_e_isenta_somas(db: Session) -> None:
    forn_id, desp_jan = _criar_mei_fixo(db)

    cancelada = svc.cancelar_despesa(db, desp_jan.id)
    assert cancelada.status == StatusDespesa.CANCELADA.value
    assert cancelada.cancelada_em is not None
    assert cancelada.valor_cent == 7590  # preservado no histórico

    parcs = list(db.execute(select(Parcela).where(Parcela.despesa_id == desp_jan.id)).scalars())
    assert len(parcs) == 1
    assert parcs[0].status == StatusParcela.CANCELADO.value
    assert parcs[0].pago_em is None
    assert parcs[0].conta_id is None

    sit = db.execute(
        select(vw_situacao_despesa).where(vw_situacao_despesa.c.despesa_id == desp_jan.id)
    ).mappings().one()
    assert sit["status_pagamento"] == "CANCELADO"
    assert sit["aberto_cent"] == 0
    assert sit["pago_cent"] == 0

    # Gerar novamente para a mesma competência NÃO recria a despesa cancelada
    assert svc_fixos.gerar_custos_fixos(db, ate_competencia="2026-02") == 0
    # Projetar para a mesma competência também NÃO projeta
    assert svc_fixos.projetar_custos_fixos(db, "2026-01") == []

    # Listagem e resumo de despesas (TODOS exclui cancelada das somas)
    itens, resumo = svc.listar_despesas(db, data_ref=date(2026, 2, 1))
    assert resumo.total_despesas == 2
    assert resumo.total_ativas == 1
    assert resumo.total_canceladas == 1
    assert resumo.soma_valor_cent == 7590
    assert resumo.soma_aberto_cent == 7590
    assert resumo.qtd_atrasadas == 0

    # Filtro CANCELADO exibe apenas a cancelada e soma o valor isentado
    itens_c, resumo_c = svc.listar_despesas(
        db, {"status_pagamento": "CANCELADO"}, data_ref=date(2026, 2, 1)
    )
    assert len(itens_c) == 1
    assert itens_c[0]["despesa"].id == desp_jan.id
    assert resumo_c.inclui_canceladas is True
    assert resumo_c.soma_valor_cent == 7590

    # Contas a pagar e previsão mensal excluem cancelada
    _, total_ap, res_ap = svc_fin.contas_a_pagar(db, {"status": "TODAS"}, data_ref=date(2026, 2, 1))
    assert total_ap == 1
    assert res_ap.total_aberto_cent == 7590
    prev = svc_fin.previsao_mensal(db, meses_futuros=1, data_ref=date(2026, 2, 1))
    assert prev["vencidas"]["qtd_despesas"] == 0

    # Dashboard (competência) e fornecedor excluem cancelada
    kpis = svc_dash.kpis_gerais(
        db, date(2026, 1, 1), date(2026, 1, 31), date(2025, 12, 1), date(2025, 12, 31), "competencia"
    )
    assert kpis["despesas_cent"] == 0
    ad = svc_dash.aba_despesas(
        db, date(2026, 1, 1), date(2026, 1, 31), date(2025, 12, 1), date(2025, 12, 31)
    )
    assert ad["total_cent"] == 0
    ar = svc_dash.aba_resultado(db, date(2026, 1, 1), date(2026, 1, 31), "competencia")
    assert ar["dre"]["despesas_operacionais_cent"] == 0

    det_forn = svc_forn.obter_detalhe(db, forn_id)
    assert det_forn["qtd_despesas"] == 1
    assert det_forn["total_comprado_cent"] == 7590


def test_cancelar_bloqueios_reversao_e_lote(db: Session) -> None:
    conta = criar_conta(db, ContaBancariaEntrada(nome="Inter"))
    forn = criar_fornecedor(db, FornecedorEntrada(nome="Fornecedor X"))
    d1 = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.UNICA,
            data_compra="2026-11-10",
            fornecedor_id=forn.id,
            valor_cent=10000,
            forma_pagamento=FormaPagamento.PIX,
            conta_id=conta.id,
            ja_paga=True,
        ),
    )
    parc_id = db.execute(select(Parcela.id).where(Parcela.despesa_id == d1.id)).scalar_one()

    # Cancelar despesa já paga limpa pago_em e conta_id
    svc.cancelar_despesa(db, d1.id)
    parc = db.get(Parcela, parc_id)
    assert parc is not None and parc.status == StatusParcela.CANCELADO.value
    assert parc.pago_em is None and parc.conta_id is None

    # Bloqueios em despesa cancelada
    with pytest.raises(RegraNegocioError, match="já está cancelada"):
        svc.cancelar_despesa(db, d1.id)
    with pytest.raises(RegraNegocioError, match="não pode ser editada"):
        svc.atualizar_despesa(db, d1.id, svc.DespesaEdicaoEntrada(descricao="Tentativa"))
    with pytest.raises(RegraNegocioError, match="despesa cancelada"):
        svc.pagar_parcela_despesa(db, d1.id, parc_id)
    with pytest.raises(RegraNegocioError, match="despesa cancelada"):
        svc.estornar_parcela_despesa(db, d1.id, parc_id)
    with pytest.raises(RegraNegocioError, match="despesa cancelada"):
        svc.pagar_todas_parcelas_despesa(db, d1.id)

    # Reverter cancelamento reabre parcela como PENDENTE
    reativada = svc.reverter_cancelamento_despesa(db, d1.id)
    assert reativada.status == StatusDespesa.ATIVA.value
    assert reativada.cancelada_em is None
    parc = db.get(Parcela, parc_id)
    assert parc is not None and parc.status == StatusParcela.PENDENTE.value

    with pytest.raises(RegraNegocioError, match="não está cancelada"):
        svc.reverter_cancelamento_despesa(db, d1.id)

    # Comissão não pode ser cancelada (individual nem em lote)
    vend = criar_vendedor(db, VendedorEntrada(nome="Vendedor Y"))
    d_com = Despesa(
        tipo=TipoDespesa.COMISSAO.value,
        data_compra="2026-11-15",
        vendedor_id=vend.id,
        valor_cent=5000,
        forma_pagamento="PIX",
    )
    db.add(d_com)
    db.flush()
    db.add(
        Parcela(
            despesa_id=d_com.id,
            numero=1,
            total_parcelas=1,
            valor_cent=5000,
            vencimento="2026-11-15",
            forma_pagamento="PIX",
        )
    )
    db.commit()

    with pytest.raises(RegraNegocioError, match="comissão não podem ser canceladas"):
        svc.cancelar_despesa(db, d_com.id)
    with pytest.raises(RegraNegocioError, match="comissão não podem ser canceladas"):
        svc.cancelar_despesas_em_lote(db, [d1.id, d_com.id])

    # Cancelamento em lote
    assert svc.cancelar_despesas_em_lote(db, [d1.id]) == 1
    with pytest.raises(RegraNegocioError, match="já estão canceladas"):
        svc.cancelar_despesas_em_lote(db, [d1.id])


def test_integridade_com_despesa_cancelada(db: Session, db_path: Path) -> None:
    _, desp_jan = _criar_mei_fixo(db)
    svc.cancelar_despesa(db, desp_jan.id)
    rel = verificar_integridade(db_path)
    assert rel.ok is True

    # Forçar inconsistência: despesa cancelada com parcela pendente
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE parcelas SET status = 'PENDENTE' WHERE despesa_id = ?", (desp_jan.id,))
        conn.commit()
    finally:
        conn.close()
    rel_err = verificar_integridade(db_path)
    item = next(v for v in rel_err.verificacoes if v.codigo == "consistencia_cancelamento")
    assert item.ok is False


def test_rotas_cancelar_reverter_e_lote(client_autenticado: TestClient, db: Session) -> None:
    _, desp_jan = _criar_mei_fixo(db)

    r_canc = client_autenticado.post(f"/despesas/{desp_jan.id}/cancelar")
    assert r_canc.status_code == 200
    assert "Despesa cancelada" in r_canc.text
    assert "Reverter cancelamento" in r_canc.text
    assert "não será relançada automaticamente" in json.loads(r_canc.headers["HX-Trigger"])["mostrarToast"]["mensagem"].lower()

    # Editar bloqueado para cancelada
    r_ed = client_autenticado.get(f"/despesas/{desp_jan.id}/editar")
    assert r_ed.status_code == 422

    # Filtro CANCELADO na tela
    r_list = client_autenticado.get("/despesas?status_pagamento=CANCELADO")
    assert r_list.status_code == 200
    assert "linha-inativa" in r_list.text

    # Reverter
    r_rev = client_autenticado.post(f"/despesas/{desp_jan.id}/reverter")
    assert r_rev.status_code == 200
    assert "Despesa cancelada" not in r_rev.text

    # Cancelar em lote via rota (usada também em Contas a Pagar)
    r_lote = client_autenticado.post("/despesas/lote/cancelar", data={"despesa_ids": [str(desp_jan.id)]})
    assert r_lote.status_code == 200
    payload = json.loads(r_lote.headers["HX-Trigger"])
    assert payload["atualizarLista"] is True
    assert payload["limparSelecaoDespesas"] is True
    assert payload["limparSelecaoParcelas"] is True

    # Contas a pagar exibe o botão Cancelar selecionadas e o data-despesa-id nas parcelas pendentes
    r_pagar = client_autenticado.get("/financeiro/pagar")
    assert r_pagar.status_code == 200
    assert "Cancelar selecionadas" in r_pagar.text
    assert "data-despesa-id=" in r_pagar.text


def test_pagar_despesa_com_valor_real_diferente_juros_e_desconto(
    db: Session,
    db_path: Path,
    client_autenticado: TestClient,
) -> None:
    _, desp_jan = _criar_mei_fixo(db)
    parc_id = db.execute(select(Parcela.id).where(Parcela.despesa_id == desp_jan.id)).scalar_one()
    cf_id = desp_jan.custo_fixo_id

    # Pagar com juros/multa via rota do offcanvas de despesas (75,90 -> 88,45)
    r = client_autenticado.post(
        f"/despesas/{desp_jan.id}/parcelas/{parc_id}/pagar",
        data={"pago_em": "2026-01-25", "valor_pago": "88,45"},
    )
    assert r.status_code == 200
    assert "88,45" in json.loads(r.headers["HX-Trigger"])["mostrarToast"]["mensagem"]

    db.expire_all()
    desp_atual = db.get(Despesa, desp_jan.id)
    parc_atual = db.get(Parcela, parc_id)
    assert desp_atual is not None and desp_atual.valor_cent == 8845
    assert parc_atual is not None and parc_atual.valor_cent == 8845
    assert parc_atual.status == StatusParcela.PAGO.value

    # Modelo de custo fixo permanece inalterado (75,90) para meses futuros
    assert svc_fixos.obter(db, cf_id).valor_cent == 7590

    # Pagar outra parcela (fevereiro) com desconto via modal do financeiro (75,90 -> 70,00)
    desp_fev = db.execute(
        select(Despesa).where(Despesa.custo_fixo_id == cf_id, Despesa.competencia == "2026-02")
    ).scalar_one()
    parc_fev_id = db.execute(select(Parcela.id).where(Parcela.despesa_id == desp_fev.id)).scalar_one()
    r_modal = client_autenticado.get(f"/financeiro/parcelas/{parc_fev_id}/pagar")
    assert r_modal.status_code == 200
    assert "Valor real pago" in r_modal.text

    r_fin = client_autenticado.post(
        f"/financeiro/parcelas/{parc_fev_id}/pagar",
        data={"pago_em": "2026-02-20", "valor_pago": "70,00"},
    )
    assert r_fin.status_code == 200
    db.expire_all()
    assert db.get(Despesa, desp_fev.id).valor_cent == 7000
    assert db.get(Parcela, parc_fev_id).valor_cent == 7000

    # Integridade 7/7 continua verde após ajustes de valor
    assert verificar_integridade(db_path).ok is True

    # Não permite alterar valor ao pagar despesa de COMISSAO
    vend = criar_vendedor(db, VendedorEntrada(nome="Vendedor Z"))
    d_com = Despesa(
        tipo=TipoDespesa.COMISSAO.value,
        data_compra="2026-02-20",
        vendedor_id=vend.id,
        valor_cent=5000,
        forma_pagamento="PIX",
    )
    db.add(d_com)
    db.flush()
    p_com = Parcela(
        despesa_id=d_com.id,
        numero=1,
        total_parcelas=1,
        valor_cent=5000,
        vencimento="2026-02-20",
        forma_pagamento="PIX",
    )
    db.add(p_com)
    db.commit()
    with pytest.raises(RegraNegocioError, match="comissão"):
        svc.pagar_parcela_despesa(db, d_com.id, p_com.id, valor_cent=5500)


def test_toast_desfazer_pagamento_com_valor_alterado_e_lotes(
    db: Session,
    client_autenticado: TestClient,
) -> None:
    _, desp_jan = _criar_mei_fixo(db)
    parc_id = db.execute(select(Parcela.id).where(Parcela.despesa_id == desp_jan.id)).scalar_one()

    # Pagar com valor diferente via financeiro -> toast traz duracao=5000 e acao Desfazer com valor_anterior_cent
    r_pag = client_autenticado.post(
        f"/financeiro/parcelas/{parc_id}/pagar",
        data={"pago_em": "2026-01-25", "valor_pago": "92,00"},
    )
    assert r_pag.status_code == 200
    t_pag = json.loads(r_pag.headers["HX-Trigger"])["mostrarToast"]
    assert t_pag["duracao"] == 5000
    assert t_pag["acao"]["rotulo"] == "Desfazer"
    assert t_pag["acao"]["dados"]["valor_anterior_cent"] == "7590"

    # Acionar Desfazer restaura status PENDENTE e valor original 7590 na parcela e na despesa
    r_undo = client_autenticado.post(t_pag["acao"]["url"], data=t_pag["acao"]["dados"])
    assert r_undo.status_code == 200
    db.expire_all()
    assert db.get(Parcela, parc_id).status == StatusParcela.PENDENTE.value
    assert db.get(Parcela, parc_id).valor_cent == 7590
    assert db.get(Despesa, desp_jan.id).valor_cent == 7590

    # Pagar em lote -> Desfazer via /despesas/lote/estornar
    r_lp = client_autenticado.post("/despesas/lote/pagar", data={"despesa_ids": [str(desp_jan.id)]})
    t_lp = json.loads(r_lp.headers["HX-Trigger"])["mostrarToast"]
    assert t_lp["acao"]["url"] == "/despesas/lote/estornar"
    r_lu = client_autenticado.post(t_lp["acao"]["url"], data=t_lp["acao"]["dados"])
    assert r_lu.status_code == 200
    db.expire_all()
    assert db.get(Parcela, parc_id).status == StatusParcela.PENDENTE.value

    # Cancelar em lote -> Desfazer via /despesas/lote/reverter
    r_lc = client_autenticado.post("/despesas/lote/cancelar", data={"despesa_ids": [str(desp_jan.id)]})
    t_lc = json.loads(r_lc.headers["HX-Trigger"])["mostrarToast"]
    assert t_lc["duracao"] == 5000
    assert t_lc["acao"]["url"] == "/despesas/lote/reverter"
    r_lcu = client_autenticado.post(t_lc["acao"]["url"], data=t_lc["acao"]["dados"])
    assert r_lcu.status_code == 200
    db.expire_all()
    assert db.get(Despesa, desp_jan.id).status == StatusDespesa.ATIVA.value


def test_pagar_despesa_atualiza_conta_na_despesa(db: Session) -> None:
    conta_inter = criar_conta(db, ContaBancariaEntrada(nome="Inter - Davi Ramos"))
    _, desp_jan = _criar_mei_fixo(db)
    assert desp_jan.conta_id is None
    parc_id = db.execute(select(Parcela.id).where(Parcela.despesa_id == desp_jan.id)).scalar_one()

    svc.pagar_parcela_despesa(db, desp_jan.id, parc_id, conta_id=conta_inter.id)
    db.expire_all()
    assert db.get(Despesa, desp_jan.id).conta_id == conta_inter.id
    linha = svc.obter_linha_despesa(db, desp_jan.id)
    assert linha["conta_nome"] == "Inter - Davi Ramos"

    # Também funciona no pagamento em lote
    desp_fev = db.execute(
        select(Despesa).where(Despesa.custo_fixo_id == desp_jan.custo_fixo_id, Despesa.competencia == "2026-02")
    ).scalar_one()
    svc.pagar_despesas_em_lote(db, [desp_fev.id], conta_id=conta_inter.id)
    db.expire_all()
    assert db.get(Despesa, desp_fev.id).conta_id == conta_inter.id


