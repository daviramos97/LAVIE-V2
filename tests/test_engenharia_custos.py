"""Testes da Engenharia de Custos (Matriz BOM, Histórico de Preços, Snapshots e Exclusão)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.erros import RegraNegocioError
from app.models import Produto
from app.services._custos_helpers import (
    atualizar_custo_flat_insumo,
    criar_insumo_flat,
    excluir_insumo_flat,
    obter_insumo_por_codigo,
)
from app.services.custos_config import (
    CanalEntrada,
    FormatoEntrada,
    obter_custo_essencia_por_mil,
    salvar_canal,
    salvar_custo_essencia_fragrancia,
    salvar_formato,
)
from app.services.custos_matriz import (
    aplicar_item_todos_formatos,
    atualizar_celula_matriz,
    comparar_snapshots,
    criar_snapshot_custo,
    listar_historico_precos,
    montar_matriz_bom,
)
from app.services.custos_producao import (
    calcular_painel_formatos,
    calcular_rentabilidade_fragrancias,
    sincronizar_custos_produtos,
)


def test_engenharia_custos_matriz_historico_e_snapshots(db: Session, client_autenticado: TestClient) -> None:
    fosq = obter_insumo_por_codigo(db, "FOSQ")
    assert fosq is not None and fosq.unidade_estoque == "G"
    for antigo in ("FOSQ15", "FOSQ25", "FOSQ50"):
        assert obter_insumo_por_codigo(db, antigo) is None

    # Escopo de gênero inicial
    tamp_pr = obter_insumo_por_codigo(db, "TAMP_PR")
    tamp_do = obter_insumo_por_codigo(db, "TAMP_DO")
    caixa = obter_insumo_por_codigo(db, "CAIXA")
    assert tamp_pr and tamp_pr.escopo_genero == "MASCULINO"
    assert tamp_do and tamp_do.escopo_genero == "FEMININO"
    assert caixa and caixa.escopo_genero == "TODOS"

    # Salva foto inicial antes de reajustar preços
    snap1 = criar_snapshot_custo(db, titulo="Antes do reajuste")

    # Reajusta Caixa de R$ 1,50 -> R$ 2,00 (+33.3%) -> deve gravar histórico e atualizar todos os tamanhos
    atualizar_custo_flat_insumo(db, caixa.id, 200, por_quantidade=1.0, motivo="Novo fornecedor")
    hist = listar_historico_precos(db, insumo_id=caixa.id)
    assert len(hist) == 1
    assert hist[0].custo_anterior_mil_cent == 150000
    assert hist[0].custo_novo_mil_cent == 200000
    assert hist[0].variacao_pct == 33.3

    # Compara foto inicial com atual
    comp = comparar_snapshots(db, snap1.id)
    assert any(it["nome"] == "Caixa para perfume" and it["delta_cent"] == 50 for it in comp["dif_itens"])
    assert all(f["delta_cent"] == 50 for f in comp["dif_formatos"])

    # Novo item + aplicar em todos os tamanhos + alterar célula + excluir (preserva histórico)
    veludo = criar_insumo_flat(db, nome="Saco Veludo", valor_cent=180, por_quantidade=1.0)
    assert aplicar_item_todos_formatos(db, veludo.id, 1.0) == 3
    m_m = montar_matriz_bom(db, genero="MASCULINO")
    m_f = montar_matriz_bom(db, genero="FEMININO")
    f50 = next(f for f in m_m["formatos"] if abs(f.volume_ml - 50.0) < 0.1)
    atualizar_celula_matriz(db, veludo.id, f50.id, 2.0)
    m_f2 = montar_matriz_bom(db, genero="FEMININO")
    ln_v_f = next(x for x in m_f2["linhas_emb"] if x["ins"].id == veludo.id)
    assert ln_v_f["celulas"][f50.id]["qtd"] == 2.0  # atualizou Masc e Fem juntos!

    excluir_insumo_flat(db, veludo.id)
    assert obter_insumo_por_codigo(db, veludo.codigo) is None
    assert any(h.referencia_nome == "Saco Veludo" for h in listar_historico_precos(db))

    # Não permite excluir base estrutural
    alc = obter_insumo_por_codigo(db, "ALC96")
    assert alc is not None
    with pytest.raises(RegraNegocioError):
        excluir_insumo_flat(db, alc.id)

    # Custo variável de essência grava histórico e sincroniza
    p_a = Produto(codigo="BRA50", nome="BRAVE 50ML", genero="MASCULINO", colecao="SIGNATURE", custo_cent=4000, preco_cent=9990)
    p_b = Produto(codigo="SWE50", nome="SWEET 50ML", genero="FEMININO", colecao="CRUSH", custo_cent=4000, preco_cent=9990)
    db.add_all([p_a, p_b])
    db.commit()
    salvar_custo_essencia_fragrancia(db, "BRAVE", 1400, modo_entrada="10ML")
    salvar_custo_essencia_fragrancia(db, "SWEET", 26000, modo_entrada="100ML")
    pm_b, cb = obter_custo_essencia_por_mil(db, "BRAVE")
    assert cb and pm_b == 140000
    assert len(listar_historico_precos(db, entidade_tipo="ESSENCIA")) == 2

    rent = calcular_rentabilidade_fragrancias(db, formato_id=f50.id, ordenar="margem_asc")
    assert rent["linhas"][0]["fragrancia"] == "SWEET"
    assert sincronizar_custos_produtos(db, formato_id=f50.id) == 2

    # Novo tamanho e canal
    salvar_formato(db, FormatoEntrada(nome="100 ml", volume_ml=100.0, preco_venda_cent=15990, criar_kits_automaticos=True))
    salvar_canal(db, CanalEntrada(nome="Shopee", taxa_pct=20.0, taxa_fixa_cent=300))
    painel = calcular_painel_formatos(db)
    assert len(painel["cards"]) == 4 and len(painel["canais"]) == 4

    # Todas as 5 abas + modal de histórico + drawer de composição abrem HTTP 200
    for url in (
        "/producao/custos?aba=formatos",
        "/producao/custos?aba=matriz",
        "/producao/custos?aba=fragrancias",
        "/producao/custos?aba=historico",
        "/producao/custos?aba=canais",
        f"/producao/custos/historico/item/{caixa.id}",
        f"/producao/custos/formato/{f50.id}/composicao",
    ):
        assert client_autenticado.get(url).status_code == 200, f"Falha em {url}"

    # Excluir foto em visualização não quebra por snap_a/snap_b inexistente
    r_del = client_autenticado.post(f"/producao/custos/snapshots/{snap1.id}/excluir")
    assert r_del.status_code == 200
    assert r_del.headers.get("HX-Redirect") == "/producao/custos?aba=historico"
    assert client_autenticado.get(f"/producao/custos?aba=historico&snap_a={snap1.id}&snap_b={snap1.id}").status_code == 200
