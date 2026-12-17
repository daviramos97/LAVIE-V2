"""Previsão Mensal: parcelas pendentes + custos fixos virtuais futuros × receitas previstas."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import StatusDespesa, StatusParcela, StatusVenda
from app.models import (
    CartaoCredito,
    CategoriaDespesa,
    Cliente,
    Despesa,
    Fornecedor,
    Parcela,
    Venda,
    Vendedor,
)
from app.services._financeiro_modelos import rotulo_competencia
from app.services.custos_fixos import projetar_custos_fixos
from app.services.parcelas import montar_descricao_parcela
from app.util.datas import add_meses, competencia as extrair_competencia, hoje


def previsao_mensal(
    db: Session,
    meses_futuros: int = 6,
    *,
    data_ref: date | None = None,
) -> dict[str, Any]:
    """Agrupa despesas PENDENTE + custos fixos virtuais futuros por YYYY-MM vs receitas previstas."""
    ref = data_ref or hoje()
    hoje_iso = ref.isoformat()
    limite_7_iso = (ref + timedelta(days=7)).isoformat()
    comp_atual = extrair_competencia(ref)
    horizonte = max(0, int(meses_futuros))

    meses_alvo: list[str] = [
        extrair_competencia(add_meses(date(ref.year, ref.month, 1), i))
        for i in range(0, horizonte + 1)
    ]

    rows_desp = db.execute(
        select(
            Parcela,
            Despesa.id.label("despesa_id"),
            Despesa.tipo.label("despesa_tipo"),
            Despesa.descricao.label("despesa_descricao"),
            Despesa.conta_id.label("despesa_conta_id"),
            Fornecedor.nome.label("fornecedor_nome"),
            Vendedor.nome.label("vendedor_nome"),
            CategoriaDespesa.nome.label("categoria_nome"),
            CartaoCredito.nome.label("cartao_nome"),
            CartaoCredito.conta_pagamento_id.label("cartao_conta_id"),
        )
        .join(Despesa, Despesa.id == Parcela.despesa_id)
        .outerjoin(Fornecedor, Fornecedor.id == Despesa.fornecedor_id)
        .outerjoin(Vendedor, Vendedor.id == Despesa.vendedor_id)
        .outerjoin(CategoriaDespesa, CategoriaDespesa.id == Despesa.categoria_id)
        .outerjoin(CartaoCredito, CartaoCredito.id == Despesa.cartao_id)
        .where(
            Parcela.despesa_id.is_not(None),
            Parcela.status == StatusParcela.PENDENTE.value,
            Despesa.status != StatusDespesa.CANCELADA.value,
        )
        .order_by(Parcela.vencimento.asc(), Parcela.id.asc())
    ).all()

    rows_rec = db.execute(
        select(
            Parcela,
            Venda.numero.label("venda_numero"),
            Cliente.nome.label("cliente_cadastrado"),
            Venda.cliente_nome_avulso.label("cliente_avulso"),
        )
        .join(Venda, Venda.id == Parcela.venda_id)
        .outerjoin(Cliente, Cliente.id == Venda.cliente_id)
        .where(
            Parcela.venda_id.is_not(None),
            Parcela.status == StatusParcela.PENDENTE.value,
            Venda.status != StatusVenda.CANCELADA.value,
        )
        .order_by(Parcela.vencimento.asc(), Parcela.id.asc())
    ).all()

    vencidas_despesas: list[dict[str, Any]] = []
    despesas_por_mes: dict[str, list[dict[str, Any]]] = {m: [] for m in meses_alvo}
    proximos_7_pagar = 0
    qtd_7_pagar = 0

    for r in rows_desp:
        p: Parcela = r[0]
        contraparte = (r.fornecedor_nome or r.vendedor_nome or "—").strip()
        atrasado = p.vencimento < hoje_iso
        na_semana = (not atrasado) and (p.vencimento <= limite_7_iso)
        item = {
            "virtual": False,
            "parcela_id": p.id,
            "despesa_id": r.despesa_id,
            "despesa_tipo": r.despesa_tipo,
            "fornecedor_nome": contraparte,
            "categoria_nome": r.categoria_nome,
            "cartao_nome": r.cartao_nome,
            "descricao": montar_descricao_parcela(
                numero_parcela=p.numero,
                total_parcelas=p.total_parcelas,
                fornecedor_nome=contraparte,
                categoria_nome=r.categoria_nome,
                descricao=r.despesa_descricao,
            ),
            "valor_cent": p.valor_cent,
            "vencimento": p.vencimento,
            "dia": int(p.vencimento[8:10]),
            "forma_pagamento": p.forma_pagamento,
            "atrasado": atrasado,
            "na_semana": na_semana,
            "conta_sugerida_id": p.conta_id or r.cartao_conta_id or r.despesa_conta_id,
        }
        if atrasado:
            vencidas_despesas.append(item)
        else:
            if na_semana:
                proximos_7_pagar += p.valor_cent
                qtd_7_pagar += 1
            despesas_por_mes.setdefault(p.vencimento[:7], []).append(item)

    vencidas_receitas: list[dict[str, Any]] = []
    receitas_por_mes: dict[str, int] = {m: 0 for m in meses_alvo}
    qtd_receitas_por_mes: dict[str, int] = {m: 0 for m in meses_alvo}
    proximos_7_receber = 0
    qtd_7_receber = 0

    for r in rows_rec:
        p = r[0]
        cliente = (r.cliente_cadastrado or r.cliente_avulso or "").strip() or "Balcão / Avulso"
        if p.vencimento < hoje_iso:
            vencidas_receitas.append(
                {
                    "parcela_id": p.id,
                    "venda_id": p.venda_id,
                    "descricao": montar_descricao_parcela(
                        numero_parcela=p.numero,
                        total_parcelas=p.total_parcelas,
                        numero_pedido=r.venda_numero,
                        cliente_nome=cliente,
                    ),
                    "valor_cent": p.valor_cent,
                    "vencimento": p.vencimento,
                }
            )
        else:
            if p.vencimento <= limite_7_iso:
                proximos_7_receber += p.valor_cent
                qtd_7_receber += 1
            comp = p.vencimento[:7]
            receitas_por_mes[comp] = receitas_por_mes.get(comp, 0) + p.valor_cent
            qtd_receitas_por_mes[comp] = qtd_receitas_por_mes.get(comp, 0) + 1
            despesas_por_mes.setdefault(comp, [])

    total_fixos_virtuais = 0
    for comp in meses_alvo:
        for proj in projetar_custos_fixos(db, comp):
            venc = proj["vencimento"]
            na_semana = hoje_iso <= venc <= limite_7_iso
            despesas_por_mes.setdefault(comp, []).append(
                {
                    "virtual": True,
                    "custo_fixo_id": proj["custo_fixo_id"],
                    "parcela_id": None,
                    "despesa_id": None,
                    "despesa_tipo": "FIXA",
                    "fornecedor_nome": proj["fornecedor_nome"],
                    "categoria_nome": proj["categoria_nome"],
                    "cartao_nome": None,
                    "descricao": proj["descricao"],
                    "valor_cent": proj["valor_cent"],
                    "vencimento": venc,
                    "dia": int(venc[8:10]),
                    "forma_pagamento": proj["forma_pagamento"],
                    "atrasado": venc < hoje_iso,
                    "na_semana": na_semana,
                    "conta_sugerida_id": proj["conta_id"],
                }
            )
            total_fixos_virtuais += proj["valor_cent"]
            if na_semana:
                proximos_7_pagar += proj["valor_cent"]
                qtd_7_pagar += 1

    blocos_meses: list[dict[str, Any]] = []
    total_saidas_futuras = 0
    total_receitas_futuras = 0

    for comp in sorted(despesas_por_mes.keys()):
        itens_mes = sorted(despesas_por_mes[comp], key=lambda x: (x["vencimento"], x["virtual"]))
        saidas_reais = sum(i["valor_cent"] for i in itens_mes if not i["virtual"])
        saidas_virtuais = sum(i["valor_cent"] for i in itens_mes if i["virtual"])
        saidas_mes = saidas_reais + saidas_virtuais
        receitas_mes = receitas_por_mes.get(comp, 0)
        total_saidas_futuras += saidas_mes
        total_receitas_futuras += receitas_mes
        blocos_meses.append(
            {
                "competencia": comp,
                "titulo": rotulo_competencia(comp),
                "eh_mes_atual": comp == comp_atual,
                "itens": itens_mes,
                "qtd_itens": len(itens_mes),
                "qtd_fixos_virtuais": sum(1 for i in itens_mes if i["virtual"]),
                "saidas_reais_cent": saidas_reais,
                "saidas_fixos_virtuais_cent": saidas_virtuais,
                "saidas_previstas_cent": saidas_mes,
                "receitas_previstas_cent": receitas_mes,
                "qtd_receitas_previstas": qtd_receitas_por_mes.get(comp, 0),
                "saldo_projetado_cent": receitas_mes - saidas_mes,
            }
        )

    total_vencido_pagar = sum(i["valor_cent"] for i in vencidas_despesas)
    total_vencido_receber = sum(i["valor_cent"] for i in vencidas_receitas)

    return {
        "meses_futuros": horizonte,
        "vencidas": {
            "despesas": vencidas_despesas,
            "receitas": vencidas_receitas,
            "total_despesas_cent": total_vencido_pagar,
            "total_receitas_cent": total_vencido_receber,
            "qtd_despesas": len(vencidas_despesas),
            "qtd_receitas": len(vencidas_receitas),
        },
        "proximos_7_dias": {
            "total_despesas_cent": proximos_7_pagar,
            "qtd_despesas": qtd_7_pagar,
            "total_receitas_cent": proximos_7_receber,
            "qtd_receitas": qtd_7_receber,
        },
        "meses": blocos_meses,
        "resumo": {
            "total_vencido_pagar_cent": total_vencido_pagar,
            "qtd_vencido_pagar": len(vencidas_despesas),
            "total_vencido_receber_cent": total_vencido_receber,
            "proximos_7_dias_pagar_cent": proximos_7_pagar,
            "qtd_7_dias_pagar": qtd_7_pagar,
            "proximos_7_dias_receber_cent": proximos_7_receber,
            "total_saidas_futuras_cent": total_saidas_futuras,
            "total_receitas_futuras_cent": total_receitas_futuras,
            "total_fixos_virtuais_cent": total_fixos_virtuais,
        },
    }
