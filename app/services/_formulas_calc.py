"""Motor de cálculo químico de fórmulas: conversões ml/g/gotas, álcool q.s.p. e alertas."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import UnidadeMedidaFormula
from app.erros import RegraNegocioError
from app.models_producao import Insumo
from app.services.insumos import (
    custo_quantidade_cent,
    obter_insumo,
    obter_insumo_por_codigo,
    resolver_kit_padrao,
)

_RE_VOLUME_NOME = re.compile(r"\s+(\d+(?:[.,]\d+)?)\s*(?:ML|G)\b.*$", re.IGNORECASE)


@dataclass
class EnhancerEntrada:
    insumo_id: int
    unidade_entrada: str
    quantidade_entrada: float


def extrair_fragrancia_e_volume(nome_produto: str) -> tuple[str, float]:
    """Extrai o nome base da fragrância e o volume em ml (ex.: 'BRAVE 50ML' -> ('BRAVE', 50.0))."""
    m = _RE_VOLUME_NOME.search(nome_produto.strip())
    if not m:
        return nome_produto.strip().upper(), 50.0
    vol = float(m.group(1).replace(",", "."))
    base = nome_produto[: m.start()].strip().upper()
    return base or nome_produto.strip().upper(), vol


def converter_medida(qtd: float, unidade: str, insumo: Insumo) -> tuple[float, float, float]:
    """Converte quantidade em ML, G ou GOTAS para a tripla (ml, g, gotas)."""
    u = unidade.strip().upper()
    dens = float(insumo.densidade_g_ml or 1.0)
    gpm = float(insumo.gotas_por_ml or 25.0)
    if u == UnidadeMedidaFormula.ML.value:
        ml = float(qtd)
        g = ml * dens
        gotas = ml * gpm
    elif u == UnidadeMedidaFormula.G.value:
        g = float(qtd)
        ml = g / dens
        gotas = ml * gpm
    elif u == UnidadeMedidaFormula.GOTAS.value:
        gotas = float(qtd)
        ml = gotas / gpm
        g = ml * dens
    else:
        raise RegraNegocioError(f"Unidade inválida: {unidade!r}.")
    return round(ml, 4), round(g, 4), round(gotas, 1)


def calcular_composicao(
    db: Session,
    volume_base_ml: float,
    essencia_ml: float,
    propileno_ml: float,
    agua_ml: float,
    itens: list[EnhancerEntrada],
    essencia_insumo_id: int | None = None,
    solvente_insumo_id: int | None = None,
    propileno_insumo_id: int | None = None,
    agua_insumo_id: int | None = None,
    genero: str | None = None,
    custo_essencia_por_mil_override: int | None = None,
) -> dict[str, Any]:
    """Motor de cálculo com álcool q.s.p., conversão ml/g/gotas, alertas de perfumista e custo."""
    if volume_base_ml <= 0:
        raise RegraNegocioError("Volume base deve ser maior que zero.", campo="volume_base_ml")

    ins_solv = db.get(Insumo, solvente_insumo_id) if solvente_insumo_id else obter_insumo_por_codigo(db, "ALC96")
    ins_ess = db.get(Insumo, essencia_insumo_id) if essencia_insumo_id else obter_insumo_por_codigo(db, "ESSPAD")
    ins_prop = db.get(Insumo, propileno_insumo_id) if propileno_insumo_id else obter_insumo_por_codigo(db, "PROP")
    ins_agua = db.get(Insumo, agua_insumo_id) if agua_insumo_id else obter_insumo_por_codigo(db, "AGUA")

    enhancers_calc: list[dict[str, Any]] = []
    enhancers_ml = 0.0
    alertas: list[dict[str, str]] = []

    for ordem_idx, it in enumerate(itens, start=1):
        if it.quantidade_entrada <= 0:
            continue
        ins = obter_insumo(db, it.insumo_id)
        ml, g, gotas = converter_medida(it.quantidade_entrada, it.unidade_entrada, ins)
        enhancers_ml += ml
        pct_vol = (ml / volume_base_ml) * 100.0
        pct_ativo_real = pct_vol * (ins.diluicao_pct / 100.0)
        custo_c = custo_quantidade_cent(ins.custo_por_mil_cent, g if ins.unidade_estoque == "G" else ml)

        if not ins.disponivel:
            alertas.append({"nivel": "info", "msg": f"{ins.nome} está marcado como 'Em breve' na bancada."})

        enhancers_calc.append({
            "ordem": 30 + ordem_idx,
            "insumo": ins,
            "unidade_entrada": it.unidade_entrada,
            "quantidade_entrada": it.quantidade_entrada,
            "ml": round(ml, 3),
            "g": round(g, 3),
            "gotas": round(gotas, 1),
            "pct_vol": round(pct_vol, 2),
            "pct_ativo_real": round(pct_ativo_real, 3),
            "custo_cent": custo_c,
        })

    alcool_ml = round(volume_base_ml - (essencia_ml + propileno_ml + agua_ml + enhancers_ml), 3)
    if alcool_ml <= 0:
        alertas.insert(0, {"nivel": "danger", "msg": f"Soma dos ingredientes ultrapassa {volume_base_ml:g} ml (álcool = {alcool_ml:.2f} ml)."})

    solv_dens = ins_solv.densidade_g_ml if ins_solv else 0.808
    alcool_g = round(max(0.0, alcool_ml) * solv_dens, 3)
    ess_dens = ins_ess.densidade_g_ml if ins_ess else 0.940
    prop_dens = ins_prop.densidade_g_ml if ins_prop else 1.036
    agua_dens = ins_agua.densidade_g_ml if ins_agua else 1.000

    linhas_mistura: list[dict[str, Any]] = []
    if ins_solv and alcool_ml > 0:
        linhas_mistura.append({
            "ordem": 10, "papel": "Solvente (q.s.p.)", "insumo": ins_solv,
            "ml": alcool_ml, "g": alcool_g, "gotas": 0.0,
            "pct_vol": round((alcool_ml / volume_base_ml) * 100.0, 2),
            "custo_cent": custo_quantidade_cent(ins_solv.custo_por_mil_cent, alcool_ml),
        })
    if ins_ess and essencia_ml > 0:
        ess_pm = (
            custo_essencia_por_mil_override
            if (custo_essencia_por_mil_override is not None and ins_ess.codigo.upper() == "ESSPAD")
            else ins_ess.custo_por_mil_cent
        )
        linhas_mistura.append({
            "ordem": 20, "papel": "Composto aromático", "insumo": ins_ess,
            "ml": round(essencia_ml, 3), "g": round(essencia_ml * ess_dens, 3), "gotas": 0.0,
            "pct_vol": round((essencia_ml / volume_base_ml) * 100.0, 2),
            "custo_cent": custo_quantidade_cent(ess_pm, essencia_ml),
        })
    for enh in enhancers_calc:
        linhas_mistura.append({
            "ordem": enh["ordem"], "papel": "Enhancer / Ativo", "insumo": enh["insumo"],
            "ml": enh["ml"], "g": enh["g"], "gotas": enh["gotas"],
            "pct_vol": enh["pct_vol"], "custo_cent": enh["custo_cent"],
        })
    if ins_prop and propileno_ml > 0:
        linhas_mistura.append({
            "ordem": 50, "papel": "Co-solvente / Umectante", "insumo": ins_prop,
            "ml": round(propileno_ml, 3), "g": round(propileno_ml * prop_dens, 3),
            "gotas": round(propileno_ml * ins_prop.gotas_por_ml, 1),
            "pct_vol": round((propileno_ml / volume_base_ml) * 100.0, 2),
            "custo_cent": custo_quantidade_cent(ins_prop.custo_por_mil_cent, propileno_ml),
        })
    if ins_agua and agua_ml > 0:
        linhas_mistura.append({
            "ordem": 60, "papel": "Água (adicionar por último)", "insumo": ins_agua,
            "ml": round(agua_ml, 3), "g": round(agua_ml * agua_dens, 3),
            "gotas": round(agua_ml * ins_agua.gotas_por_ml, 1),
            "pct_vol": round((agua_ml / volume_base_ml) * 100.0, 2),
            "custo_cent": custo_quantidade_cent(ins_agua.custo_por_mil_cent, agua_ml),
        })

    carga_aromatica_pct = round(((essencia_ml + enhancers_ml) / volume_base_ml) * 100.0, 2)
    agua_total_pct = round(((agua_ml + max(0.0, alcool_ml) * 0.04) / volume_base_ml) * 100.0, 2)
    if agua_total_pct > 6.5 and carga_aromatica_pct >= 18.0:
        alertas.append({
            "nivel": "warning",
            "msg": f"Água total estimada em {agua_total_pct:.1f}% (já contando ~4% do álcool 96°) com carga de {carga_aromatica_pct:.1f}%: risco de turvação em cítricos/resinas.",
        })
    if enhancers_ml > 1.5 and volume_base_ml <= 55.0:
        alertas.append({
            "nivel": "info",
            "msg": f"Total de enhancers em {enhancers_ml:.2f} ml (acima da referência habitual de 1,0 ml em 50 ml).",
        })

    custo_liquido_cent = sum(ln["custo_cent"] for ln in linhas_mistura)
    peso_total_g = round(sum(ln["g"] for ln in linhas_mistura), 2)

    kit = resolver_kit_padrao(db, volume_base_ml, genero)
    custo_embalagem_cent = 0
    if kit:
        ins_map = {i.id: i for i in db.execute(select(Insumo)).scalars()}
        for ki in kit.itens:
            ins_k = ins_map.get(ki.insumo_id)
            if ins_k:
                custo_embalagem_cent += custo_quantidade_cent(ins_k.custo_por_mil_cent, ki.quantidade)

    return {
        "volume_base_ml": volume_base_ml,
        "alcool_ml": alcool_ml,
        "alcool_g": alcool_g,
        "enhancers_ml": round(enhancers_ml, 3),
        "carga_aromatica_pct": carga_aromatica_pct,
        "agua_total_pct": agua_total_pct,
        "peso_total_g": peso_total_g,
        "custo_liquido_cent": custo_liquido_cent,
        "custo_embalagem_cent": custo_embalagem_cent,
        "custo_total_cent": custo_liquido_cent + custo_embalagem_cent,
        "linhas": linhas_mistura,
        "enhancers": enhancers_calc,
        "alertas": alertas,
        "valido": alcool_ml > 0,
    }
