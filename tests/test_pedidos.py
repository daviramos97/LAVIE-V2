"""Testes da Central de Pedidos: filtros, edição, parcelas, cancelamento, exclusão e rotas (Parte 6)."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, MotivoEstoque, StatusEntrega, StatusParcela, StatusVenda
from app.erros import RegraNegocioError
from app.models import ContaBancaria, FechamentoComissao, MovimentoEstoque, Parcela, Produto, Venda, Vendedor
from app.services.vendas import (
    ItemVendaEntrada,
    VendaEdicaoEntrada,
    VendaEntrada,
    VendasFiltro,
    alternar_entrega,
    atualizar_venda,
    cancelar_venda,
    criar_venda,
    estornar_parcela_venda,
    excluir_venda,
    listar_vendas,
    obter_lista_producao,
    obter_venda_detalhada,
    pagar_parcela_venda,
    pagar_todas_parcelas_venda,
    reverter_cancelamento,
)
from app.util.datas import add_meses, hoje


def _seed(db: Session) -> tuple[Produto, Produto, Produto, Vendedor, Vendedor, ContaBancaria]:
    p1 = Produto(codigo="LV-01", nome="Fragrância Âmbar", preco_cent=10000, custo_cent=3000)
    p2 = Produto(codigo="LV-02", nome="Ébano Intenso", preco_cent=15000, custo_cent=4500)
    p3 = Produto(codigo="LV-03", nome="Brisa Cítrica", preco_cent=8000, custo_cent=2500)
    v1 = Vendedor(nome="Camila Souza", percentual_comissao=20.0)
    v2 = Vendedor(nome="Bruno Lima", percentual_comissao=10.0)
    conta = ContaBancaria(nome="Nubank PJ", banco="Nubank")
    db.add_all([p1, p2, p3, v1, v2, conta])
    db.flush()
    for p, qtd in ((p1, 20), (p2, 15), (p3, 10)):
        db.add(MovimentoEstoque(produto_id=p.id, quantidade=qtd, motivo=MotivoEstoque.SALDO_INICIAL.value))
    db.commit()
    db.expire_all()
    return p1, p2, p3, v1, v2, conta


def test_filtros_combinados_e_totais_sem_frete_e_canceladas(db: Session) -> None:
    p1, p2, _, v1, v2, _ = _seed(db)

    # Pedido 1: pago, v1 (20%), sub 200, desc 20, frete 30 -> total 210, comissao 20% de 180 = 36,00
    ped1 = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-05-05", cliente_nome="João Pé-de-Feijão", vendedor_id=v1.id,
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=2)],
            desconto_geral_cent=2000, frete_cent=3000, forma_pagamento=FormaPagamento.PIX, recebido_agora=True,
        ),
    )
    alternar_entrega(db, ped1.id)

    # Pedido 2: atrasado (venc. 2026-05-01 < ref 2026-05-20), v1, p2, frete 10 -> total 160, comissao 30,00
    ped2 = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-05-01", cliente_nome="Maria Cláudia", vendedor_id=v1.id,
            itens=[ItemVendaEntrada(produto_id=p2.id, quantidade=1)],
            frete_cent=1000, forma_pagamento=FormaPagamento.A_PRAZO, primeiro_vencimento="2026-05-01",
        ),
    )

    # Pedido 3: cancelado, v2
    ped3 = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-05-10", cliente_nome="Cliente Cancelado", vendedor_id=v2.id,
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=1)],
            forma_pagamento=FormaPagamento.PIX, recebido_agora=True,
        ),
    )
    cancelar_venda(db, ped3.id)

    ref = date(2026, 5, 20)
    itens_todos, res_todos = listar_vendas(db, VendasFiltro(), data_ref=ref)
    assert (res_todos.total_pedidos, res_todos.total_ativos, res_todos.total_cancelados) == (3, 2, 1)
    assert res_todos.inclui_canceladas is False
    assert res_todos.soma_valor_cent == 37000
    assert res_todos.soma_comissao_cent == 6600  # exclui frete (DECISÃO 1) e ignora cancelada
    assert len(itens_todos) == 3

    # Filtro explícito CANCELADO contabiliza cancelados com flag inclui_canceladas=True
    itens_canc, res_canc = listar_vendas(db, VendasFiltro(status_pagamento="CANCELADO"), data_ref=ref)
    assert res_canc.total_pedidos == 1 and res_canc.inclui_canceladas is True
    assert res_canc.soma_valor_cent == 10000 and res_canc.soma_comissao_cent == 1000
    assert itens_canc[0]["venda"].id == ped3.id

    # Busca combinada: produto sem acento + período + ATRASADO + entrega + vendedor
    itens_comb, res_comb = listar_vendas(
        db,
        VendasFiltro(
            busca="ebano", inicio="2026-05-01", fim="2026-05-03",
            status_pagamento="ATRASADO", status_entrega="A_ENTREGAR", vendedor_id=v1.id,
        ),
        data_ref=ref,
    )
    assert res_comb.total_pedidos == 1 and itens_comb[0]["venda"].id == ped2.id
    assert itens_comb[0]["situacao"]["status_exibicao"] == "ATRASADO"
    assert res_comb.soma_valor_cent == 16000 and res_comb.soma_comissao_cent == 3000

    # Busca por PED-xxxx e por produto sem acento
    assert [i["venda"].id for i in listar_vendas(db, VendasFiltro(busca="PED-0001"), data_ref=ref)[0]] == [ped1.id]
    assert [
        i["venda"].id
        for i in listar_vendas(db, VendasFiltro(busca="fragrancia ambar", status_entrega="ENTREGUE"), data_ref=ref)[0]
    ] == [ped1.id]


def test_edicao_estoque_diferenca_parcelas_e_bloqueio_comissao(db: Session) -> None:
    p1, p2, p3, v1, v2, _ = _seed(db)

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-06-01", vendedor_id=v1.id,
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=3), ItemVendaEntrada(produto_id=p2.id, quantidade=2)],
            forma_pagamento=FormaPagamento.A_PRAZO, qtd_parcelas=3, primeiro_vencimento="2026-06-01",
        ),
    )
    assert (db.get(Produto, p1.id).estoque, db.get(Produto, p2.id).estoque) == (17, 13)  # type: ignore[union-attr]

    p_first = db.execute(select(Parcela).where(Parcela.venda_id == venda.id, Parcela.numero == 1)).scalar_one()
    pagar_parcela_venda(db, venda.id, p_first.id, pago_em="2026-06-02")

    # Aumenta p1 (3->5, -2), remove p2 (2->0, +2), adiciona p3 (0->1, -1) => total 580,00
    atualizar_venda(
        db,
        venda.id,
        VendaEdicaoEntrada(
            data_venda="2026-06-01", vendedor_id=v1.id,
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=5), ItemVendaEntrada(produto_id=p3.id, quantidade=1)],
            forma_pagamento=FormaPagamento.A_PRAZO, qtd_parcelas=2,
            primeiro_vencimento="2026-05-25", observacoes="Pedido ajustado",
        ),
    )
    assert (
        db.get(Produto, p1.id).estoque,  # type: ignore[union-attr]
        db.get(Produto, p2.id).estoque,  # type: ignore[union-attr]
        db.get(Produto, p3.id).estoque,  # type: ignore[union-attr]
    ) == (15, 15, 9)

    det = obter_venda_detalhada(db, venda.id)
    assert det["venda"].total_cent == 58000 and det["venda"].atualizado_em is not None
    assert det["situacao"]["pago_cent"] == 20000 and det["situacao"]["aberto_cent"] == 38000
    assert [(p.numero, p.total_parcelas, p.status, p.vencimento) for p in det["parcelas"]] == [
        (1, 3, StatusParcela.PENDENTE.value, "2026-05-25"),
        (2, 3, StatusParcela.PAGO.value, "2026-06-01"),
        (3, 3, StatusParcela.PENDENTE.value, "2026-06-25"),
    ]
    assert sum(p.valor_cent for p in det["parcelas"]) == 58000

    # Reduzir abaixo do já pago (200,00) -> RegraNegocioError
    with pytest.raises(RegraNegocioError, match="Estorne um pagamento"):
        atualizar_venda(db, venda.id, VendaEdicaoEntrada(itens=[ItemVendaEntrada(produto_id=p3.id, quantidade=1)]))

    # Bloqueio por fechamento de comissão (valores/vendedor bloqueados; obs/entrega permitidos)
    fech = FechamentoComissao(vendedor_id=v1.id, competencia="2026-06", valor_cent=10000)
    db.add(fech)
    db.flush()
    v_db = db.get(Venda, venda.id)
    assert v_db is not None
    v_db.fechamento_comissao_id = fech.id
    db.commit()

    msg_esp = "Esta venda pertence a um fechamento de comissão. Reabra o fechamento antes de editar valores."
    with pytest.raises(RegraNegocioError, match=msg_esp):
        atualizar_venda(
            db,
            venda.id,
            VendaEdicaoEntrada(
                vendedor_id=v2.id,
                itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=5), ItemVendaEntrada(produto_id=p3.id, quantidade=1)],
            ),
        )

    editada = atualizar_venda(
        db, venda.id, VendaEdicaoEntrada(observacoes="Entregar na portaria", status_entrega=StatusEntrega.ENTREGUE)
    )
    assert editada.observacoes == "Entregar na portaria"
    assert editada.status_entrega == StatusEntrega.ENTREGUE.value and editada.entregue_em is not None


def test_cancelar_reverter_e_excluir_invariantes(db: Session) -> None:
    p1, *_ = _seed(db)

    v_ativa = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-07-01", itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=4)],
            forma_pagamento=FormaPagamento.PIX, recebido_agora=True,
        ),
    )
    alternar_entrega(db, v_ativa.id)
    assert db.get(Produto, p1.id).estoque == 16  # type: ignore[union-attr]

    # Cancelar devolve estoque, volta entrega para A_ENTREGAR e cancela parcelas
    cancelar_venda(db, v_ativa.id)
    v_canc = db.get(Venda, v_ativa.id)
    assert v_canc is not None and v_canc.status == StatusVenda.CANCELADA.value and v_canc.cancelada_em is not None
    assert v_canc.status_entrega == StatusEntrega.A_ENTREGAR.value and v_canc.entregue_em is None
    assert db.get(Produto, p1.id).estoque == 20  # type: ignore[union-attr]
    assert all(p.status == StatusParcela.CANCELADO.value and p.pago_em is None for p in obter_venda_detalhada(db, v_ativa.id)["parcelas"])
    with pytest.raises(RegraNegocioError):
        alternar_entrega(db, v_ativa.id)

    # Reverter baixa estoque novamente e restaura parcelas PENDENTE
    reverter_cancelamento(db, v_ativa.id)
    assert db.get(Produto, p1.id).estoque == 16  # type: ignore[union-attr]
    det_r = obter_venda_detalhada(db, v_ativa.id)
    assert det_r["venda"].status == StatusVenda.ATIVA.value and det_r["venda"].cancelada_em is None
    assert all(p.status == StatusParcela.PENDENTE.value for p in det_r["parcelas"])

    # Excluir exige confirmação do número; venda ativa estorna estoque antes de apagar
    with pytest.raises(RegraNegocioError, match="Confirmação inválida"):
        excluir_venda(db, v_ativa.id, "PED-9999")
    with pytest.raises(RegraNegocioError, match="Confirmação inválida"):
        excluir_venda(db, v_ativa.id, "")
    excluir_venda(db, v_ativa.id, "1")
    assert db.get(Venda, v_ativa.id) is None and db.get(Produto, p1.id).estoque == 20  # type: ignore[union-attr]

    # Venda já cancelada: excluir NÃO estorna duas vezes
    v2 = criar_venda(db, VendaEntrada(itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=3)]))
    cancelar_venda(db, v2.id)
    assert db.get(Produto, p1.id).estoque == 20  # type: ignore[union-attr]
    excluir_venda(db, v2.id, f"PED-{v2.numero:04d}")
    assert db.get(Venda, v2.id) is None and db.get(Produto, p1.id).estoque == 20  # type: ignore[union-attr]


def test_fluxo_status_derivado_parcelas(db: Session) -> None:
    p1, _, _, _, _, conta = _seed(db)
    prox_mes = add_meses(hoje(), 1).isoformat()

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda=hoje().isoformat(), itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=2)],
            forma_pagamento=FormaPagamento.A_PRAZO, qtd_parcelas=2, primeiro_vencimento=prox_mes,
        ),
    )
    parcs = obter_venda_detalhada(db, venda.id)["parcelas"]
    assert obter_venda_detalhada(db, venda.id)["situacao"]["status_pagamento"] == "PENDENTE"

    pagar_parcela_venda(db, venda.id, parcs[0].id, pago_em=hoje().isoformat(), conta_id=conta.id)
    assert obter_venda_detalhada(db, venda.id)["situacao"]["status_pagamento"] == "PARCIAL"

    pagar_parcela_venda(db, venda.id, parcs[1].id, pago_em=hoje().isoformat(), conta_id=conta.id)
    assert obter_venda_detalhada(db, venda.id)["situacao"]["status_pagamento"] == "PAGO"

    estornar_parcela_venda(db, venda.id, parcs[1].id)
    assert obter_venda_detalhada(db, venda.id)["situacao"]["status_pagamento"] == "PARCIAL"

    pagar_todas_parcelas_venda(db, venda.id, pago_em=hoje().isoformat(), conta_id=conta.id)
    assert obter_venda_detalhada(db, venda.id)["situacao"]["status_pagamento"] == "PAGO"


def test_rotas_central_de_pedidos(client_autenticado: TestClient, db: Session) -> None:
    p1, _, _, v1, _, conta = _seed(db)
    hoje_iso = hoje().isoformat()
    prox_mes = add_meses(hoje(), 1).isoformat()

    venda = criar_venda(
        db,
        VendaEntrada(
            data_venda=hoje_iso, cliente_nome="Fernanda Oliveira", vendedor_id=v1.id,
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=2)],
            forma_pagamento=FormaPagamento.A_PRAZO, qtd_parcelas=2, primeiro_vencimento=prox_mes,
        ),
    )
    parcs = obter_venda_detalhada(db, venda.id)["parcelas"]

    r_lista = client_autenticado.get("/pedidos")
    assert r_lista.status_code == 200 and "Central de Pedidos" in r_lista.text and "PED-0001" in r_lista.text
    assert client_autenticado.get("/pedidos/linhas?offset=0&q=fernanda").status_code == 200

    r_det = client_autenticado.get(f"/pedidos/{venda.id}")
    assert r_det.status_code == 200 and "Recibo / Imprimir" in r_det.text

    r_ent = client_autenticado.post(f"/pedidos/{venda.id}/entrega", data={"origem": "linha"})
    assert r_ent.status_code == 200 and "Entregue" in r_ent.text

    r_p1 = client_autenticado.post(
        f"/pedidos/{venda.id}/parcelas/{parcs[0].id}/pagar",
        data={"pago_em": hoje_iso, "conta_id": str(conta.id)},
    )
    assert r_p1.status_code == 200 and "Parcial" in r_p1.text and f'id="pedido-row-{venda.id}"' in r_p1.text

    r_tudo = client_autenticado.post(
        f"/pedidos/{venda.id}/pagar-tudo", data={"pago_em": hoje_iso, "conta_id": str(conta.id)}
    )
    assert r_tudo.status_code == 200 and "Pago" in r_tudo.text

    r_est = client_autenticado.post(f"/pedidos/{venda.id}/parcelas/{parcs[1].id}/estornar")
    assert r_est.status_code == 200 and "Parcial" in r_est.text

    r_ed_get = client_autenticado.get(f"/pedidos/{venda.id}/editar")
    assert r_ed_get.status_code == 200 and "Editar pedido PED-0001" in r_ed_get.text and "Parcelas pagas" in r_ed_get.text

    r_ed_post = client_autenticado.post(
        f"/pedidos/{venda.id}/editar",
        json={
            "data_venda": hoje_iso, "cliente_nome": "Fernanda Oliveira", "vendedor_id": v1.id,
            "itens": [{"produto_id": p1.id, "quantidade": 3, "preco_unit": "100,00"}],
            "forma_pagamento": "A_PRAZO", "qtd_parcelas": 1, "primeiro_vencimento": prox_mes,
            "observacoes": "Editado via modal",
        },
    )
    assert r_ed_post.status_code == 200
    db.expire_all()
    assert db.get(Venda, venda.id).total_cent == 30000  # type: ignore[union-attr]

    r_canc = client_autenticado.post(f"/pedidos/{venda.id}/cancelar")
    assert r_canc.status_code == 200 and "Reverter cancelamento" in r_canc.text
    r_rev = client_autenticado.post(f"/pedidos/{venda.id}/reverter")
    assert r_rev.status_code == 200 and "Reverter cancelamento" not in r_rev.text

    assert client_autenticado.post(f"/pedidos/{venda.id}/excluir", data={"confirmacao_numero": "ERRADO"}).status_code == 422
    vid = venda.id
    assert client_autenticado.post(f"/pedidos/{vid}/excluir", data={"confirmacao_numero": "PED-0001"}).status_code == 200
    db.expunge_all()
    assert db.get(Venda, vid) is None


def test_lista_producao_servico_e_rota(client_autenticado: TestClient, db: Session) -> None:
    p1, p2, p3, _, _, _ = _seed(db)

    # Sem pedidos pendentes -> estado vazio amigável e sem auto-print
    r_vazio = client_autenticado.get("/pedidos/lista-producao")
    assert r_vazio.status_code == 200
    assert "Nenhum perfume pendente de produção" in r_vazio.text
    assert "setTimeout(() => window.print()" not in r_vazio.text

    # 2 pedidos ativos A_ENTREGAR (compartilhando p1), 1 ENTREGUE (fora) e 1 CANCELADA (fora)
    criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-08-01",
            cliente_nome="Bianca Souza",
            itens=[ItemVendaEntrada(produto_id=p1.id, quantidade=2)],
            observacoes="Embrulhar para presente",
        ),
    )
    criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-08-03",
            cliente_nome="Carlos Lima",
            itens=[
                ItemVendaEntrada(produto_id=p1.id, quantidade=1),
                ItemVendaEntrada(produto_id=p2.id, quantidade=3),
            ],
        ),
    )
    v_entregue = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-08-02",
            cliente_nome="Já Entregue",
            itens=[ItemVendaEntrada(produto_id=p3.id, quantidade=5)],
        ),
    )
    alternar_entrega(db, v_entregue.id)

    v_canc = criar_venda(
        db,
        VendaEntrada(
            data_venda="2026-08-02",
            cliente_nome="Cancelado",
            itens=[ItemVendaEntrada(produto_id=p3.id, quantidade=4)],
        ),
    )
    cancelar_venda(db, v_canc.id)

    dados = obter_lista_producao(db)
    assert dados["total_pedidos"] == 2
    assert dados["total_produtos"] == 2
    assert dados["total_unidades"] == 6
    por_codigo = {it["codigo"]: it for it in dados["itens"]}
    assert set(por_codigo.keys()) == {"LV-01", "LV-02"}
    assert por_codigo["LV-01"]["quantidade_total"] == 3
    assert len(por_codigo["LV-01"]["pedidos"]) == 2
    assert por_codigo["LV-02"]["quantidade_total"] == 3

    # Botão presente na Central de Pedidos ao lado de Nova venda
    r_ped = client_autenticado.get("/pedidos")
    assert r_ped.status_code == 200
    assert 'href="/pedidos/lista-producao"' in r_ped.text
    assert "Lista de produção" in r_ped.text

    # Página de impressão renderiza itens consolidados, separação por pedido e dispara impressão
    r_prod = client_autenticado.get("/pedidos/lista-producao")
    assert r_prod.status_code == 200
    assert "Lista de Produção" in r_prod.text
    assert "LV-01" in r_prod.text and "LV-02" in r_prod.text
    assert "LV-03" not in r_prod.text
    assert "Bianca Souza" in r_prod.text and "Carlos Lima" in r_prod.text
    assert "Já Entregue" not in r_prod.text and "Cancelado" not in r_prod.text
    assert "Embrulhar para presente" in r_prod.text
    assert "window.print()" in r_prod.text
