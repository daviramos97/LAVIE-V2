"""Gestão de Fórmulas Versionadas, Templates de DNA La Vie e Catálogo de Fragrâncias."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import Produto
from app.models_producao import Formula, FormulaItem, Insumo, LoteItem, TemplateFormula
from app.services._formulas_calc import (
    EnhancerEntrada,
    calcular_composicao,
    converter_medida,
    extrair_fragrancia_e_volume,
)
from app.services.insumos import obter_insumo_por_codigo
from app.util.texto import normalizar

__all__ = [
    "EnhancerEntrada",
    "FormulaEntrada",
    "aplicar_template_em_colecao",
    "aplicar_template_em_fragrancia",
    "calcular_composicao",
    "converter_medida",
    "extrair_fragrancia_e_volume",
    "listar_fragrancias_catalogo",
    "listar_templates",
    "listar_versoes_formula",
    "obter_formula_ativa",
    "restaurar_versao_formula",
    "salvar_formula",
]


@dataclass
class FormulaEntrada:
    fragrancia_nome: str
    colecao: str | None = None
    genero: str | None = None
    volume_base_ml: float = 50.0
    essencia_insumo_id: int | None = None
    essencia_ml: float = 10.0
    solvente_insumo_id: int | None = None
    propileno_insumo_id: int | None = None
    propileno_ml: float = 1.0
    agua_insumo_id: int | None = None
    agua_ml: float = 1.0
    dias_maceracao: int = 15
    notas_perfumista: str | None = None
    avaliacao: int | None = None
    itens: list[EnhancerEntrada] = field(default_factory=list)
    forcar_nova_versao: bool = False


def listar_templates(db: Session) -> list[TemplateFormula]:
    return list(
        db.execute(
            select(TemplateFormula)
            .options(selectinload(TemplateFormula.itens))
            .where(TemplateFormula.ativo == 1)
            .order_by(TemplateFormula.id)
        ).scalars()
    )


def obter_formula_ativa(db: Session, fragrancia_nome: str) -> Formula | None:
    return db.execute(
        select(Formula)
        .options(selectinload(Formula.itens))
        .where(func.lower(Formula.fragrancia_nome) == fragrancia_nome.strip().lower(), Formula.ativa == 1)
        .order_by(Formula.versao.desc())
    ).scalars().first()


def listar_versoes_formula(db: Session, fragrancia_nome: str) -> list[Formula]:
    return list(
        db.execute(
            select(Formula)
            .options(selectinload(Formula.itens))
            .where(func.lower(Formula.fragrancia_nome) == fragrancia_nome.strip().lower())
            .order_by(Formula.versao.desc())
        ).scalars()
    )


def salvar_formula(db: Session, dados: FormulaEntrada) -> Formula:
    """Salva ou cria nova versão imutável (v1 -> v2) se já usada em lote ou solicitado."""
    nome_clean = dados.fragrancia_nome.strip().upper()
    if not nome_clean:
        raise RegraNegocioError("Informe o nome da fragrância.", campo="fragrancia_nome")

    calc = calcular_composicao(
        db,
        volume_base_ml=dados.volume_base_ml,
        essencia_ml=dados.essencia_ml,
        propileno_ml=dados.propileno_ml,
        agua_ml=dados.agua_ml,
        itens=dados.itens,
        essencia_insumo_id=dados.essencia_insumo_id,
        solvente_insumo_id=dados.solvente_insumo_id,
        propileno_insumo_id=dados.propileno_insumo_id,
        agua_insumo_id=dados.agua_insumo_id,
        genero=dados.genero,
    )
    if not calc["valido"]:
        raise RegraNegocioError("Soma dos ingredientes excede o volume base (álcool não pode ser <= 0).")

    solv = db.get(Insumo, dados.solvente_insumo_id) if dados.solvente_insumo_id else obter_insumo_por_codigo(db, "ALC96")
    ess = db.get(Insumo, dados.essencia_insumo_id) if dados.essencia_insumo_id else obter_insumo_por_codigo(db, "ESSPAD")
    prop = db.get(Insumo, dados.propileno_insumo_id) if dados.propileno_insumo_id else obter_insumo_por_codigo(db, "PROP")
    agua = db.get(Insumo, dados.agua_insumo_id) if dados.agua_insumo_id else obter_insumo_por_codigo(db, "AGUA")

    atual = obter_formula_ativa(db, nome_clean)
    usada_em_lote = False
    if atual is not None:
        usada_em_lote = (
            db.execute(select(func.count(LoteItem.id)).where(LoteItem.formula_id == atual.id)).scalar_one() > 0
        )

    criar_nova = atual is None or usada_em_lote or dados.forcar_nova_versao

    with transacao(db):
        if criar_nova:
            max_v = db.execute(
                select(func.coalesce(func.max(Formula.versao), 0)).where(func.lower(Formula.fragrancia_nome) == nome_clean.lower())
            ).scalar_one()
            if atual is not None:
                atual.ativa = 0
            formula = Formula(
                fragrancia_nome=nome_clean,
                colecao=dados.colecao,
                genero=dados.genero,
                versao=int(max_v) + 1,
                ativa=1,
                volume_base_ml=float(dados.volume_base_ml),
                essencia_insumo_id=ess.id if ess else None,
                essencia_ml=float(dados.essencia_ml),
                solvente_insumo_id=solv.id if solv else None,
                propileno_insumo_id=prop.id if prop else None,
                propileno_ml=float(dados.propileno_ml),
                agua_insumo_id=agua.id if agua else None,
                agua_ml=float(dados.agua_ml),
                dias_maceracao=max(0, int(dados.dias_maceracao)),
                notas_perfumista=(dados.notas_perfumista or "").strip() or None,
                avaliacao=dados.avaliacao,
            )
            db.add(formula)
            db.flush()
        else:
            formula = atual
            formula.colecao = dados.colecao or formula.colecao
            formula.genero = dados.genero or formula.genero
            formula.volume_base_ml = float(dados.volume_base_ml)
            formula.essencia_insumo_id = ess.id if ess else None
            formula.essencia_ml = float(dados.essencia_ml)
            formula.solvente_insumo_id = solv.id if solv else None
            formula.propileno_insumo_id = prop.id if prop else None
            formula.propileno_ml = float(dados.propileno_ml)
            formula.agua_insumo_id = agua.id if agua else None
            formula.agua_ml = float(dados.agua_ml)
            formula.dias_maceracao = max(0, int(dados.dias_maceracao))
            formula.notas_perfumista = (dados.notas_perfumista or "").strip() or None
            formula.avaliacao = dados.avaliacao
            for old_it in list(formula.itens):
                db.delete(old_it)
            db.flush()

        for idx, enh in enumerate(calc["enhancers"], start=1):
            db.add(
                FormulaItem(
                    formula_id=formula.id,
                    insumo_id=enh["insumo"].id,
                    unidade_entrada=enh["unidade_entrada"],
                    quantidade_entrada=float(enh["quantidade_entrada"]),
                    quantidade_ml=float(enh["ml"]),
                    quantidade_g=float(enh["g"]),
                    ordem=idx * 10,
                )
            )
        db.flush()

    db.expire_all()
    return obter_formula_ativa(db, nome_clean)  # type: ignore[return-value]


def restaurar_versao_formula(db: Session, formula_id: int) -> Formula:
    alvo = db.get(Formula, formula_id)
    if alvo is None:
        raise NaoEncontradoError("Versão de fórmula não encontrada.")
    with transacao(db):
        outras = list(
            db.execute(select(Formula).where(func.lower(Formula.fragrancia_nome) == alvo.fragrancia_nome.lower())).scalars()
        )
        for f in outras:
            f.ativa = 1 if f.id == alvo.id else 0
        db.flush()
    db.expire_all()
    return obter_formula_ativa(db, alvo.fragrancia_nome)  # type: ignore[return-value]


def aplicar_template_em_fragrancia(
    db: Session,
    fragrancia_nome: str,
    template_id: int,
    colecao: str | None = None,
    genero: str | None = None,
) -> Formula:
    tpl = db.execute(
        select(TemplateFormula).options(selectinload(TemplateFormula.itens)).where(TemplateFormula.id == template_id)
    ).scalar_one_or_none()
    if tpl is None:
        raise NaoEncontradoError("Template de fórmula não encontrado.")
    itens = [EnhancerEntrada(it.insumo_id, it.unidade_entrada, it.quantidade_entrada) for it in tpl.itens]
    return salvar_formula(
        db,
        FormulaEntrada(
            fragrancia_nome=fragrancia_nome,
            colecao=colecao,
            genero=genero,
            volume_base_ml=tpl.volume_base_ml,
            essencia_ml=tpl.essencia_ml,
            propileno_ml=tpl.propileno_ml,
            agua_ml=tpl.agua_ml,
            dias_maceracao=tpl.dias_maceracao,
            notas_perfumista=f"Aplicado template: {tpl.nome}",
            itens=itens,
        ),
    )


def aplicar_template_em_colecao(
    db: Session,
    template_id: int,
    colecao: str = "",
    genero: str = "",
    apenas_sem_formula: bool = True,
) -> int:
    frags = listar_fragrancias_catalogo(db, colecao=colecao, genero=genero)
    aplicadas = 0
    for ent in frags:
        if apenas_sem_formula and ent["formula"] is not None:
            continue
        aplicar_template_em_fragrancia(db, ent["fragrancia"], template_id, ent["colecao"], ent["genero"])
        aplicadas += 1
    return aplicadas


def listar_fragrancias_catalogo(
    db: Session,
    q: str = "",
    colecao: str = "",
    genero: str = "",
) -> list[dict[str, Any]]:
    prods = list(db.execute(select(Produto).where(Produto.ativo == 1).order_by(func.norm(Produto.nome))).scalars())
    formulas_ativas = {
        f.fragrancia_nome.upper(): f
        for f in db.execute(select(Formula).options(selectinload(Formula.itens)).where(Formula.ativa == 1)).scalars()
    }
    from app.models_producao import KitEmbalagem
    from app.services._custos_helpers import calcular_custo_liquido_formula, custo_quantidade_cent
    from app.services.custos_config import mapa_custos_essencia
    from app.services.custos_producao import _resolver_insumos_base

    ess_map = mapa_custos_essencia(db)
    ins_todos = list(db.execute(select(Insumo)).scalars())
    ins_por_id = {i.id: i for i in ins_todos}
    base_ins = _resolver_insumos_base(ins_todos)
    kits_ativos = list(
        db.execute(select(KitEmbalagem).options(selectinload(KitEmbalagem.itens)).where(KitEmbalagem.ativo == 1)).scalars()
    )

    def _custo_kit_mem(vol_ml: float, gen_raw: str | None) -> int:
        g = (gen_raw or "MASCULINO").upper()
        if g not in ("MASCULINO", "FEMININO"):
            g = "MASCULINO"
        kit = next((k for k in kits_ativos if abs(k.volume_ml - vol_ml) < 0.5 and k.genero == g), None)
        if kit is None:
            kit = next((k for k in kits_ativos if abs(k.volume_ml - vol_ml) < 0.5), None)
        if kit is None:
            return 0
        return sum(
            custo_quantidade_cent(ins_por_id[ki.insumo_id].custo_por_mil_cent, ki.quantidade)
            for ki in kit.itens
            if ki.insumo_id in ins_por_id
        )

    agrupado: dict[str, dict[str, Any]] = {}
    for p in prods:
        if "HIDRATANTE" in p.nome.upper():
            continue
        base, vol = extrair_fragrancia_e_volume(p.nome)
        ent = agrupado.get(base)
        if ent is None:
            ent = {
                "fragrancia": base, "colecao": p.colecao or "", "genero": p.genero,
                "inspiracao": p.inspiracao or "", "familia": p.familia_olfativa or "",
                "produtos": [], "estoque_50ml": 0, "custo_50ml_cent": 0,
            }
            agrupado[base] = ent
        ent["produtos"].append({"id": p.id, "codigo": p.codigo, "nome": p.nome, "vol": vol, "estoque": p.estoque})
        if abs(vol - 50.0) < 0.5:
            ent["estoque_50ml"] = p.estoque
            ent["custo_50ml_cent"] = p.custo_cent
        if not ent["colecao"] and p.colecao:
            ent["colecao"] = p.colecao
        if not ent["inspiracao"] and p.inspiracao:
            ent["inspiracao"] = p.inspiracao

    for fname, form in formulas_ativas.items():
        if fname not in agrupado:
            agrupado[fname] = {
                "fragrancia": fname, "colecao": form.colecao or "", "genero": form.genero or "NAO_INFORMADO",
                "inspiracao": "", "familia": "", "produtos": [], "estoque_50ml": 0, "custo_50ml_cent": 0,
            }

    norm_q, col_f, gen_f = normalizar(q), colecao.strip().upper(), genero.strip().upper()
    lista: list[dict[str, Any]] = []
    for base in sorted(agrupado.keys()):
        ent = agrupado[base]
        if col_f and (ent["colecao"] or "").upper() != col_f:
            continue
        if gen_f and (ent["genero"] or "").upper() != gen_f:
            continue
        if norm_q and norm_q not in normalizar(f"{base} {ent['inspiracao']} {ent['colecao']}"):
            continue
        reg_ess = ess_map.get(base)
        ent["ess_personalizada"] = reg_ess is not None
        form = formulas_ativas.get(base)
        if form is not None:
            vol_b = float(form.volume_base_ml or 50.0)
            liq = calcular_custo_liquido_formula(
                form, vol_b, ins_por_id, base_ins,
                essencia_por_mil_override=(reg_ess.custo_por_mil_cent if reg_ess else None),
            )
            c_emb = _custo_kit_mem(vol_b, ent["genero"])
            ent["calc"] = {
                "alcool_ml": round(liq["alc_ml"], 2),
                "carga_aromatica_pct": round(((liq["ess_ml"] + liq["enh_ml"]) / max(1.0, vol_b)) * 100.0, 2),
                "custo_liquido_cent": liq["c_liquido"],
                "custo_embalagem_cent": c_emb,
                "custo_total_cent": liq["c_liquido"] + c_emb,
            }
            ent["formula"] = form
        else:
            ent["formula"], ent["calc"] = None, None
        lista.append(ent)
    return lista
