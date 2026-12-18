"""Testes de Insumos, Embalagens e Triggers Imutáveis (sem compra/diluição)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.enums import MotivoMovInsumo
from app.models_producao import Insumo
from app.services.custos_matriz import listar_historico_precos
from app.services.insumos import (
    InsumoEntrada,
    atualizar_insumo,
    criar_insumo,
    listar_kits,
    obter_insumo_por_codigo,
    registrar_movimento_insumo,
)
from app.services.integridade import verificar_integridade


def test_seed_bancada_e_kits_reais(db: Session) -> None:
    ins_map = {i.codigo: i for i in db.execute(select(Insumo)).scalars()}
    for cod in ("ALC96", "PROP", "AGUA", "ESSPAD", "ISOE", "AMBR10", "GALAX50", "HEDIONE", "AII", "CEDROCH", "ALDC18", "VID50", "TAMP_PR", "TAMP_DO", "VALV", "ADES4X6"):
        assert cod in ins_map, f"Insumo {cod} ausente do seed"
    assert ins_map["FOSQ"].unidade_estoque == "G"
    assert ins_map["FOSQ"].ativo == 1

    kits = listar_kits(db)
    assert len(kits) == 6
    kit50 = next(k for k in kits if k["kit"].codigo == "KIT_50_M")
    assert kit50["custo_total_cent"] == 2052


def test_triggers_movimentos_insumos_imutaveis(db: Session, db_path) -> None:
    alc = obter_insumo_por_codigo(db, "ALC96")
    assert alc is not None
    mov = registrar_movimento_insumo(db, alc.id, 1000.0, MotivoMovInsumo.SALDO_INICIAL.value, "Contagem")
    db.refresh(alc)
    assert alc.estoque_atual == pytest.approx(1000.0)
    assert verificar_integridade(db_path).ok is True

    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE movimentos_insumos SET quantidade = 999 WHERE id = :id"), {"id": mov.id})
    db.rollback()

    db.delete(mov)
    db.commit()
    db.refresh(alc)
    assert alc.estoque_atual == pytest.approx(0.0)


def test_cadastro_simplificado_e_rotas_insumos(db: Session, client_autenticado: TestClient) -> None:
    # Código automático quando omitido + registra histórico de preço
    novo = criar_insumo(db, InsumoEntrada(nome="Cashmeran", tipo="QUIMICO_AROMATICO", custo_unitario_reais=0.5))
    assert novo.codigo == "CASHMERAN"
    assert novo.densidade_g_ml == pytest.approx(1.0)
    assert novo.diluicao_pct == pytest.approx(100.0)

    # Editar sem enviar densidade preserva densidade existente (ex.: ALC96 = 0.808) e grava histórico
    alc = obter_insumo_por_codigo(db, "ALC96")
    assert alc is not None
    atualizar_insumo(db, alc.id, InsumoEntrada(nome=alc.nome, tipo=alc.tipo, custo_unitario_reais=0.02))
    alc2 = obter_insumo_por_codigo(db, "ALC96")
    assert alc2 is not None and alc2.densidade_g_ml == pytest.approx(0.808)
    assert any(h.insumo_id == alc.id for h in listar_historico_precos(db))

    for url in ("/producao/insumos", "/producao/insumos?aba=KITS", "/producao/insumos/novo", "/producao/insumos/ajuste", f"/producao/insumos/{alc.id}/editar"):
        assert client_autenticado.get(url).status_code == 200, f"Falha em {url}"

    # Compra e diluição foram removidas
    assert client_autenticado.get("/producao/insumos/compra").status_code in (404, 405, 422)
    assert client_autenticado.get("/producao/insumos/diluicao").status_code in (404, 405, 422)
