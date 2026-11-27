"""Regras de negócio de Custos Fixos e geração idempotente mensal (PROJETO §8.6)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import StatusParcela, TipoDespesa
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import (
    CartaoCredito,
    CategoriaDespesa,
    ContaBancaria,
    CustoFixo,
    Despesa,
    Fornecedor,
    Parcela,
)
from app.services._custos_fixos_modelos import (
    CustoFixoEntrada,
    CustosFixosFiltro,
    ResumoCustosFixos,
    data_vencimento_competencia,
    iterar_competencias,
    montar_descricao_fixa,
    validar_competencia,
)
from app.services.fornecedores import resolver_fornecedor
from app.util.datas import competencia as extrair_competencia, hoje

__all__ = [
    "CustoFixoEntrada",
    "CustosFixosFiltro",
    "ResumoCustosFixos",
    "alternar_ativo",
    "atualizar",
    "criar",
    "excluir",
    "gerar_custos_fixos",
    "gerar_para_custo_na_transacao",
    "listar",
    "obter",
    "projetar_custos_fixos",
    "validar_competencia",
]


def _validar_referencias_opcionais(
    db: Session,
    *,
    categoria_id: int | None,
    conta_id: int | None,
    cartao_id: int | None,
) -> None:
    if categoria_id is not None and db.get(CategoriaDespesa, categoria_id) is None:
        raise RegraNegocioError("Categoria selecionada não existe.", campo="categoria_id")
    if conta_id is not None and db.get(ContaBancaria, conta_id) is None:
        raise RegraNegocioError("Conta bancária selecionada não existe.", campo="conta_id")
    if cartao_id is not None and db.get(CartaoCredito, cartao_id) is None:
        raise RegraNegocioError("Cartão de crédito selecionado não existe.", campo="cartao_id")


def listar(
    db: Session,
    filtros: CustosFixosFiltro | None = None,
) -> tuple[list[dict[str, Any]], ResumoCustosFixos]:
    """Lista custos fixos com total mensal ativo e metadados da última geração."""
    f = filtros or CustosFixosFiltro()

    totais_globais = db.execute(
        select(
            func.coalesce(func.sum(CustoFixo.ativo), 0),
            func.count(CustoFixo.id),
            func.coalesce(func.sum(CustoFixo.valor_cent * CustoFixo.ativo), 0),
        )
    ).one()
    total_ativos = int(totais_globais[0] or 0)
    total_geral = int(totais_globais[1] or 0)
    total_mensal_ativo = int(totais_globais[2] or 0)

    sub_geradas = (
        select(
            Despesa.custo_fixo_id.label("cf_id"),
            func.count(Despesa.id).label("qtd_geradas"),
            func.max(Despesa.competencia).label("ultima_competencia"),
        )
        .where(Despesa.custo_fixo_id.is_not(None))
        .group_by(Despesa.custo_fixo_id)
        .subquery()
    )

    stmt = (
        select(
            CustoFixo,
            Fornecedor.nome.label("fornecedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
            ContaBancaria.nome.label("conta_nome"),
            CartaoCredito.nome.label("cartao_nome"),
            func.coalesce(sub_geradas.c.qtd_geradas, 0).label("qtd_geradas"),
            sub_geradas.c.ultima_competencia.label("ultima_competencia"),
        )
        .join(Fornecedor, Fornecedor.id == CustoFixo.fornecedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == CustoFixo.categoria_id)
        .outerjoin(ContaBancaria, ContaBancaria.id == CustoFixo.conta_id)
        .outerjoin(CartaoCredito, CartaoCredito.id == CustoFixo.cartao_id)
        .outerjoin(sub_geradas, sub_geradas.c.cf_id == CustoFixo.id)
    )

    termo = (f.q or "").strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(Fornecedor.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(CustoFixo.descricao, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(CategoriaDespesa.nome, "")).like("%" + termo_like + "%"),
            )
        )
    if f.ativo == "ativos":
        stmt = stmt.where(CustoFixo.ativo == 1)
    elif f.ativo == "inativos":
        stmt = stmt.where(CustoFixo.ativo == 0)

    rows = db.execute(
        stmt.order_by(CustoFixo.ativo.desc(), CustoFixo.dia_vencimento, func.norm(Fornecedor.nome))
    ).all()

    itens = [
        {
            "custo_fixo": r[0],
            "fornecedor_nome": r[1],
            "categoria_nome": r[2],
            "conta_nome": r[3],
            "cartao_nome": r[4],
            "qtd_geradas": int(r[5] or 0),
            "ultima_competencia": r[6],
        }
        for r in rows
    ]
    resumo = ResumoCustosFixos(
        total_filtrado=len(itens),
        total_ativos=total_ativos,
        total_inativos=total_geral - total_ativos,
        total_mensal_ativo_cent=total_mensal_ativo,
    )
    return itens, resumo


def obter(db: Session, custo_fixo_id: int) -> CustoFixo:
    custo = db.get(CustoFixo, custo_fixo_id)
    if custo is None:
        raise NaoEncontradoError("Custo fixo não encontrado.")
    return custo


def criar(db: Session, dados: CustoFixoEntrada) -> CustoFixo:
    _validar_referencias_opcionais(
        db, categoria_id=dados.categoria_id, conta_id=dados.conta_id, cartao_id=dados.cartao_id
    )
    with transacao(db):
        fornecedor = resolver_fornecedor(db, dados.fornecedor_id, dados.fornecedor_nome)
        custo = CustoFixo(
            fornecedor_id=fornecedor.id,
            categoria_id=dados.categoria_id,
            descricao=dados.descricao,
            valor_cent=dados.valor_cent,
            dia_vencimento=dados.dia_vencimento,
            forma_pagamento=dados.forma_pagamento,
            conta_id=dados.conta_id,
            cartao_id=dados.cartao_id,
            inicio=dados.inicio,
            fim=dados.fim,
            ativo=1 if dados.ativo else 0,
        )
        db.add(custo)
        db.flush()
    db.refresh(custo)
    return custo


def atualizar(db: Session, custo_fixo_id: int, dados: CustoFixoEntrada) -> CustoFixo:
    """Atualiza o modelo de custo fixo sem alterar despesas já geradas (PROJETO §8.6)."""
    custo = obter(db, custo_fixo_id)
    _validar_referencias_opcionais(
        db, categoria_id=dados.categoria_id, conta_id=dados.conta_id, cartao_id=dados.cartao_id
    )
    with transacao(db):
        fornecedor = resolver_fornecedor(db, dados.fornecedor_id, dados.fornecedor_nome)
        custo.fornecedor_id = fornecedor.id
        custo.categoria_id = dados.categoria_id
        custo.descricao = dados.descricao
        custo.valor_cent = dados.valor_cent
        custo.dia_vencimento = dados.dia_vencimento
        custo.forma_pagamento = dados.forma_pagamento
        custo.conta_id = dados.conta_id
        custo.cartao_id = dados.cartao_id
        custo.inicio = dados.inicio
        custo.fim = dados.fim
        custo.ativo = 1 if dados.ativo else 0
        db.flush()
    db.refresh(custo)
    return custo


def alternar_ativo(db: Session, custo_fixo_id: int) -> CustoFixo:
    custo = obter(db, custo_fixo_id)
    with transacao(db):
        custo.ativo = 0 if custo.ativo else 1
        db.flush()
    db.refresh(custo)
    return custo


def excluir(db: Session, custo_fixo_id: int) -> None:
    """Exclui o modelo de custo fixo preservando despesas já geradas (ON DELETE SET NULL)."""
    custo = obter(db, custo_fixo_id)
    with transacao(db):
        db.delete(custo)
        db.flush()


def gerar_para_custo_na_transacao(
    db: Session,
    custo: CustoFixo,
    ate_comp: str,
    *,
    marcar_como_paga_ate: str | None = None,
    pago_em: str | None = None,
) -> list[Despesa]:
    """Gera despesas FIXA faltantes para um único CustoFixo dentro de uma transação já aberta."""
    if not custo.ativo:
        return []
    limite_fim = min(ate_comp, custo.fim) if custo.fim else ate_comp
    if custo.inicio > limite_fim:
        return []

    existentes = set(
        db.execute(
            select(Despesa.competencia).where(
                Despesa.custo_fixo_id == custo.id,
                Despesa.competencia.is_not(None),
            )
        ).scalars()
    )
    inicio_busca = max(custo.inicio, max(existentes)) if existentes else custo.inicio
    criadas: list[Despesa] = []

    for comp in iterar_competencias(inicio_busca, limite_fim):
        if comp in existentes:
            continue
        venc = data_vencimento_competencia(comp, custo.dia_vencimento)
        despesa = Despesa(
            tipo=TipoDespesa.FIXA.value,
            data_compra=venc,
            fornecedor_id=custo.fornecedor_id,
            vendedor_id=None,
            categoria_id=custo.categoria_id,
            descricao=montar_descricao_fixa(custo.descricao, comp),
            valor_cent=custo.valor_cent,
            forma_pagamento=custo.forma_pagamento,
            conta_id=custo.conta_id,
            cartao_id=custo.cartao_id,
            custo_fixo_id=custo.id,
            competencia=comp,
        )
        db.add(despesa)
        db.flush()

        paga = bool(marcar_como_paga_ate and venc <= marcar_como_paga_ate)
        db.add(
            Parcela(
                venda_id=None,
                despesa_id=despesa.id,
                numero=1,
                total_parcelas=1,
                valor_cent=custo.valor_cent,
                vencimento=venc,
                forma_pagamento=custo.forma_pagamento,
                status=StatusParcela.PAGO.value if paga else StatusParcela.PENDENTE.value,
                pago_em=(pago_em or venc) if paga else None,
                conta_id=custo.conta_id if paga else None,
            )
        )
        existentes.add(comp)
        criadas.append(despesa)

    return criadas


def gerar_custos_fixos(db: Session, ate_competencia: str | None = None) -> int:
    """Gera de forma idempotente todas as despesas FIXA faltantes até ate_competencia (PROJETO §8.6)."""
    alvo = validar_competencia(ate_competencia) if ate_competencia else extrair_competencia(hoje())
    ativos = list(
        db.execute(select(CustoFixo).where(CustoFixo.ativo == 1).order_by(CustoFixo.id)).scalars()
    )
    if not ativos:
        return 0

    total_geradas = 0
    with transacao(db):
        for custo in ativos:
            total_geradas += len(gerar_para_custo_na_transacao(db, custo, alvo))
        db.flush()
    return total_geradas


def projetar_custos_fixos(db: Session, competencia: str) -> list[dict[str, Any]]:
    """Retorna ocorrências virtuais (não gravadas) de custos fixos ativos para uma competência."""
    comp = validar_competencia(competencia)
    ja_gerados = set(
        db.execute(
            select(Despesa.custo_fixo_id).where(
                Despesa.custo_fixo_id.is_not(None),
                Despesa.competencia == comp,
            )
        ).scalars()
    )

    stmt = (
        select(
            CustoFixo,
            Fornecedor.nome.label("fornecedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
        )
        .join(Fornecedor, Fornecedor.id == CustoFixo.fornecedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == CustoFixo.categoria_id)
        .where(
            CustoFixo.ativo == 1,
            CustoFixo.inicio <= comp,
            or_(CustoFixo.fim.is_(None), CustoFixo.fim >= comp),
        )
        .order_by(CustoFixo.dia_vencimento, func.norm(Fornecedor.nome))
    )

    projecoes: list[dict[str, Any]] = []
    for custo, forn_nome, cat_nome in db.execute(stmt).all():
        if custo.id in ja_gerados:
            continue
        projecoes.append(
            {
                "custo_fixo_id": custo.id,
                "fornecedor_id": custo.fornecedor_id,
                "fornecedor_nome": forn_nome,
                "categoria_id": custo.categoria_id,
                "categoria_nome": cat_nome,
                "descricao": montar_descricao_fixa(custo.descricao, comp),
                "valor_cent": custo.valor_cent,
                "vencimento": data_vencimento_competencia(comp, custo.dia_vencimento),
                "competencia": comp,
                "forma_pagamento": custo.forma_pagamento,
                "conta_id": custo.conta_id,
                "cartao_id": custo.cartao_id,
                "virtual": True,
            }
        )
    return projecoes
