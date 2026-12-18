"""Testes do serviço e das rotas do Dashboard Executivo (Parte 9)."""

from __future__ import annotations

import json
import re
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, Genero, StatusVenda, TipoDespesa
from app.models import (
    CategoriaDespesa,
    Cliente,
    Despesa,
    Fornecedor,
    MovimentoEstoque,
    Parcela,
    Produto,
    Venda,
    VendaItem,
    Vendedor,
)
from app.services import dashboard as svc_dash
from app.services import despesas as svc_desp
from app.services import estoque as svc_est
from app.services import financeiro as svc_fin
from app.services import vendas as svc_vendas

_RE_JSON_GRAFICOS = re.compile(
    r'<script id="dashboard-graficos-dados" type="application/json">(.*?)</script>',
    re.DOTALL,
)


def _obter_ou_criar_categoria(db: Session, nome: str) -> CategoriaDespesa:
    cat = db.execute(select(CategoriaDespesa).where(CategoriaDespesa.nome == nome)).scalar_one_or_none()
    if cat is None:
        cat = CategoriaDespesa(nome=nome)
        db.add(cat)
        db.flush()
    return cat


def _popular_cenario_completo(db: Session) -> dict[str, int]:
    """Cria cenário rico com vendas ativas/canceladas/pagas/pendentes e despesas em meses distintos."""
    cat_insumos = _obter_ou_criar_categoria(db, "Insumos")
    cat_comissao = _obter_ou_criar_categoria(db, "Comissões")

    forn = Fornecedor(nome="Fornecedor Essências")
    vend1 = Vendedor(nome="Ana Vendedora", percentual_comissao=20.0)
    vend2 = Vendedor(nome="Bruno Vendedor", percentual_comissao=10.0)
    cli_recorrente = Cliente(nome="Maria Recorrente")
    cli_novo = Cliente(nome="João Primeira")
    cli_cancelado = Cliente(nome="Carlos Cancelado")
    db.add_all([forn, vend1, vend2, cli_recorrente, cli_novo, cli_cancelado])
    db.flush()

    p_fem = Produto(codigo="P001", nome="Perfume Rose 50ml", genero=Genero.FEMININO.value, custo_cent=4000, preco_cent=10000, estoque_minimo=5)
    p_masc = Produto(codigo="P002", nome="Perfume Noir 100ml", genero=Genero.MASCULINO.value, custo_cent=5000, preco_cent=15000, estoque_minimo=5)
    p_uni = Produto(codigo="P003", nome="Perfume Citrus 50ml", genero=Genero.UNISSEX.value, custo_cent=3000, preco_cent=8000, estoque_minimo=10)
    db.add_all([p_fem, p_masc, p_uni])
    db.flush()

    # Estoque via movimentos (trigger): p_fem=10 (ok), p_masc=3 (<=5 alerta), p_uni=-1 (negativo + alerta)
    db.add_all([
        MovimentoEstoque(produto_id=p_fem.id, quantidade=10, motivo="SALDO_INICIAL"),
        MovimentoEstoque(produto_id=p_masc.id, quantidade=3, motivo="SALDO_INICIAL"),
        MovimentoEstoque(produto_id=p_uni.id, quantidade=-1, motivo="AJUSTE", observacao="Encomenda"),
    ])

    # Venda 1 (Outubro): R$ 100,00 paga em Outubro (Maria Recorrente — 1ª compra)
    v1 = Venda(
        numero=1, data_venda="2026-10-10 10:00:00", cliente_id=cli_recorrente.id,
        vendedor_id=vend1.id, percentual_comissao=20.0,
        subtotal_cent=10000, desconto_cent=0, frete_cent=0, total_cent=10000,
        forma_pagamento=FormaPagamento.PIX.value, status=StatusVenda.ATIVA.value,
    )
    # Venda 2 (Outubro, paga em Novembro): R$ 150,00 - R$ 10 desc + R$ 5 frete = R$ 145,00 (João? Não, Maria em Out)
    v2 = Venda(
        numero=2, data_venda="2026-10-20 14:00:00", cliente_id=cli_recorrente.id,
        vendedor_id=vend2.id, percentual_comissao=10.0,
        subtotal_cent=15000, desconto_cent=1000, frete_cent=500, total_cent=14500,
        forma_pagamento=FormaPagamento.A_PRAZO.value, status=StatusVenda.ATIVA.value,
    )
    # Venda 3 (Novembro, paga em Novembro): R$ 200,00 (Maria Recorrente — recorrente!)
    v3 = Venda(
        numero=3, data_venda="2026-11-05 11:00:00", cliente_id=cli_recorrente.id,
        vendedor_id=vend1.id, percentual_comissao=20.0,
        subtotal_cent=20000, desconto_cent=0, frete_cent=0, total_cent=20000,
        forma_pagamento=FormaPagamento.PIX.value, status=StatusVenda.ATIVA.value,
    )
    # Venda 4 (Novembro, pendente vencida): R$ 80,00 (João Primeira — 1ª compra)
    v4 = Venda(
        numero=4, data_venda="2026-11-12 15:00:00", cliente_id=cli_novo.id,
        vendedor_id=vend2.id, percentual_comissao=10.0,
        subtotal_cent=8000, desconto_cent=0, frete_cent=0, total_cent=8000,
        forma_pagamento=FormaPagamento.A_PRAZO.value, status=StatusVenda.ATIVA.value,
    )
    # Venda 5 (Novembro, CANCELADA): R$ 500,00 — nunca pode entrar em nada!
    v5 = Venda(
        numero=5, data_venda="2026-11-15 16:00:00", cliente_id=cli_cancelado.id,
        vendedor_id=vend1.id, percentual_comissao=20.0,
        subtotal_cent=50000, desconto_cent=0, frete_cent=0, total_cent=50000,
        forma_pagamento=FormaPagamento.PIX.value, status=StatusVenda.CANCELADA.value,
        cancelada_em="2026-11-16 09:00:00",
    )
    db.add_all([v1, v2, v3, v4, v5])
    db.flush()

    db.add_all([
        VendaItem(venda_id=v1.id, produto_id=p_fem.id, produto_nome=p_fem.nome, quantidade=1, preco_unit_cent=10000, custo_unit_cent=4000, desconto_cent=0, subtotal_cent=10000),
        VendaItem(venda_id=v2.id, produto_id=p_masc.id, produto_nome=p_masc.nome, quantidade=1, preco_unit_cent=15000, custo_unit_cent=5000, desconto_cent=0, subtotal_cent=15000),
        VendaItem(venda_id=v3.id, produto_id=p_fem.id, produto_nome=p_fem.nome, quantidade=2, preco_unit_cent=10000, custo_unit_cent=4000, desconto_cent=0, subtotal_cent=20000),
        VendaItem(venda_id=v4.id, produto_id=p_uni.id, produto_nome=p_uni.nome, quantidade=1, preco_unit_cent=8000, custo_unit_cent=3000, desconto_cent=0, subtotal_cent=8000),
        VendaItem(venda_id=v5.id, produto_id=p_masc.id, produto_nome=p_masc.nome, quantidade=5, preco_unit_cent=10000, custo_unit_cent=5000, desconto_cent=0, subtotal_cent=50000),
    ])

    db.add_all([
        Parcela(venda_id=v1.id, numero=1, total_parcelas=1, valor_cent=10000, vencimento="2026-10-10", forma_pagamento="PIX", status="PAGO", pago_em="2026-10-10"),
        Parcela(venda_id=v2.id, numero=1, total_parcelas=1, valor_cent=14500, vencimento="2026-11-02", forma_pagamento="A_PRAZO", status="PAGO", pago_em="2026-11-02"),
        Parcela(venda_id=v3.id, numero=1, total_parcelas=1, valor_cent=20000, vencimento="2026-11-05", forma_pagamento="PIX", status="PAGO", pago_em="2026-11-05"),
        Parcela(venda_id=v4.id, numero=1, total_parcelas=1, valor_cent=8000, vencimento="2026-11-15", forma_pagamento="A_PRAZO", status="PENDENTE"),
        Parcela(venda_id=v5.id, numero=1, total_parcelas=1, valor_cent=50000, vencimento="2026-11-15", forma_pagamento="PIX", status="CANCELADO"),
    ])

    # Despesa 1 (Outubro, paga em Outubro): R$ 60,00
    d1 = Despesa(tipo=TipoDespesa.UNICA.value, data_compra="2026-10-12", fornecedor_id=forn.id, categoria_id=cat_insumos.id, descricao="Frascos", valor_cent=6000, forma_pagamento="PIX")
    # Despesa 2 (Outubro, paga em Novembro): R$ 90,00
    d2 = Despesa(tipo=TipoDespesa.UNICA.value, data_compra="2026-10-25", fornecedor_id=forn.id, categoria_id=cat_insumos.id, descricao="Essência", valor_cent=9000, forma_pagamento="BOLETO")
    # Despesa 3 (Novembro, pendente vencida): R$ 100,00
    d3 = Despesa(tipo=TipoDespesa.UNICA.value, data_compra="2026-11-10", fornecedor_id=forn.id, categoria_id=cat_insumos.id, descricao="Álcool", valor_cent=10000, forma_pagamento="BOLETO")
    # Despesa 4 (Novembro, comissão paga em Novembro): R$ 40,00
    d4 = Despesa(tipo=TipoDespesa.COMISSAO.value, data_compra="2026-11-18", vendedor_id=vend1.id, categoria_id=cat_comissao.id, descricao="Comissão Out/26", valor_cent=4000, forma_pagamento="PIX")
    db.add_all([d1, d2, d3, d4])
    db.flush()

    db.add_all([
        Parcela(despesa_id=d1.id, numero=1, total_parcelas=1, valor_cent=6000, vencimento="2026-10-12", forma_pagamento="PIX", status="PAGO", pago_em="2026-10-12"),
        Parcela(despesa_id=d2.id, numero=1, total_parcelas=1, valor_cent=9000, vencimento="2026-11-08", forma_pagamento="BOLETO", status="PAGO", pago_em="2026-11-08"),
        Parcela(despesa_id=d3.id, numero=1, total_parcelas=1, valor_cent=10000, vencimento="2026-11-12", forma_pagamento="BOLETO", status="PENDENTE"),
        Parcela(despesa_id=d4.id, numero=1, total_parcelas=1, valor_cent=4000, vencimento="2026-11-18", forma_pagamento="PIX", status="PAGO", pago_em="2026-11-18"),
    ])
    db.commit()
    db.expire_all()
    return {"p_fem": p_fem.id, "p_masc": p_masc.id, "p_uni": p_uni.id}


def test_resolver_periodo_e_granularidade() -> None:
    ref = date(2026, 11, 20)

    d_ini, d_fim, p_ini, p_fim = svc_dash.resolver_periodo("mes_atual", data_ref=ref)
    assert (d_ini, d_fim) == (date(2026, 11, 1), date(2026, 11, 30))
    assert (p_fim - p_ini).days == (d_fim - d_ini).days
    assert p_fim == date(2026, 10, 31)
    assert svc_dash.granularidade_eixo(d_ini, d_fim) == "diario"

    d_ini, d_fim, p_ini, p_fim = svc_dash.resolver_periodo("mes_anterior", data_ref=ref)
    assert (d_ini, d_fim) == (date(2026, 10, 1), date(2026, 10, 31))
    assert (p_fim - p_ini).days == 30

    d_ini, d_fim, _, _ = svc_dash.resolver_periodo("ultimos_30d", data_ref=ref)
    assert (d_fim - d_ini).days + 1 == 30

    d_ini, d_fim, _, _ = svc_dash.resolver_periodo("trimestre", data_ref=ref)
    assert (d_ini, d_fim) == (date(2026, 10, 1), date(2026, 12, 31))
    assert svc_dash.granularidade_eixo(d_ini, d_fim) == "semanal"

    d_ini, d_fim, _, _ = svc_dash.resolver_periodo("ano_atual", data_ref=ref)
    assert (d_ini, d_fim) == (date(2026, 1, 1), date(2026, 12, 31))
    assert svc_dash.granularidade_eixo(d_ini, d_fim) == "mensal"

    # Fronteiras exatas de granularidade: 45d diário, 46d e 180d semanal, 181d mensal
    assert svc_dash.granularidade_eixo(date(2026, 1, 1), date(2026, 2, 14)) == "diario"
    assert svc_dash.granularidade_eixo(date(2026, 1, 1), date(2026, 2, 15)) == "semanal"
    assert svc_dash.granularidade_eixo(date(2026, 1, 1), date(2026, 6, 29)) == "semanal"
    assert svc_dash.granularidade_eixo(date(2026, 1, 1), date(2026, 6, 30)) == "mensal"

    # Personalizado invertido é normalizado sem erro
    d_ini, d_fim, _, _ = svc_dash.resolver_periodo("personalizado", "2026-11-20", "2026-11-10", data_ref=ref)
    assert (d_ini, d_fim) == (date(2026, 11, 10), date(2026, 11, 20))


def test_competencia_vs_caixa_cancelada_e_comparacao(db: Session) -> None:
    _popular_cenario_completo(db)
    ref = date(2026, 11, 20)
    d_ini, d_fim = date(2026, 11, 1), date(2026, 11, 30)
    prev_ini, prev_fim = date(2026, 10, 1), date(2026, 10, 31)

    # COMPETÊNCIA em Novembro:
    # Vendas ativas em Nov: v3 (20000) + v4 (8000) = 28000 (v5 cancelada 50000 EXCLUÍDA!)
    # Despesas em Nov: d3 (10000) + d4 (4000) = 14000
    # CMV em Nov: 2*4000 + 1*3000 = 11000 (v5 excluída!) -> lucro bruto = 28000 - 11000 = 17000
    # Anterior (Out): vendas v1 (10000) + v2 (14500) = 24500; despesas d1 (6000) + d2 (9000) = 15000
    kpi_comp = svc_dash.kpis_gerais(db, d_ini, d_fim, prev_ini, prev_fim, "competencia", data_ref=ref)
    assert kpi_comp["receitas_cent"] == 28000
    assert kpi_comp["despesas_cent"] == 14000
    assert kpi_comp["lucro_liquido_cent"] == 14000
    assert kpi_comp["margem_pct"] == 50.0
    assert kpi_comp["cmv_cent"] == 11000
    assert kpi_comp["lucro_bruto_cent"] == 17000
    assert kpi_comp["qtd_pedidos"] == 2
    assert kpi_comp["receitas_var_pct"] == round(((28000 - 24500) / 24500) * 100, 1)
    assert kpi_comp["despesas_var_pct"] == round(((14000 - 15000) / 15000) * 100, 1)

    # Pendências globais e estoque
    assert kpi_comp["a_receber"]["total_cent"] == 8000
    assert kpi_comp["a_receber"]["vencido_cent"] == 8000
    assert kpi_comp["a_pagar"]["total_cent"] == 10000
    assert kpi_comp["a_pagar"]["vencido_cent"] == 10000
    assert kpi_comp["estoque"]["total_itens"] == 12
    assert kpi_comp["estoque"]["alertas"] == 2

    # CAIXA em Novembro:
    # Entradas pagas em Nov: v2 (14500, paga 02/11) + v3 (20000, paga 05/11) = 34500
    # Saídas pagas em Nov: d2 (9000, paga 08/11) + d4 (4000, paga 18/11) = 13000
    # Anterior (Out): entradas v1 (10000); saídas d1 (6000)
    kpi_caixa = svc_dash.kpis_gerais(db, d_ini, d_fim, prev_ini, prev_fim, "caixa", data_ref=ref)
    assert kpi_caixa["receitas_cent"] == 34500
    assert kpi_caixa["despesas_cent"] == 13000
    assert kpi_caixa["lucro_liquido_cent"] == 21500
    assert kpi_caixa["cmv_cent"] is None
    assert kpi_caixa["lucro_bruto_cent"] is None
    assert kpi_caixa["receitas_var_pct"] == 245.0
    assert kpi_caixa["receitas_cent"] != kpi_comp["receitas_cent"]
    assert kpi_caixa["despesas_cent"] != kpi_comp["despesas_cent"]

    # Divisão por zero quando período anterior = 0 (ex.: Outubro comparado a Setembro vazio)
    kpi_out = svc_dash.kpis_gerais(
        db, date(2026, 10, 1), date(2026, 10, 31), date(2026, 9, 1), date(2026, 9, 30), "competencia", data_ref=ref
    )
    assert kpi_out["receitas_anterior_cent"] == 0
    assert kpi_out["receitas_var_pct"] is None
    assert kpi_out["despesas_var_pct"] is None
    assert kpi_out["lucro_var_pct"] is None


def test_abas_vendas_despesas_resultado_recompra_breakeven_e_pareto(db: Session) -> None:
    _popular_cenario_completo(db)
    ref = date(2026, 11, 20)
    d_ini, d_fim = date(2026, 11, 1), date(2026, 11, 30)
    prev_ini, prev_fim = date(2026, 10, 1), date(2026, 10, 31)

    # Aba Vendas
    av = svc_dash.aba_vendas(db, d_ini, d_fim, prev_ini, prev_fim)
    assert av["total_pedidos"] == 2
    assert av["ticket_medio_cent"] == 14000
    # Venda cancelada (Carlos Cancelado, 5x Perfume Noir) NÃO entra em rankings nem recompra!
    nomes_prods = [p["nome"] for p in av["top_produtos_qtd"]]
    assert "Perfume Noir 100ml" not in nomes_prods
    assert nomes_prods == ["Perfume Rose 50ml", "Perfume Citrus 50ml"]
    nomes_clientes = [c["nome"] for c in av["top_clientes"]]
    assert "Carlos Cancelado" not in nomes_clientes
    # Recompra: Maria (3 compras ativas no histórico = recorrente) vs João (1 compra = primeira)
    assert av["recompra"]["clientes_unicos"] == 2
    assert av["recompra"]["clientes_recorrentes"] == 1
    assert av["recompra"]["clientes_primeira_compra"] == 1
    assert av["recompra"]["taxa_recompra_pct"] == 50.0

    # Aba Despesas
    ad = svc_dash.aba_despesas(db, d_ini, d_fim, prev_ini, prev_fim, data_ref=ref)
    assert ad["total_cent"] == 14000
    assert ad["pagas_cent"] == 4000
    assert ad["pendentes_cent"] == 10000
    assert ad["top_fornecedores"][0]["nome"] == "Fornecedor Essências"
    assert ad["top_comissoes"][0]["nome"] == "Ana Vendedora"
    assert len(ad["ultimas_despesas"]) == 4
    assert len(ad["proximos_vencimentos"]) == 1
    assert ad["proximos_vencimentos"][0]["atrasada"] is True

    # Aba Resultado (Novembro: faturamento 28000 >= despesas 14000 -> ponto de equilíbrio = 0)
    ar = svc_dash.aba_resultado(db, d_ini, d_fim, "competencia")
    assert ar["ponto_equilibrio_cent"] == 0
    assert ar["dre"]["receita_liquida_cent"] == 28000
    assert ar["dre"]["cmv_cent"] == 11000
    assert ar["dre"]["lucro_bruto_cent"] == 17000
    assert ar["dre"]["despesas_operacionais_cent"] == 14000
    assert ar["dre"]["resultado_cent"] == 14000
    assert len(ar["pareto"]) == 2
    assert ar["pareto"][-1]["pct_acumulado"] == 100.0
    assert sum(p["receita_cent"] for p in ar["pareto"]) == 28000
    assert ar["lucratividade"]["antes_2025"] is False
    assert sum(p["lucro_cent"] for p in ar["lucratividade"]["periodo"]) == 17000
    assert len(ar["lucratividade"]["unitaria"]) >= 2
    ar_2024 = svc_dash.aba_resultado(db, date(2024, 1, 1), date(2024, 12, 31), "competencia")
    assert ar_2024["lucratividade"]["antes_2025"] is True and ar_2024["lucratividade"]["periodo"] == []

    # Cenário onde despesas > faturamento -> ponto de equilíbrio > 0
    ar_caixa_deficit = svc_dash.aba_resultado(db, date(2026, 11, 8), date(2026, 11, 18), "caixa")
    assert ar_caixa_deficit["dre"]["receita_liquida_cent"] == 0
    assert ar_caixa_deficit["dre"]["despesas_operacionais_cent"] == 13000
    assert ar_caixa_deficit["ponto_equilibrio_cent"] == 13000


def test_numeros_batem_com_pedidos_despesas_e_financeiro(db: Session) -> None:
    _popular_cenario_completo(db)
    ref = date(2026, 11, 20)
    d_ini, d_fim = date(2026, 11, 1), date(2026, 11, 30)
    prev_ini, prev_fim = date(2026, 10, 1), date(2026, 10, 31)

    kpi_comp = svc_dash.kpis_gerais(db, d_ini, d_fim, prev_ini, prev_fim, "competencia", data_ref=ref)
    kpi_caixa = svc_dash.kpis_gerais(db, d_ini, d_fim, prev_ini, prev_fim, "caixa", data_ref=ref)

    _, res_vendas = svc_vendas.listar_vendas(db, {"inicio": "2026-11-01", "fim": "2026-11-30"}, data_ref=ref)
    _, res_desp = svc_desp.listar_despesas(db, {"inicio": "2026-11-01", "fim": "2026-11-30"}, data_ref=ref)
    fluxo = svc_fin.fluxo_de_caixa(db, "2026-11-01", "2026-11-30", data_ref=ref)
    _, _, res_rec = svc_fin.contas_a_receber(db, {"status": "ABERTAS"}, data_ref=ref)
    _, _, res_pag = svc_fin.contas_a_pagar(db, {"status": "ABERTAS"}, data_ref=ref)
    est = svc_est.resumo_estoque(db)

    assert kpi_comp["receitas_cent"] == res_vendas.soma_valor_cent
    assert kpi_comp["qtd_pedidos"] == res_vendas.total_ativos
    assert kpi_comp["despesas_cent"] == res_desp.soma_valor_cent
    assert kpi_caixa["receitas_cent"] == fluxo["realizado"]["entradas_cent"]
    assert kpi_caixa["despesas_cent"] == fluxo["realizado"]["saidas_cent"]
    assert kpi_comp["a_receber"]["total_cent"] == res_rec.total_aberto_cent
    assert kpi_comp["a_receber"]["vencido_cent"] == res_rec.total_vencido_cent
    assert kpi_comp["a_pagar"]["total_cent"] == res_pag.total_aberto_cent
    assert kpi_comp["a_pagar"]["vencido_cent"] == res_pag.total_vencido_cent
    assert kpi_comp["estoque"]["total_itens"] == est["total_itens"]
    assert kpi_comp["estoque"]["alertas"] == est["produtos_estoque_baixo"]


def test_serie_temporal_granularidades_e_regimes(db: Session) -> None:
    _popular_cenario_completo(db)

    # Diário (30 dias em Novembro)
    s_comp = svc_dash.serie_temporal(db, date(2026, 11, 1), date(2026, 11, 30), "competencia")
    assert s_comp["granularidade"] == "diario"
    assert len(s_comp["rotulos"]) == 30
    assert s_comp["rotulos"][0] == "01/11"
    assert sum(s_comp["vendas_cent"]) == 28000
    assert sum(s_comp["despesas_cent"]) == 14000
    assert sum(s_comp["lucro_cent"]) == 14000

    s_caixa = svc_dash.serie_temporal(db, date(2026, 11, 1), date(2026, 11, 30), "caixa")
    assert sum(s_caixa["vendas_cent"]) == 34500
    assert sum(s_caixa["despesas_cent"]) == 13000
    assert sum(s_caixa["lucro_cent"]) == 21500

    # Semanal (trimestre: 92 dias)
    s_sem = svc_dash.serie_temporal(db, date(2026, 10, 1), date(2026, 12, 31), "competencia")
    assert s_sem["granularidade"] == "semanal"
    assert all(r.startswith("Sem ") for r in s_sem["rotulos"])
    assert sum(s_sem["vendas_cent"]) == 52500

    # Mensal (ano inteiro)
    s_mes = svc_dash.serie_temporal(db, date(2026, 1, 1), date(2026, 12, 31), "competencia")
    assert s_mes["granularidade"] == "mensal"
    assert len(s_mes["rotulos"]) == 12
    assert s_mes["rotulos"][9] == "10/2026"
    assert s_mes["vendas_cent"][9] == 24500
    assert s_mes["vendas_cent"][10] == 28000


def test_rotas_dashboard_todos_presets_regimes_e_abas(client_autenticado: TestClient) -> None:
    presets = ("mes_atual", "mes_anterior", "ultimos_30d", "trimestre", "ano_atual", "tudo", "personalizado")
    regimes = ("competencia", "caixa")
    abas = ("vendas", "despesas", "resultado")

    r_home = client_autenticado.get("/")
    assert r_home.status_code == 200
    assert "<!DOCTYPE html>" in r_home.text
    assert "/static/vendor/chartjs/chart.umd.min.js" in r_home.text
    assert "/static/js/componentes/graficos.js" in r_home.text

    for preset in presets:
        extra = "&inicio=2026-10-01&fim=2026-11-30" if preset == "personalizado" else ""
        for regime in regimes:
            r_pag = client_autenticado.get(f"/?preset={preset}&regime={regime}{extra}")
            assert r_pag.status_code == 200
            r_par = client_autenticado.get(
                f"/dashboard/conteudo?preset={preset}&regime={regime}{extra}",
                headers={"HX-Request": "true"},
            )
            assert r_par.status_code == 200
            assert "<!DOCTYPE html>" not in r_par.text
            assert "HX-Push-Url" in r_par.headers
            m_json = _RE_JSON_GRAFICOS.search(r_par.text)
            assert m_json is not None
            payload = json.loads(m_json.group(1))
            assert payload["regime"] == regime

    for aba in abas:
        r_aba = client_autenticado.get(f"/dashboard/conteudo?aba={aba}")
        assert r_aba.status_code == 200
        payload = json.loads(_RE_JSON_GRAFICOS.search(r_aba.text).group(1))
        assert payload["aba"] == aba
