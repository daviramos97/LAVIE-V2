"""Testes da Engenharia de Custos (formatos dinâmicos, canais, essência variável e itens flat)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Produto
from app.services.custos_config import (
    CanalEntrada,
    FormatoEntrada,
    criar_insumo_flat,
    obter_custo_essencia_por_mil,
    obter_insumo_por_codigo,
    salvar_canal,
    salvar_custo_essencia_fragrancia,
    salvar_formato,
)
from app.services.custos_producao import (
    calcular_painel_formatos,
    calcular_rentabilidade_fragrancias,
    sincronizar_custos_produtos,
)


def test_engenharia_custos_completa(db: Session, client_autenticado: TestClient) -> None:
    fosq = obter_insumo_por_codigo(db, "FOSQ")
    assert fosq is not None and fosq.unidade_estoque == "G"
    for antigo in ("FOSQ15", "FOSQ25", "FOSQ50"):
        assert obter_insumo_por_codigo(db, antigo) is None

    painel = calcular_painel_formatos(db, genero="MASCULINO")
    assert len(painel["cards"]) == 3
    assert len(painel["canais"]) == 3

    fmt100 = salvar_formato(
        db, FormatoEntrada(nome="100 ml", volume_ml=100.0, preco_venda_cent=15990, criar_kits_automaticos=True)
    )
    assert fmt100.kit_masculino_id is not None
    salvar_canal(db, CanalEntrada(nome="Shopee", taxa_pct=20.0, comissao_pct=0.0, taxa_fixa_cent=300))
    novo = criar_insumo_flat(db, nome="Saco Veludo", tipo="EMBALAGEM", subgrupo="EMBALAGEM", unidade="UN", valor_cent=180)
    assert novo.custo_por_mil_cent == 180000

    p_a = Produto(codigo="BRA50", nome="BRAVE 50ML", genero="MASCULINO", colecao="SIGNATURE", custo_cent=4000, preco_cent=9990)
    p_b = Produto(codigo="SWE50", nome="SWEET 50ML", genero="FEMININO", colecao="CRUSH", custo_cent=4000, preco_cent=9990)
    db.add_all([p_a, p_b])
    db.commit()

    salvar_custo_essencia_fragrancia(db, "BRAVE", 1400, modo_entrada="10ML")
    salvar_custo_essencia_fragrancia(db, "SWEET", 26000, modo_entrada="100ML")
    pm_b, cb = obter_custo_essencia_por_mil(db, "BRAVE")
    pm_s, cs = obter_custo_essencia_por_mil(db, "SWEET")
    assert cb and cs and pm_b == 140000 and pm_s == 260000

    c50 = next(c for c in painel["cards"] if abs(c["formato"].volume_ml - 50.0) < 0.1)
    rent = calcular_rentabilidade_fragrancias(db, formato_id=c50["formato"].id, ordenar="margem_asc")
    assert rent["linhas"][0]["fragrancia"] == "SWEET"
    assert rent["linhas"][0]["custo_total_cent"] - rent["linhas"][1]["custo_total_cent"] == 1200

    assert sincronizar_custos_produtos(db, formato_id=c50["formato"].id) == 2
    db.refresh(p_a)
    db.refresh(p_b)
    assert p_b.custo_cent - p_a.custo_cent == 1200

    for url in (
        "/producao/custos?aba=formatos",
        "/producao/custos?aba=fragrancias",
        "/producao/custos?aba=config",
        "/producao/custos/formato/form",
        f"/producao/custos/formato/{c50['formato'].id}/composicao",
        "/producao/custos/essencia/form?fragrancia=BRAVE",
    ):
        assert client_autenticado.get(url).status_code == 200
