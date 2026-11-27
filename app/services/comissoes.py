"""Regras de negócio de Comissões — prévia, fechamento, reabertura e histórico (PROJETO §8.8)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import FormaPagamento, StatusParcela, TipoDespesa
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import (
    CategoriaDespesa,
    Despesa,
    FechamentoComissao,
    Parcela,
    Venda,
    Vendedor,
)
from app.services._comissoes_consulta import (
    consultar_aguardando_mes,
    consultar_elegiveis,
    listar_fechamentos,
    ultimo_dia_competencia_iso,
)
from app.services._custos_fixos_modelos import validar_competencia
from app.services._financeiro_modelos import normalizar_data_obrigatoria, rotulo_competencia
from app.services._validacao import limpar_texto
from app.util.datas import hoje

__all__ = [
    "fechar_comissao",
    "listar_fechamentos",
    "previa_comissao",
    "reabrir_comissao",
    "resumo_vendedores_competencia",
]


def resumo_vendedores_competencia(db: Session, competencia: str) -> dict[str, Any]:
    """Monta resumo de comissões por vendedor (pronta, aguardando e fechada) para a competência."""
    comp = validar_competencia(competencia)
    data_limite = ultimo_dia_competencia_iso(comp)

    elegiveis = consultar_elegiveis(db, data_limite=data_limite)
    aguardando = consultar_aguardando_mes(db, comp=comp)

    fechamentos_rows = db.execute(
        select(
            FechamentoComissao.vendedor_id,
            func.coalesce(func.sum(FechamentoComissao.valor_cent), 0),
            func.count(FechamentoComissao.id),
        )
        .where(FechamentoComissao.competencia == comp)
        .group_by(FechamentoComissao.vendedor_id)
    ).all()
    mapa_fechados = {int(vid): (int(val or 0), int(qtd or 0)) for vid, val, qtd in fechamentos_rows}

    por_vendedor_eleg: dict[int, list[dict[str, Any]]] = {}
    for item in elegiveis:
        por_vendedor_eleg.setdefault(int(item["vendedor_id"]), []).append(item)

    por_vendedor_aguard: dict[int, list[dict[str, Any]]] = {}
    for item in aguardando:
        por_vendedor_aguard.setdefault(int(item["vendedor_id"]), []).append(item)

    ids_com_mov = (
        set(por_vendedor_eleg.keys())
        | set(por_vendedor_aguard.keys())
        | set(mapa_fechados.keys())
    )

    vendedores_db = list(
        db.execute(
            select(Vendedor).order_by(Vendedor.ativo.desc(), func.norm(Vendedor.nome))
        ).scalars()
    )

    linhas: list[dict[str, Any]] = []
    tot_pronta = 0
    tot_aguard = 0
    tot_fechada = 0
    tot_base = 0
    tot_qtd_eleg = 0

    for vend in vendedores_db:
        if not vend.ativo and vend.id not in ids_com_mov:
            continue
        lista_eleg = por_vendedor_eleg.get(vend.id, [])
        lista_aguard = por_vendedor_aguard.get(vend.id, [])
        fechada_cent, qtd_fech = mapa_fechados.get(vend.id, (0, 0))

        base_cent = sum(i["base_cent"] for i in lista_eleg)
        pronta_cent = sum(i["comissao_cent"] for i in lista_eleg)
        aguard_cent = sum(i["comissao_cent"] for i in lista_aguard)

        tot_pronta += pronta_cent
        tot_aguard += aguard_cent
        tot_fechada += fechada_cent
        tot_base += base_cent
        tot_qtd_eleg += len(lista_eleg)

        linhas.append(
            {
                "vendedor": vend,
                "vendedor_id": vend.id,
                "vendedor_nome": vend.nome,
                "percentual_padrao": vend.percentual_comissao,
                "ativo": bool(vend.ativo),
                "qtd_elegiveis": len(lista_eleg),
                "total_base_cent": base_cent,
                "comissao_pronta_cent": pronta_cent,
                "qtd_aguardando": len(lista_aguard),
                "comissao_aguardando_cent": aguard_cent,
                "comissao_fechada_cent": fechada_cent,
                "qtd_fechamentos_mes": qtd_fech,
                "pode_fechar": len(lista_eleg) > 0 and pronta_cent > 0,
            }
        )

    return {
        "competencia": comp,
        "competencia_titulo": rotulo_competencia(comp),
        "data_limite": data_limite,
        "vendedores": linhas,
        "resumo": {
            "total_base_cent": tot_base,
            "total_pronta_cent": tot_pronta,
            "total_aguardando_cent": tot_aguard,
            "total_fechada_cent": tot_fechada,
            "qtd_vendas_elegiveis": tot_qtd_eleg,
        },
    }


def previa_comissao(db: Session, vendedor_id: int, competencia: str) -> dict[str, Any]:
    """Lista vendas elegíveis (pagas até o fim da competência) e bloco informativo de pendentes."""
    vendedor = db.get(Vendedor, vendedor_id)
    if vendedor is None:
        raise NaoEncontradoError("Vendedor não encontrado.")

    comp = validar_competencia(competencia)
    data_limite = ultimo_dia_competencia_iso(comp)

    elegiveis = consultar_elegiveis(db, data_limite=data_limite, vendedor_id=vendedor_id)
    aguardando = consultar_aguardando_mes(db, comp=comp, vendedor_id=vendedor_id)

    fechamentos_mes = list(
        db.execute(
            select(FechamentoComissao)
            .where(
                FechamentoComissao.vendedor_id == vendedor_id,
                FechamentoComissao.competencia == comp,
            )
            .order_by(FechamentoComissao.id.desc())
        ).scalars()
    )

    total_base = sum(i["base_cent"] for i in elegiveis)
    total_comissao = sum(i["comissao_cent"] for i in elegiveis)
    total_aguardando = sum(i["comissao_cent"] for i in aguardando)

    return {
        "vendedor": vendedor,
        "competencia": comp,
        "competencia_titulo": rotulo_competencia(comp),
        "data_limite": data_limite,
        "elegiveis": elegiveis,
        "qtd_elegiveis": len(elegiveis),
        "total_base_cent": total_base,
        "total_comissao_cent": total_comissao,
        "aguardando": aguardando,
        "qtd_aguardando": len(aguardando),
        "total_aguardando_cent": total_aguardando,
        "fechamentos_mes": fechamentos_mes,
        "pode_fechar": len(elegiveis) > 0 and total_comissao > 0,
    }


def _garantir_categoria_comissoes(db: Session) -> CategoriaDespesa:
    cat = db.execute(
        select(CategoriaDespesa).where(
            func.norm(CategoriaDespesa.nome) == func.norm("Comissões")
        )
    ).scalar_one_or_none()
    if cat is not None:
        return cat
    cat = CategoriaDespesa(nome="Comissões", ativo=1)
    db.add(cat)
    db.flush()
    return cat


def fechar_comissao(
    db: Session,
    vendedor_id: int,
    competencia: str,
    vencimento: date | str | None = None,
    observacao: str | None = None,
) -> FechamentoComissao:
    """Fecha comissão das vendas pagas elegíveis em uma única transação (PROJETO §8.8)."""
    vendedor = db.get(Vendedor, vendedor_id)
    if vendedor is None:
        raise NaoEncontradoError("Vendedor não encontrado.")

    comp = validar_competencia(competencia)
    venc_iso = normalizar_data_obrigatoria(vencimento, campo="vencimento", padrao=hoje())
    obs_limpa = limpar_texto(observacao)
    data_limite = ultimo_dia_competencia_iso(comp)

    elegiveis = consultar_elegiveis(db, data_limite=data_limite, vendedor_id=vendedor_id)
    if not elegiveis:
        raise RegraNegocioError(
            f"Não há vendas pagas elegíveis para fechar comissão de {vendedor.nome} em {comp}."
        )

    total_comissao = sum(i["comissao_cent"] for i in elegiveis)
    if total_comissao <= 0:
        raise RegraNegocioError(
            "O total de comissão calculado é R$ 0,00. Não é possível gerar fechamento zerado."
        )

    ano_s, mes_s = comp.split("-")
    descricao = f"Comissão {vendedor.nome} ({mes_s}/{ano_s}) · {len(elegiveis)} venda(s)"
    if obs_limpa:
        descricao = f"{descricao} — {obs_limpa}"

    ids_vendas = [int(i["venda_id"]) for i in elegiveis]
    hoje_iso = hoje().isoformat()

    with transacao(db):
        categoria = _garantir_categoria_comissoes(db)
        despesa = Despesa(
            tipo=TipoDespesa.COMISSAO.value,
            data_compra=hoje_iso,
            fornecedor_id=None,
            vendedor_id=vendedor.id,
            categoria_id=categoria.id,
            descricao=descricao,
            valor_cent=total_comissao,
            forma_pagamento=FormaPagamento.PIX.value,
            conta_id=None,
            cartao_id=None,
            custo_fixo_id=None,
            competencia=comp,
        )
        db.add(despesa)
        db.flush()

        db.add(
            Parcela(
                venda_id=None,
                despesa_id=despesa.id,
                numero=1,
                total_parcelas=1,
                valor_cent=total_comissao,
                vencimento=venc_iso,
                forma_pagamento=FormaPagamento.PIX.value,
                status=StatusParcela.PENDENTE.value,
                pago_em=None,
                conta_id=None,
            )
        )

        fechamento = FechamentoComissao(
            vendedor_id=vendedor.id,
            competencia=comp,
            valor_cent=total_comissao,
            despesa_id=despesa.id,
            observacao=obs_limpa,
        )
        db.add(fechamento)
        db.flush()

        db.execute(
            update(Venda)
            .where(Venda.id.in_(ids_vendas), Venda.fechamento_comissao_id.is_(None))
            .values(fechamento_comissao_id=fechamento.id)
        )
        db.flush()

    db.expire_all()
    db.refresh(fechamento)
    return fechamento


def reabrir_comissao(
    db: Session,
    fechamento_id: int,
    confirmar_se_paga: bool = False,
) -> None:
    """Reabre um fechamento: remove a despesa/parcela, solta vendas e exclui o fechamento."""
    fechamento = db.get(FechamentoComissao, fechamento_id)
    if fechamento is None:
        raise NaoEncontradoError("Fechamento de comissão não encontrado.")

    despesa_id = fechamento.despesa_id
    if despesa_id is not None:
        qtd_pagas = int(
            db.execute(
                select(func.count(Parcela.id)).where(
                    Parcela.despesa_id == despesa_id,
                    Parcela.status == StatusParcela.PAGO.value,
                )
            ).scalar_one()
        )
        if qtd_pagas > 0 and not confirmar_se_paga:
            raise RegraNegocioError(
                "A despesa desta comissão já possui pagamento registrado. "
                "Confirme explicitamente a reabertura para remover a despesa paga."
            )

    with transacao(db):
        db.execute(
            update(Venda)
            .where(Venda.fechamento_comissao_id == fechamento.id)
            .values(fechamento_comissao_id=None)
        )
        db.execute(delete(FechamentoComissao).where(FechamentoComissao.id == fechamento.id))
        if despesa_id is not None:
            db.execute(delete(Despesa).where(Despesa.id == despesa_id))
        db.flush()

    db.expire_all()
