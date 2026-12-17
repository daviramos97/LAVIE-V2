"""Testes de Despesas: tipos, parcelas, fornecedor na hora, lote, comissão e rotas."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusParcela, TipoDespesa
from app.erros import RegraNegocioError
from app.models import (
    CustoFixo,
    Despesa,
    FechamentoComissao,
    Fornecedor,
    Parcela,
    Venda,
)
from app.services import custos_fixos as svc_fixos
from app.services import despesas as svc
from app.services.cartoes import CartaoCreditoEntrada, criar as criar_cartao
from app.services.categorias import CategoriaDespesaEntrada, criar as criar_categoria
from app.services.contas import ContaBancariaEntrada, criar as criar_conta
from app.services.fornecedores import FornecedorEntrada, criar as criar_fornecedor
from app.services.parcelas import ParcelaItem
from app.services.vendedores import VendedorEntrada, criar as criar_vendedor


def test_despesa_unica_ja_paga_e_criacao_fornecedor_na_hora(db: Session) -> None:
    conta = criar_conta(db, ContaBancariaEntrada(nome="Nubank PJ"))
    cat = criar_categoria(db, CategoriaDespesaEntrada(nome="Frascos Especiais"))

    d1 = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.UNICA,
            data_compra="2026-11-10",
            fornecedor_nome="Essências São Paulo",
            categoria_id=cat.id,
            descricao="Compra frascos",
            valor_cent=25000,
            forma_pagamento=FormaPagamento.PIX,
            conta_id=conta.id,
            ja_paga=True,
        ),
    )
    assert d1.fornecedor_id is not None
    det = svc.obter_despesa_detalhada(db, d1.id)
    assert det["situacao"]["status_pagamento"] == "PAGO"
    assert len(det["parcelas"]) == 1
    assert det["parcelas"][0].conta_id == conta.id

    # Segundo lançamento com mesmo nome sem acento/caixa diferente reaproveita o fornecedor
    d2 = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.UNICA,
            data_compra="2026-11-15",
            fornecedor_nome="essencias sao paulo",
            valor_cent=10000,
            forma_pagamento=FormaPagamento.BOLETO,
        ),
    )
    assert d2.fornecedor_id == d1.fornecedor_id
    qtd_forn = len(list(db.execute(select(Fornecedor)).scalars()))
    assert qtd_forn == 1


def test_despesa_parcelada_com_cartao_e_edicao_preservando_pagas(db: Session) -> None:
    cartao = criar_cartao(
        db,
        CartaoCreditoEntrada(nome="Itaú", dia_fechamento=28, dia_vencimento=5),
    )
    forn = criar_fornecedor(db, FornecedorEntrada(nome="Vidraria Alfa"))

    # Compra dia 20/03 antes do fechamento 28 -> 1º vencimento automático = 05/04
    desp = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.PARCELADA,
            data_compra="2026-03-20",
            fornecedor_id=forn.id,
            valor_cent=10000,
            forma_pagamento=FormaPagamento.CARTAO_CREDITO,
            cartao_id=cartao.id,
            qtd_parcelas=3,
        ),
    )
    det = svc.obter_despesa_detalhada(db, desp.id)
    assert [p.valor_cent for p in det["parcelas"]] == [3333, 3333, 3334]
    assert sum(p.valor_cent for p in det["parcelas"]) == 10000
    assert [p.vencimento for p in det["parcelas"]] == ["2026-04-05", "2026-05-05", "2026-06-05"]

    # Paga a 1ª parcela (3333)
    svc.pagar_parcela_despesa(db, desp.id, det["parcelas"][0].id, pago_em="2026-04-05")

    # Tentar reduzir valor abaixo do pago (3333) -> bloqueia
    with pytest.raises(RegraNegocioError, match="Estorne um pagamento"):
        svc.atualizar_despesa(db, desp.id, svc.DespesaEdicaoEntrada(valor_cent=3000))

    # Aumentar valor para 15000: preserva a parcela paga (3333) e regenera pendentes (11667 em 2x)
    svc.atualizar_despesa(db, desp.id, svc.DespesaEdicaoEntrada(valor_cent=15000, qtd_parcelas=2))
    det2 = svc.obter_despesa_detalhada(db, desp.id)
    assert det2["despesa"].valor_cent == 15000
    assert det2["situacao"]["status_pagamento"] == "PARCIAL"
    assert det2["situacao"]["qtd_pagas"] == 1
    assert det2["situacao"]["pago_cent"] == 3333
    assert det2["situacao"]["aberto_cent"] == 11667
    assert sum(p.valor_cent for p in det2["parcelas"]) == 15000
    assert [p.numero for p in det2["parcelas"]] == [1, 2, 3]


def test_despesa_parcelada_validacao_soma_customizada(db: Session) -> None:
    forn = criar_fornecedor(db, FornecedorEntrada(nome="Gráfica Beta"))
    with pytest.raises(RegraNegocioError, match="abaixo"):
        svc.criar_despesa(
            db,
            svc.DespesaEntrada(
                tipo=TipoDespesa.PARCELADA,
                data_compra="2026-11-01",
                fornecedor_id=forn.id,
                valor_cent=10000,
                forma_pagamento=FormaPagamento.BOLETO,
                parcelas_customizadas=[
                    ParcelaItem(valor_cent=4000, vencimento="2026-11-10", forma_pagamento="BOLETO"),
                    ParcelaItem(valor_cent=5000, vencimento="2026-12-10", forma_pagamento="BOLETO"),
                ],
            ),
        )


def test_despesa_fixa_cria_custo_fixo_sem_duplicar(db: Session) -> None:
    desp = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.FIXA,
            data_compra="2026-11-10",
            fornecedor_nome="Energia Elétrica",
            descricao="Conta de luz",
            valor_cent=28000,
            forma_pagamento=FormaPagamento.BOLETO,
            dia_vencimento=15,
        ),
    )
    assert desp.tipo == TipoDespesa.FIXA.value
    assert desp.custo_fixo_id is not None
    assert desp.competencia == "2026-11"
    cf = db.get(CustoFixo, desp.custo_fixo_id)
    assert cf is not None and cf.dia_vencimento == 15 and cf.inicio == "2026-11"

    # Rodar gerar_custos_fixos na mesma competência não duplica
    assert svc_fixos.gerar_custos_fixos(db, ate_competencia="2026-11") == 0


def test_comissao_bloqueia_edicao_valor_vendedor_e_exclusao_solta_vendas(db: Session) -> None:
    vend1 = criar_vendedor(db, VendedorEntrada(nome="Ana Vendedora", percentual_comissao=25.0))
    vend2 = criar_vendedor(db, VendedorEntrada(nome="Bruno Vendedor", percentual_comissao=20.0))

    # Cria estrutura de despesa COMISSAO + FechamentoComissao + Venda ligada
    desp_com = Despesa(
        tipo=TipoDespesa.COMISSAO.value,
        data_compra="2026-11-20",
        vendedor_id=vend1.id,
        descricao="Comissão Nov/2026",
        valor_cent=15000,
        forma_pagamento=FormaPagamento.PIX.value,
        competencia="2026-11",
    )
    db.add(desp_com)
    db.flush()
    db.add(
        Parcela(
            despesa_id=desp_com.id,
            numero=1,
            total_parcelas=1,
            valor_cent=15000,
            vencimento="2026-11-25",
            forma_pagamento=FormaPagamento.PIX.value,
            status=StatusParcela.PENDENTE.value,
        )
    )
    fech = FechamentoComissao(
        vendedor_id=vend1.id,
        competencia="2026-11",
        valor_cent=15000,
        despesa_id=desp_com.id,
    )
    db.add(fech)
    db.flush()
    venda = Venda(
        numero=501,
        data_venda="2026-11-05 10:00:00",
        vendedor_id=vend1.id,
        percentual_comissao=25.0,
        subtotal_cent=60000,
        desconto_cent=0,
        frete_cent=0,
        total_cent=60000,
        forma_pagamento=FormaPagamento.PIX.value,
        fechamento_comissao_id=fech.id,
    )
    db.add(venda)
    db.commit()

    # Bloqueia alteração de valor e de vendedor
    with pytest.raises(RegraNegocioError, match="Reabra o fechamento"):
        svc.atualizar_despesa(db, desp_com.id, svc.DespesaEdicaoEntrada(valor_cent=20000))
    with pytest.raises(RegraNegocioError, match="Reabra o fechamento"):
        svc.atualizar_despesa(db, desp_com.id, svc.DespesaEdicaoEntrada(vendedor_id=vend2.id))

    # Permite editar apenas descrição mantendo valor/vendedor
    atualizada = svc.atualizar_despesa(
        db, desp_com.id, svc.DespesaEdicaoEntrada(descricao="Comissão ajustada obs")
    )
    assert atualizada.descricao == "Comissão ajustada obs"

    # Recusa incluir COMISSAO em exclusão em lote
    with pytest.raises(RegraNegocioError, match="não podem ser excluídas em lote"):
        svc.excluir_despesas_em_lote(db, [desp_com.id])

    # Exclusão individual remove o fechamento e solta a venda
    svc.excluir_despesa(db, desp_com.id)
    assert db.get(Despesa, desp_com.id) is None
    assert db.get(FechamentoComissao, fech.id) is None
    venda_apos = db.get(Venda, venda.id)
    assert venda_apos is not None and venda_apos.fechamento_comissao_id is None


def test_lote_pagar_excluir_e_filtros_listar_despesas(db: Session) -> None:
    conta = criar_conta(db, ContaBancariaEntrada(nome="Inter"))
    cat_ins = criar_categoria(db, CategoriaDespesaEntrada(nome="Matéria-prima"))
    cat_mkt = criar_categoria(db, CategoriaDespesaEntrada(nome="Anúncios"))
    f1 = criar_fornecedor(db, FornecedorEntrada(nome="Aromas Áurea"))
    f2 = criar_fornecedor(db, FornecedorEntrada(nome="Agência Criativa"))

    d1 = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.UNICA,
            data_compra="2026-10-01",
            fornecedor_id=f1.id,
            categoria_id=cat_ins.id,
            descricao="Álcool de cereais",
            valor_cent=8000,
            forma_pagamento=FormaPagamento.PIX,
            primeiro_vencimento="2026-10-05",
        ),
    )
    d2 = svc.criar_despesa(
        db,
        svc.DespesaEntrada(
            tipo=TipoDespesa.UNICA,
            data_compra="2026-11-20",
            fornecedor_id=f2.id,
            categoria_id=cat_mkt.id,
            descricao="Tráfego pago",
            valor_cent=12000,
            forma_pagamento=FormaPagamento.PIX,
            primeiro_vencimento="2026-12-05",
        ),
    )

    # Filtro ATRASADO (d1 vence 05/10 < 27/11; d2 vence 05/12)
    itens_atr, resumo_atr = svc.listar_despesas(
        db, svc.DespesasFiltro(status_pagamento="ATRASADO"), data_ref=date(2026, 11, 27)
    )
    assert [it["despesa"].id for it in itens_atr] == [d1.id]
    assert resumo_atr.soma_atrasado_cent == 8000
    assert resumo_atr.qtd_atrasadas == 1

    # Busca sem acentos via norm()
    itens_busca, _ = svc.listar_despesas(db, svc.DespesasFiltro(busca="alcool"))
    assert [it["despesa"].id for it in itens_busca] == [d1.id]

    # Pagamento em lote
    qtd_pagas = svc.pagar_despesas_em_lote(db, [d1.id, d2.id], pago_em="2026-11-27", conta_id=conta.id)
    assert qtd_pagas == 2
    _, resumo_pago = svc.listar_despesas(db, svc.DespesasFiltro(status_pagamento="PAGO"))
    assert resumo_pago.total_despesas == 2
    assert resumo_pago.soma_pago_cent == 20000
    assert resumo_pago.soma_aberto_cent == 0

    # Exclusão em lote
    assert svc.excluir_despesas_em_lote(db, [d1.id, d2.id]) == 2
    itens_fim, _ = svc.listar_despesas(db)
    assert itens_fim == []


def test_rotas_despesas_htmx_e_sugerir_vencimento(client_autenticado: TestClient, db: Session) -> None:
    cartao = criar_cartao(
        db,
        CartaoCreditoEntrada(nome="Nubank", dia_fechamento=28, dia_vencimento=5),
    )
    r = client_autenticado.get("/despesas")
    assert r.status_code == 200
    assert "Despesas" in r.text
    assert "lavie-com-barra-lote" in r.text
    # Garante que o wrapper com x-show da barra em lote não tem d-flex (!important do Bootstrap)
    assert 'x-show="selecionados.length > 0"' in r.text
    bloco_barra = r.text.split('x-show="selecionados.length > 0"', 1)[1].split(">", 1)[0]
    assert "d-flex" not in bloco_barra

    # Sugerir vencimento via HTMX ao selecionar cartão
    r_venc = client_autenticado.get(
        f"/despesas/sugerir-vencimento?data_compra=2026-12-20&cartao_id={cartao.id}",
        headers={"HX-Request": "true"},
    )
    assert r_venc.status_code == 200
    assert 'value="2027-01-05"' in r_venc.text
    assert "Nubank" in r_venc.text

    # Calcular parcelas no servidor
    r_calc = client_autenticado.post(
        "/despesas/calcular-parcelas",
        data={
            "valor": "100,00",
            "qtd_parcelas": "3",
            "primeiro_vencimento": "2027-01-05",
            "forma_pagamento": "CARTAO_CREDITO",
            "modo_calculo": "gerar",
        },
        headers={"HX-Request": "true"},
    )
    assert r_calc.status_code == 200
    assert "33,33" in r_calc.text and "33,34" in r_calc.text

    # Criar despesa via POST
    r_criar = client_autenticado.post(
        "/despesas",
        data={
            "tipo": "PARCELADA",
            "fornecedor_id": "",
            "fornecedor_id_texto": "Fornecedor HTTP",
            "descricao": "Compra teste",
            "valor": "150,00",
            "data_compra": "2026-11-10",
            "forma_pagamento": "CARTAO_CREDITO",
            "cartao_id": str(cartao.id),
            "primeiro_vencimento": "",
            "qtd_parcelas": "3",
        },
        headers={"HX-Request": "true"},
    )
    assert r_criar.status_code == 200
    assert "fecharModal" in r_criar.headers.get("HX-Trigger", "")

    # Lista mostra a despesa criada
    r_lista = client_autenticado.get("/despesas", headers={"HX-Request": "true"})
    assert r_lista.status_code == 200
    assert "Fornecedor HTTP" in r_lista.text

    desp = db.execute(select(Despesa)).scalar_one()
    r_det = client_autenticado.get(f"/despesas/{desp.id}", headers={"HX-Request": "true"})
    assert r_det.status_code == 200
    assert "Fornecedor HTTP" in r_det.text

    parc = db.execute(select(Parcela).where(Parcela.despesa_id == desp.id).order_by(Parcela.numero)).scalars().first()
    assert parc is not None
    r_pagar = client_autenticado.post(
        f"/despesas/{desp.id}/parcelas/{parc.id}/pagar",
        data={"pago_em": "2026-11-27", "conta_id": ""},
        headers={"HX-Request": "true"},
    )
    assert r_pagar.status_code == 200
    assert "Estornar" in r_pagar.text

    r_est = client_autenticado.post(
        f"/despesas/{desp.id}/parcelas/{parc.id}/estornar",
        headers={"HX-Request": "true"},
    )
    assert r_est.status_code == 200

    r_exc = client_autenticado.post(f"/despesas/{desp.id}/excluir", headers={"HX-Request": "true"})
    assert r_exc.status_code == 200
    assert "fecharOffcanvas" in r_exc.headers.get("HX-Trigger", "")


def test_editar_conta_despesa_sincroniza_parcelas_pagas(db: Session) -> None:
    nu = criar_conta(db, ContaBancariaEntrada(nome="Nubank"))
    inter = criar_conta(db, ContaBancariaEntrada(nome="Inter"))
    forn = criar_fornecedor(db, FornecedorEntrada(nome="MEI"))
    d1 = svc.criar_despesa(db, svc.DespesaEntrada(data_compra="2026-10-10", fornecedor_id=forn.id, valor_cent=10000, ja_paga=True))
    svc.atualizar_despesa(db, d1.id, svc.DespesaEdicaoEntrada(conta_id=nu.id))
    assert db.execute(select(Parcela.conta_id).where(Parcela.despesa_id == d1.id)).scalar_one() == nu.id
    svc.atualizar_despesa(db, d1.id, svc.DespesaEdicaoEntrada(conta_id=inter.id))
    assert db.execute(select(Parcela.conta_id).where(Parcela.despesa_id == d1.id)).scalar_one() == inter.id

    d2 = svc.criar_despesa(db, svc.DespesaEntrada(tipo=TipoDespesa.PARCELADA, data_compra="2026-10-10", fornecedor_id=forn.id, valor_cent=20000, qtd_parcelas=2))
    p1, p2 = list(db.execute(select(Parcela).where(Parcela.despesa_id == d2.id).order_by(Parcela.numero)).scalars())
    svc.pagar_parcela_despesa(db, d2.id, p1.id, conta_id=nu.id)
    svc.pagar_parcela_despesa(db, d2.id, p2.id, conta_id=None)
    svc.atualizar_despesa(db, d2.id, svc.DespesaEdicaoEntrada(conta_id=inter.id))
    assert db.get(Parcela, p1.id).conta_id == nu.id
    assert db.get(Parcela, p2.id).conta_id == inter.id
