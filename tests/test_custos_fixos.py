"""Testes de Custos Fixos: CRUD, geração idempotente, projeção, lifespan e rotas."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import criar_engine, get_db
from app.main import app
from app.models import Despesa, Fornecedor, Parcela
from app.services import custos_fixos as svc
from app.services.fornecedores import FornecedorEntrada, criar as criar_fornecedor


def _forn(db: Session, nome: str = "Fornecedor Fixo") -> Fornecedor:
    return criar_fornecedor(db, FornecedorEntrada(nome=nome))


def test_crud_custos_fixos_e_resumo(db: Session) -> None:
    c1 = svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_nome="NuvemShop",
            descricao="Plano loja",
            valor_cent=7000,
            dia_vencimento=5,
            inicio="2026-01",
        ),
    )
    c2 = svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_nome="MEI",
            descricao="DAS mensal",
            valor_cent=9000,
            dia_vencimento=20,
            inicio="2026-01",
            ativo=False,
        ),
    )

    itens_ativos, resumo = svc.listar(db, svc.CustosFixosFiltro(ativo="ativos"))
    assert len(itens_ativos) == 1
    assert itens_ativos[0]["custo_fixo"].id == c1.id
    assert resumo.total_ativos == 1
    assert resumo.total_inativos == 1
    assert resumo.total_mensal_ativo_cent == 7000

    svc.alternar_ativo(db, c2.id)
    _, resumo2 = svc.listar(db, svc.CustosFixosFiltro(ativo="todos"))
    assert resumo2.total_ativos == 2
    assert resumo2.total_mensal_ativo_cent == 16000

    svc.excluir(db, c2.id)
    _, resumo3 = svc.listar(db, svc.CustosFixosFiltro(ativo="todos"))
    assert resumo3.total_ativos == 1


def test_gerar_custos_fixos_idempotente_vigencia_inativo_e_fevereiro(db: Session) -> None:
    forn = _forn(db, "Vivo Telecom")
    cf_ativo = svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="Internet",
            valor_cent=10000,
            dia_vencimento=31,
            inicio="2024-01",
            fim="2024-03",
        ),
    )
    cf_comum = svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="Plano 2025",
            valor_cent=5000,
            dia_vencimento=31,
            inicio="2025-02",
            fim="2025-02",
        ),
    )
    svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="Inativo",
            valor_cent=3000,
            dia_vencimento=10,
            inicio="2024-01",
            ativo=False,
        ),
    )

    # 1ª geração até 2025-04: 3 meses de cf_ativo (jan/fev/mar 2024) + 1 mês de cf_comum (fev 2025)
    geradas = svc.gerar_custos_fixos(db, ate_competencia="2025-04")
    assert geradas == 4

    # Rodar de novo nunca duplica
    assert svc.gerar_custos_fixos(db, ate_competencia="2025-04") == 0

    desps_2024 = list(
        db.execute(
            select(Despesa)
            .where(Despesa.custo_fixo_id == cf_ativo.id)
            .order_by(Despesa.competencia)
        ).scalars()
    )
    assert [d.competencia for d in desps_2024] == ["2024-01", "2024-02", "2024-03"]

    # Dia 31 em fev/2024 (bissexto) -> 2024-02-29
    fev_2024 = desps_2024[1]
    parc_2024 = db.execute(select(Parcela).where(Parcela.despesa_id == fev_2024.id)).scalar_one()
    assert parc_2024.vencimento == "2024-02-29"
    assert parc_2024.status == "PENDENTE"

    # Dia 31 em fev/2025 (ano comum) -> 2025-02-28
    desp_2025 = db.execute(select(Despesa).where(Despesa.custo_fixo_id == cf_comum.id)).scalar_one()
    parc_2025 = db.execute(select(Parcela).where(Parcela.despesa_id == desp_2025.id)).scalar_one()
    assert parc_2025.vencimento == "2025-02-28"


def test_alterar_valor_nao_altera_despesas_ja_geradas(db: Session) -> None:
    forn = _forn(db, "Aluguel Sala")
    cf = svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="Aluguel",
            valor_cent=120000,
            dia_vencimento=5,
            inicio="2026-01",
        ),
    )
    assert svc.gerar_custos_fixos(db, ate_competencia="2026-02") == 2

    svc.atualizar(
        db,
        cf.id,
        svc.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="Aluguel reajustado",
            valor_cent=150000,
            dia_vencimento=5,
            inicio="2026-01",
        ),
    )
    assert svc.gerar_custos_fixos(db, ate_competencia="2026-03") == 1

    desps = list(
        db.execute(
            select(Despesa).where(Despesa.custo_fixo_id == cf.id).order_by(Despesa.competencia)
        ).scalars()
    )
    assert [(d.competencia, d.valor_cent) for d in desps] == [
        ("2026-01", 120000),
        ("2026-02", 120000),
        ("2026-03", 150000),
    ]


def test_projetar_custos_fixos_futuros(db: Session) -> None:
    forn = _forn(db, "Adobe")
    cf = svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_id=forn.id,
            descricao="Creative Cloud",
            valor_cent=8500,
            dia_vencimento=30,
            inicio="2026-01",
            fim="2026-05",
        ),
    )
    svc.gerar_custos_fixos(db, ate_competencia="2026-01")

    # Competência já materializada não aparece como virtual
    assert svc.projetar_custos_fixos(db, "2026-01") == []

    # Competência futura gera projeção virtual sem gravar nada no banco
    proj_fev = svc.projetar_custos_fixos(db, "2026-02")
    assert len(proj_fev) == 1
    assert proj_fev[0]["custo_fixo_id"] == cf.id
    assert proj_fev[0]["vencimento"] == "2026-02-28"
    assert proj_fev[0]["valor_cent"] == 8500
    assert proj_fev[0]["virtual"] is True

    # Fora do fim não projeta
    assert svc.projetar_custos_fixos(db, "2026-06") == []

    # Confirma que projeção não gravou nenhuma nova despesa
    qtd_banco = len(list(db.execute(select(Despesa).where(Despesa.custo_fixo_id == cf.id)).scalars()))
    assert qtd_banco == 1


def test_lifespan_gera_custos_fixos_quando_habilitado(db_path: Path, db: Session) -> None:
    svc.criar(
        db,
        svc.CustoFixoEntrada(
            fornecedor_nome="Startup Fixo",
            descricao="Teste lifespan",
            valor_cent=4990,
            dia_vencimento=10,
            inicio="2026-11",
        ),
    )
    engine = criar_engine(db_path)
    Sessao = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def _override():
        s = Sessao()
        try:
            yield s
        finally:
            s.close()

    app.state.db_path = db_path
    app.state.gerar_custos_fixos_no_startup = True
    app.dependency_overrides[get_db] = _override
    try:
        with TestClient(app):
            assert app.state.custos_fixos_gerados_startup >= 1
        # Segunda subida idempotente
        with TestClient(app):
            assert app.state.custos_fixos_gerados_startup == 0
    finally:
        app.dependency_overrides.clear()
        for attr in ("db_path", "secret_key", "gerar_custos_fixos_no_startup", "custos_fixos_gerados_startup"):
            if hasattr(app.state, attr):
                delattr(app.state, attr)
        engine.dispose()


def test_rotas_custos_fixos(client_autenticado: TestClient) -> None:
    r = client_autenticado.get("/custos-fixos")
    assert r.status_code == 200
    assert "Custos Fixos Mensais" in r.text

    r_novo = client_autenticado.get("/custos-fixos/novo")
    assert r_novo.status_code == 200

    r_criar = client_autenticado.post(
        "/custos-fixos",
        data={
            "fornecedor_id": "",
            "fornecedor_id_texto": "Hospedagem Web",
            "descricao": "Servidor",
            "valor": "120,00",
            "dia_vencimento": "15",
            "forma_pagamento": "PIX",
            "inicio": "2026-11",
            "ativo": "1",
        },
        headers={"HX-Request": "true"},
    )
    assert r_criar.status_code == 200
    assert "fecharModal" in r_criar.headers.get("HX-Trigger", "")

    r_gerar = client_autenticado.post("/custos-fixos/gerar", headers={"HX-Request": "true"})
    assert r_gerar.status_code == 200
    assert "gerada" in r_gerar.headers.get("HX-Trigger", "")

    r_gerar2 = client_autenticado.post("/custos-fixos/gerar", headers={"HX-Request": "true"})
    assert r_gerar2.status_code == 200
    assert "Nenhuma" in r_gerar2.headers.get("HX-Trigger", "")
