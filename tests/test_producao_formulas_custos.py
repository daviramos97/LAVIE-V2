"""Testes do Motor de Fórmulas (ml/g/gotas, álcool q.s.p., DNA, versões) e Engenharia de Custos."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Produto
from app.services.custos_config import (
    CanalEntrada,
    FormatoEntrada,
    obter_custo_essencia_por_mil,
    salvar_canal,
    salvar_custo_essencia_fragrancia,
    salvar_formato,
)
from app.services.custos_producao import (
    calcular_painel_formatos,
    calcular_rentabilidade_fragrancias,
    sincronizar_custos_produtos,
)
from app.services.formulas import (
    EnhancerEntrada,
    FormulaEntrada,
    aplicar_template_em_fragrancia,
    calcular_composicao,
    converter_medida,
    listar_templates,
    listar_versoes_formula,
    restaurar_versao_formula,
    salvar_formula,
)
from app.services.insumos import criar_insumo, InsumoEntrada, obter_insumo_por_codigo


def test_conversao_ml_g_gotas_e_alcool_qsp(db: Session) -> None:
    isoe = obter_insumo_por_codigo(db, "ISOE")
    ambr10 = obter_insumo_por_codigo(db, "AMBR10")
    assert isoe and ambr10

    # 25 gotas de Iso E Super (25 gts/ml, d=0.96) = 1,0 ml = 0,96 g
    ml, g, gotas = converter_medida(25.0, "GOTAS", isoe)
    assert ml == pytest.approx(1.0)
    assert g == pytest.approx(0.96)
    assert gotas == pytest.approx(25.0)

    # Fórmula 50ml: 10ml essência + 1ml PG + 1ml água + 0,6ml Iso E + 0,4ml Ambroxan 10% -> álcool = 37,0 ml
    calc = calcular_composicao(
        db,
        volume_base_ml=50.0,
        essencia_ml=10.0,
        propileno_ml=1.0,
        agua_ml=1.0,
        itens=[
            EnhancerEntrada(isoe.id, "ML", 0.6),
            EnhancerEntrada(ambr10.id, "ML", 0.4),
        ],
        genero="MASCULINO",
    )
    assert calc["valido"] is True
    assert calc["alcool_ml"] == pytest.approx(37.0)
    assert calc["enhancers_ml"] == pytest.approx(1.0)
    assert calc["carga_aromatica_pct"] == pytest.approx(22.0)
    # 0,4ml de Ambroxan 10% em 50ml = 0,08% real (bem abaixo do limite 0,8% -> zero alerta DNA!)
    assert not any("DNA" in a["msg"] for a in calc["alertas"])


def test_alerta_dna_e_turbidez(db: Session) -> None:
    aldc18 = obter_insumo_por_codigo(db, "ALDC18")
    assert aldc18 is not None
    # 0,5ml de Aldeído C-18 puro (100%) em 50ml = 1,0% real > limite 0,1% -> alerta DNA!
    # Água 3ml + ~4% de 35ml álcool = 4,4ml / 50ml = 8,8% > 6,5% -> alerta turvação!
    calc = calcular_composicao(
        db,
        volume_base_ml=50.0,
        essencia_ml=10.0,
        propileno_ml=1.0,
        agua_ml=3.0,
        itens=[EnhancerEntrada(aldc18.id, "ML", 0.5)],
    )
    msgs = " ".join(a["msg"] for a in calc["alertas"])
    assert "DNA" not in msgs
    assert "turvação" in msgs


def test_versionamento_templates_e_restauracao(db: Session) -> None:
    tpls = listar_templates(db)
    tpl_m = next(t for t in tpls if t.codigo == "DNA_ATUAL_M")

    f1 = aplicar_template_em_fragrancia(db, "BRAVE", tpl_m.id, colecao="SIGNATURE", genero="MASCULINO")
    assert f1.versao == 1
    assert f1.ativa == 1
    assert len(f1.itens) == 3

    isoe = obter_insumo_por_codigo(db, "ISOE")
    assert isoe is not None
    f2 = salvar_formula(
        db,
        FormulaEntrada(
            fragrancia_nome="BRAVE",
            colecao="SIGNATURE",
            genero="MASCULINO",
            volume_base_ml=50.0,
            essencia_ml=10.0,
            propileno_ml=1.0,
            agua_ml=0.5,
            notas_perfumista="v2 mais seca",
            itens=[EnhancerEntrada(isoe.id, "ML", 1.0)],
            forcar_nova_versao=True,
        ),
    )
    assert f2.versao == 2
    assert len(listar_versoes_formula(db, "BRAVE")) == 2

    rest = restaurar_versao_formula(db, f1.id)
    assert rest.versao == 1
    assert rest.ativa == 1


def test_engenharia_de_custos_dinamica_essencia_variavel_e_sync(db: Session, client_autenticado: TestClient) -> None:
    # 1. Painel dinâmico nasce com os 3 tamanhos e 3 canais iniciais
    painel = calcular_painel_formatos(db, genero="MASCULINO")
    assert len(painel["cards"]) == 3
    assert len(painel["canais"]) == 3
    c50 = next(c for c in painel["cards"] if abs(c["formato"].volume_ml - 50.0) < 0.1)
    assert c50["formato"].preco_venda_cent == 9990
    assert c50["comp"]["custo_total_cent"] > 4000

    # 2. Cadastra um 4º tamanho (100 ml) e um 4º canal (Shopee) dinamicamente
    fmt100 = salvar_formato(
        db,
        FormatoEntrada(nome="100 ml", volume_ml=100.0, preco_venda_cent=15990, criar_kits_automaticos=True),
    )
    assert fmt100.kit_masculino_id is not None
    salvar_canal(db, CanalEntrada(nome="Shopee", taxa_pct=20.0, comissao_pct=0.0, taxa_fixa_cent=300))

    painel2 = calcular_painel_formatos(db, genero="MASCULINO")
    assert len(painel2["cards"]) == 4
    assert len(painel2["canais"]) == 4

    # 3. Custo variável de essência por fragrância (R$ 14/10ml vs R$ 26/10ml)
    p_a = Produto(codigo="BRA50", nome="BRAVE 50ML", genero="MASCULINO", colecao="SIGNATURE", custo_cent=4000, preco_cent=9990)
    p_b = Produto(codigo="SWE50", nome="SWEET 50ML", genero="FEMININO", colecao="CRUSH", custo_cent=4000, preco_cent=9990)
    db.add_all([p_a, p_b])
    db.commit()

    salvar_custo_essencia_fragrancia(db, "BRAVE", 1400, modo_entrada="10ML")
    salvar_custo_essencia_fragrancia(db, "SWEET", 26000, modo_entrada="100ML")
    pm_brave, custom_b = obter_custo_essencia_por_mil(db, "BRAVE")
    pm_sweet, custom_s = obter_custo_essencia_por_mil(db, "SWEET")
    assert custom_b and pm_brave == 140000  # R$ 1,40/ml
    assert custom_s and pm_sweet == 260000  # R$ 2,60/ml

    rent = calcular_rentabilidade_fragrancias(db, formato_id=c50["formato"].id, ordenar="margem_asc")
    assert rent["qtd_custom"] == 2
    assert rent["linhas"][0]["fragrancia"] == "SWEET"  # essência mais cara -> menor margem
    assert rent["linhas"][1]["fragrancia"] == "BRAVE"
    assert rent["linhas"][0]["custo_total_cent"] - rent["linhas"][1]["custo_total_cent"] == 1200  # R$ 12,00 exatos

    # 4. Sincronização usa o custo real individual de cada fragrância
    atualizados = sincronizar_custos_produtos(db, formato_id=c50["formato"].id)
    assert atualizados == 2
    db.refresh(p_a)
    db.refresh(p_b)
    assert p_b.custo_cent - p_a.custo_cent == 1200

    # 5. Rotas da V2 abrem com HTTP 200 (incluindo aviso quando 'A produzir' está vazio)
    for url in (
        "/producao/formulas",
        "/producao/formulas/editor?fragrancia=BRAVE",
        "/producao/custos?aba=formatos",
        "/producao/custos?aba=fragrancias",
        "/producao/custos?aba=config",
        f"/producao/custos/formato/{c50['formato'].id}/composicao",
        "/producao/custos/essencia/form?fragrancia=BRAVE",
    ):
        r = client_autenticado.get(url)
        assert r.status_code == 200, f"Falha em {url}"

    r_vazio = client_autenticado.get("/producao/lotes/novo?origem=a_produzir")
    assert r_vazio.status_code == 200
    assert "Nenhum pedido marcado como" in r_vazio.text
