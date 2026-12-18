"""Consultas da aba Estoque (Valor em Estoque / Capital Imobilizado) do Dashboard."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services._custos_helpers import custo_quantidade_cent, listar_insumos_ativos
from app.services._dashboard_periodo import cent_para_reais
from app.services.estoque_ambar import listar_ambares


def aba_estoque(db: Session) -> dict[str, Any]:
    """Consolida o valor em estoque (R$) entre âmbares, frascos, embalagens e insumos."""
    linhas_amb, res_amb = listar_ambares(db)
    insumos = listar_insumos_ativos(db)

    tot_ambar = 0
    lista_ambares: list[dict[str, Any]] = []
    todos_itens: list[dict[str, Any]] = []
    for ln in linhas_amb:
        a = ln["ambar"]
        val = int(ln["valor_cent"])
        saldo = float(a.saldo_ml)
        if val > 0:
            tot_ambar += val
            todos_itens.append({"nome": f"{a.fragrancia_nome} (âmbar)", "grupo": "Âmbar", "valor_cent": val})
        if saldo > 0 or a.minimo_ml > 0:
            lista_ambares.append({
                "nome": a.fragrancia_nome,
                "colecao": ln["colecao"],
                "genero": ln["genero"],
                "saldo_ml": round(saldo, 1),
                "custo_10ml_cent": int(round(ln["custo_ml_pm"] / 100.0)),
                "valor_cent": val,
            })
    lista_ambares.sort(key=lambda x: (-x["valor_cent"], -x["saldo_ml"], x["nome"]))

    grupos_cent = {
        "FRASCO": 0,
        "EMBALAGEM": 0,
        "BASE_QUIM": 0,
        "ESSENCIA": 0,
    }
    lista_insumos: list[dict[str, Any]] = []
    for i in insumos:
        saldo = float(i.estoque_atual)
        val = custo_quantidade_cent(i.custo_por_mil_cent, saldo) if saldo > 0 else 0
        if i.tipo == "EMBALAGEM":
            chave_g = "FRASCO" if i.subgrupo == "FRASCO" else "EMBALAGEM"
            rot_g = "Frasco" if chave_g == "FRASCO" else "Embalagem"
        elif i.tipo == "ESSENCIA":
            chave_g, rot_g = "ESSENCIA", "Essência"
        else:
            chave_g, rot_g = "BASE_QUIM", "Base / Químico"
        grupos_cent[chave_g] += val
        if val > 0:
            todos_itens.append({"nome": i.nome, "grupo": rot_g, "valor_cent": val})
        lista_insumos.append({
            "nome": i.nome,
            "grupo": rot_g,
            "saldo": round(saldo, 2),
            "unidade": i.unidade_estoque.lower(),
            "custo_por_mil_cent": i.custo_por_mil_cent,
            "valor_cent": val,
        })
    lista_insumos.sort(key=lambda x: (-x["valor_cent"], x["nome"]))
    todos_itens.sort(key=lambda x: (-x["valor_cent"], x["nome"]))

    tot_frasco_emb = grupos_cent["FRASCO"] + grupos_cent["EMBALAGEM"]
    tot_insumos = grupos_cent["BASE_QUIM"] + grupos_cent["ESSENCIA"]
    total_geral = tot_ambar + tot_frasco_emb + tot_insumos

    fatias_raw = [
        ("Âmbares (líquido)", tot_ambar, "#870812"),
        ("Frascos & tampas", grupos_cent["FRASCO"], "#647781"),
        ("Embalagens", grupos_cent["EMBALAGEM"], "#C47E84"),
        ("Base & químicos", grupos_cent["BASE_QUIM"], "#0d6efd"),
        ("Essências puras", grupos_cent["ESSENCIA"], "#198754"),
    ]
    fatias = [
        {
            "rotulo": r,
            "valor_cent": v,
            "pct": round((v / total_geral) * 100.0, 1) if total_geral > 0 else 0.0,
            "cor": cor,
        }
        for r, v, cor in fatias_raw
        if v > 0
    ]
    top10 = todos_itens[:10]
    return {
        "total_cent": total_geral,
        "ambar_cent": tot_ambar,
        "frasco_emb_cent": tot_frasco_emb,
        "insumos_cent": tot_insumos,
        "resumo_ambar": res_amb,
        "fatias": fatias,
        "ambares": lista_ambares,
        "insumos": lista_insumos,
        "graficos": {
            "composicao": {
                "rotulos": [f["rotulo"] for f in fatias],
                "valores": [cent_para_reais(f["valor_cent"]) for f in fatias],
                "cores": [f["cor"] for f in fatias],
                "pcts": [f["pct"] for f in fatias],
            },
            "top": {
                "rotulos": [t["nome"] for t in top10],
                "valores": [cent_para_reais(t["valor_cent"]) for t in top10],
                "grupos": [t["grupo"] for t in top10],
            },
        },
    }
