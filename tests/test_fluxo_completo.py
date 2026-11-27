"""Teste ponta a ponta (E2E) simulando um dia real da perfumaria La Vie en Parfum.

Fluxo coberto:
1. Cadastra cadastros base (conta bancária, cartão de crédito, fornecedor, vendedor, cliente).
2. Cadastra produto e lança entrada de estoque.
3. Vende no PDV parcelado com desconto e frete.
4. Paga 1ª parcela -> confirma que comissão ainda NÃO entra no fechamento.
5. Paga última parcela -> confirma quitação.
6. Entrega o pedido.
7. Fecha comissão do vendedor -> confirma base SEM frete (subtotal - desconto).
8. Lança despesa no cartão de crédito -> confirma 1º vencimento automático.
9. Paga fatura do cartão debitando da conta bancária.
10. Consulta dashboard em Competência e em Caixa validando todos os totais.
11. Executa verificar_integridade() e confirma 100% verde.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from app.enums import FormaPagamento, Genero, StatusEntrega, StatusPagamento, TipoDespesa
from app.models import Produto
from app.services import (
    cartoes as svc_cartoes,
    clientes as svc_clientes,
    comissoes as svc_comissoes,
    contas as svc_contas,
    dashboard as svc_dashboard,
    despesas as svc_despesas,
    estoque as svc_estoque,
    financeiro as svc_financeiro,
    fornecedores as svc_fornecedores,
    produtos as svc_produtos,
    vendas as svc_vendas,
    vendedores as svc_vendedores,
)
from app.services.integridade import verificar_integridade
from app.util.datas import competencia, hoje


def test_fluxo_completo_dia_real_perfumaria(db: Session, db_path: Path) -> None:
    dia_hoje = hoje()
    hoje_iso = dia_hoje.isoformat()
    comp_atual = competencia(dia_hoje)

    # 1. Cadastros base: conta, cartão, fornecedor, vendedor e cliente
    conta = svc_contas.criar(
        db,
        svc_contas.ContaBancariaEntrada(
            nome="Nubank PJ",
            banco="Nubank",
            saldo_inicial_cent=100_00,
            saldo_inicial_em="2020-01-01",
        ),
    )
    cartao = svc_cartoes.criar(
        db,
        svc_cartoes.CartaoCreditoEntrada(
            nome="Itaú Black",
            banco="Itaú",
            dia_fechamento=10,
            dia_vencimento=20,
            conta_pagamento_id=conta.id,
        ),
    )
    fornecedor = svc_fornecedores.criar(
        db,
        svc_fornecedores.FornecedorEntrada(nome="Essências Brasil"),
    )
    vendedor = svc_vendedores.criar(
        db,
        svc_vendedores.VendedorEntrada(nome="Ana Consultora", percentual_comissao=20.0),
    )
    cliente = svc_clientes.criar(
        db,
        svc_clientes.ClienteEntrada(nome="Beatriz Cliente", telefone="11999998888"),
    )

    # 2. Cadastra produto e registra entrada de estoque
    produto = svc_produtos.criar(
        db,
        svc_produtos.ProdutoEntrada(
            codigo="LV-100",
            nome="La Vie Rose 100ml",
            genero=Genero.FEMININO,
            custo_cent=35_00,
            preco_cent=100_00,
            estoque_inicial=0,
            estoque_minimo=3,
        ),
    )
    assert produto.estoque == 0

    svc_estoque.registrar_entradas(
        db,
        [svc_estoque.ItemEntradaEstoque(produto_id=produto.id, quantidade=10, observacao="Produção do dia")],
    )
    prod_atual = db.get(Produto, produto.id)
    assert prod_atual is not None
    assert prod_atual.estoque == 10

    # 3. Venda no PDV: 2 un. x R$ 100,00 = R$ 200,00; desconto R$ 20,00; frete R$ 15,00 -> Total R$ 195,00 em 2x
    venda = svc_vendas.criar_venda(
        db,
        svc_vendas.VendaEntrada(
            data_venda=hoje_iso,
            cliente_id=cliente.id,
            vendedor_id=vendedor.id,
            itens=[
                svc_vendas.ItemVendaEntrada(
                    produto_id=produto.id,
                    quantidade=2,
                    preco_unit_cent=100_00,
                    desconto_cent=0,
                )
            ],
            desconto_geral_cent=20_00,
            frete_cent=15_00,
            forma_pagamento=FormaPagamento.A_PRAZO,
            qtd_parcelas=2,
            primeiro_vencimento=hoje_iso,
            recebido_agora=False,
        ),
    )
    assert venda.subtotal_cent == 200_00
    assert venda.desconto_cent == 20_00
    assert venda.frete_cent == 15_00
    assert venda.total_cent == 195_00

    db.expire_all()
    assert db.get(Produto, produto.id).estoque == 8  # type: ignore[union-attr]

    detalhe = svc_vendas.obter_venda_detalhada(db, venda.id)
    assert detalhe["situacao"]["status_pagamento"] == StatusPagamento.PENDENTE.value
    parcelas_venda = detalhe["parcelas"]
    assert len(parcelas_venda) == 2
    assert [p.valor_cent for p in parcelas_venda] == [97_50, 97_50]

    # 4. Paga 1ª parcela -> status PARCIAL; comissão AINDA NÃO entra no fechamento [DECISÃO 2]
    svc_vendas.pagar_parcela_venda(
        db,
        venda.id,
        parcelas_venda[0].id,
        pago_em=hoje_iso,
        conta_id=conta.id,
    )
    detalhe_parcial = svc_vendas.obter_venda_detalhada(db, venda.id)
    assert detalhe_parcial["situacao"]["status_pagamento"] == StatusPagamento.PARCIAL.value

    previa_antes = svc_comissoes.previa_comissao(db, vendedor.id, comp_atual)
    assert previa_antes["qtd_elegiveis"] == 0
    assert previa_antes["pode_fechar"] is False
    assert previa_antes["qtd_aguardando"] == 1
    assert previa_antes["total_aguardando_cent"] == 36_00  # 20% de (200 - 20) = 36,00

    # 5. Paga última parcela -> status PAGO
    svc_vendas.pagar_parcela_venda(
        db,
        venda.id,
        parcelas_venda[1].id,
        pago_em=hoje_iso,
        conta_id=conta.id,
    )
    detalhe_pago = svc_vendas.obter_venda_detalhada(db, venda.id)
    assert detalhe_pago["situacao"]["status_pagamento"] == StatusPagamento.PAGO.value

    # 6. Entrega o pedido
    venda_entregue = svc_vendas.alternar_entrega(db, venda.id)
    assert venda_entregue.status_entrega == StatusEntrega.ENTREGUE.value
    assert venda_entregue.entregue_em is not None

    # 7. Fecha comissão do vendedor -> confirma base SEM frete [DECISÃO 1]
    previa_pronta = svc_comissoes.previa_comissao(db, vendedor.id, comp_atual)
    assert previa_pronta["qtd_elegiveis"] == 1
    assert previa_pronta["total_base_cent"] == 180_00  # 200,00 - 20,00 (exclui frete de 15,00)
    assert previa_pronta["total_comissao_cent"] == 36_00

    fechamento = svc_comissoes.fechar_comissao(
        db,
        vendedor.id,
        comp_atual,
        vencimento=hoje_iso,
        observacao="Fechamento mensal",
    )
    assert fechamento.valor_cent == 36_00
    assert fechamento.despesa_id is not None

    # 8. Lança despesa no cartão de crédito (R$ 60,00)
    despesa_cartao = svc_despesas.criar_despesa(
        db,
        svc_despesas.DespesaEntrada(
            tipo=TipoDespesa.UNICA,
            data_compra=hoje_iso,
            fornecedor_id=fornecedor.id,
            descricao="Frascos e válvulas",
            valor_cent=60_00,
            forma_pagamento=FormaPagamento.CARTAO_CREDITO,
            cartao_id=cartao.id,
            ja_paga=False,
        ),
    )
    det_desp = svc_despesas.obter_despesa_detalhada(db, despesa_cartao.id)
    venc_fatura = det_desp["parcelas"][0].vencimento
    esperado_venc = svc_cartoes.primeiro_vencimento_cartao(
        date.fromisoformat(hoje_iso),
        cartao.dia_fechamento,
        cartao.dia_vencimento,
    ).isoformat()
    assert venc_fatura == esperado_venc

    # 9. Paga fatura do cartão debitando da conta bancária
    faturas_antes = svc_financeiro.faturas_cartao(db, cartao.id)
    assert faturas_antes["total_em_aberto_cent"] == 60_00

    pagas_fatura = svc_financeiro.pagar_fatura(
        db,
        cartao.id,
        vencimento=venc_fatura,
        pago_em=hoje_iso,
    )
    assert len(pagas_fatura) == 1
    assert pagas_fatura[0].conta_id == conta.id

    faturas_depois = svc_financeiro.faturas_cartao(db, cartao.id)
    assert faturas_depois["total_em_aberto_cent"] == 0
    assert faturas_depois["total_pago_cent"] == 60_00

    # Confirma saldo da conta bancária: inicial 100 + venda 195 - fatura 60 = 235,00
    extrato = svc_financeiro.extrato_conta(db, conta.id)
    assert extrato["saldo_atual_cent"] == 235_00

    # 10. Consulta Dashboard em Competência e em Caixa
    dash_comp = svc_dashboard.carregar_dashboard(
        db,
        preset="personalizado",
        inicio=hoje_iso,
        fim=hoje_iso,
        regime="competencia",
        aba="resultado",
    )
    kpis_comp = dash_comp["kpis"]
    assert kpis_comp["receitas_cent"] == 195_00
    assert kpis_comp["despesas_cent"] == 96_00  # comissão 36,00 + cartão 60,00
    assert kpis_comp["lucro_liquido_cent"] == 99_00
    assert kpis_comp["cmv_cent"] == 70_00  # 2 x 35,00
    assert kpis_comp["lucro_bruto_cent"] == 110_00  # (200 - 20) - 70
    assert kpis_comp["a_receber"]["total_cent"] == 0
    assert kpis_comp["a_pagar"]["total_cent"] == 36_00  # comissão ainda pendente

    dash_caixa = svc_dashboard.carregar_dashboard(
        db,
        preset="personalizado",
        inicio=hoje_iso,
        fim=hoje_iso,
        regime="caixa",
        aba="resultado",
    )
    kpis_caixa = dash_caixa["kpis"]
    assert kpis_caixa["receitas_cent"] == 195_00
    assert kpis_caixa["despesas_cent"] == 60_00  # apenas fatura paga
    assert kpis_caixa["lucro_liquido_cent"] == 135_00

    # 11. Integridade do banco 100% verde
    rel = verificar_integridade(db_path)
    assert rel.ok is True
    assert rel.total_falhas == 0
    assert rel.total_ok == 7
