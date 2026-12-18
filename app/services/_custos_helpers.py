"""Helpers numéricos e de itens flat para a Engenharia de Custos."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models_producao import Formula, Insumo
from app.util.datas import agora

_RE_SLUG = re.compile(r"[^A-Z0-9_]+")
_RE_VOLUME_NOME = re.compile(r"\s+(\d+(?:[.,]\d+)?)\s*(?:ML|G)\b.*$", re.IGNORECASE)


def slug_codigo(texto: str, prefixo: str, limite: int = 24) -> str:
    limpo = _RE_SLUG.sub("_", texto.strip().upper()).strip("_")
    return limpo[:limite] or prefixo


def por_mil_para_reais(custo_por_mil_cent: int) -> float:
    return round(int(custo_por_mil_cent or 0) / 100_000.0, 6)


def custo_quantidade_cent(custo_por_mil_cent: int, quantidade: float) -> int:
    return int(round((int(custo_por_mil_cent or 0) * float(quantidade)) / 1000.0))


def extrair_fragrancia_e_volume(nome_produto: str) -> tuple[str, float]:
    m = _RE_VOLUME_NOME.search(nome_produto.strip())
    if not m:
        return nome_produto.strip().upper(), 50.0
    vol = float(m.group(1).replace(",", "."))
    base = nome_produto[: m.start()].strip().upper()
    return base or nome_produto.strip().upper(), vol


def listar_insumos_ativos(db: Session, tipo: str = "") -> list[Insumo]:
    stmt = select(Insumo).where(Insumo.ativo == 1)
    if tipo:
        stmt = stmt.where(Insumo.tipo == tipo.strip().upper())
    return list(db.execute(stmt.order_by(Insumo.tipo, Insumo.subgrupo, Insumo.nome)).scalars())


def obter_insumo_por_codigo(db: Session, codigo: str) -> Insumo | None:
    return db.execute(select(Insumo).where(func.lower(Insumo.codigo) == codigo.strip().lower())).scalar_one_or_none()


def atualizar_custo_flat_insumo(
    db: Session, insumo_id: int, valor_cent: int, por_quantidade: float = 1.0, motivo: str | None = None
) -> Insumo:
    if por_quantidade <= 0:
        raise RegraNegocioError("Quantidade de referência deve ser maior que zero.")
    from app.services.custos_matriz import registrar_historico_preco

    with transacao(db):
        ins = db.get(Insumo, insumo_id)
        if ins is None:
            raise NaoEncontradoError("Insumo não encontrado.")
        anterior = int(ins.custo_por_mil_cent)
        novo = int(round((max(0, int(valor_cent)) / float(por_quantidade)) * 1000.0))
        ins.custo_por_mil_cent = novo
        ins.atualizado_em = agora()
        registrar_historico_preco(
            db,
            entidade_tipo="INSUMO",
            insumo_id=ins.id,
            referencia_nome=ins.nome,
            unidade=ins.unidade_estoque,
            custo_anterior_mil_cent=anterior,
            custo_novo_mil_cent=novo,
            motivo=motivo,
        )
        db.flush()
    db.expire_all()
    return db.get(Insumo, insumo_id)  # type: ignore[return-value]


def criar_insumo_flat(
    db: Session,
    *,
    nome: str,
    tipo: str = "EMBALAGEM",
    subgrupo: str = "EMBALAGEM",
    unidade: str = "UN",
    escopo_genero: str = "TODOS",
    valor_cent: int = 0,
    por_quantidade: float = 1.0,
) -> Insumo:
    limpo = (nome or "").strip()
    if not limpo:
        raise RegraNegocioError("Informe o nome do item.", campo="nome")
    un = (unidade or "UN").strip().upper()
    if un not in ("ML", "G", "UN"):
        un = "UN"
    tp = (tipo or "EMBALAGEM").strip().upper()
    if tp not in ("SOLVENTE", "ADITIVO_BASE", "ESSENCIA", "EMBALAGEM"):
        tp = "EMBALAGEM"
    sg = "LIQUIDO" if tp != "EMBALAGEM" else ("FRASCO" if subgrupo.upper() == "FRASCO" else "EMBALAGEM")
    esc = (escopo_genero or "TODOS").strip().upper()
    if esc not in ("TODOS", "MASCULINO", "FEMININO"):
        esc = "TODOS"
    if por_quantidade <= 0:
        por_quantidade = 1.0
    pm = int(round((max(0, int(valor_cent)) / float(por_quantidade)) * 1000.0))
    from app.services.custos_matriz import registrar_historico_preco

    with transacao(db):
        base_cod = slug_codigo(limpo, "ITEM", 16)
        cod, seq = base_cod, 2
        while db.execute(select(Insumo.id).where(func.upper(Insumo.codigo) == cod)).first():
            cod = f"{base_cod}_{seq}"
            seq += 1
        ins = Insumo(
            codigo=cod, nome=limpo, tipo=tp, subgrupo=sg, unidade_estoque=un,
            escopo_genero=esc, custo_por_mil_cent=pm, disponivel=1, ativo=1,
        )
        db.add(ins)
        db.flush()
        if pm > 0:
            registrar_historico_preco(
                db, entidade_tipo="INSUMO", insumo_id=ins.id, referencia_nome=ins.nome,
                unidade=un, custo_anterior_mil_cent=0, custo_novo_mil_cent=pm, motivo="Cadastro inicial",
            )
            db.flush()
        iid = ins.id
    db.expire_all()
    return db.get(Insumo, iid)  # type: ignore[return-value]


def excluir_insumo_flat(db: Session, insumo_id: int) -> None:
    from sqlalchemy import delete
    from app.models_producao import FormulaItem, KitEmbalagemItem, TemplateFormulaItem

    with transacao(db):
        ins = db.get(Insumo, insumo_id)
        if ins is None:
            raise NaoEncontradoError("Item não encontrado.")
        if ins.codigo.upper() in ("ALC96", "PROP", "AGUA", "ESSPAD"):
            raise RegraNegocioError("Este item faz parte da base líquida estrutural e não pode ser excluído.")
        em_formula = db.execute(select(FormulaItem.id).where(FormulaItem.insumo_id == insumo_id).limit(1)).first()
        em_tpl = db.execute(select(TemplateFormulaItem.id).where(TemplateFormulaItem.insumo_id == insumo_id).limit(1)).first()
        if em_formula or em_tpl:
            raise RegraNegocioError("Este insumo está em uso em uma fórmula ou template. Remova-o de lá antes de excluir.")
        db.execute(delete(KitEmbalagemItem).where(KitEmbalagemItem.insumo_id == insumo_id))
        db.delete(ins)
        db.flush()


def mapa_formulas_ativas(db: Session) -> dict[str, Formula]:
    """Retorna {FRAGRANCIA_UPPER: Formula} com seus itens de químicos carregados."""
    rows = db.execute(
        select(Formula)
        .options(selectinload(Formula.itens))
        .where(Formula.ativa == 1)
        .order_by(Formula.versao.asc())
    ).scalars()
    return {f.fragrancia_nome.strip().upper(): f for f in rows}


def calcular_custo_liquido_formula(
    formula: Formula,
    volume_ml: float,
    ins_por_id: dict[int, Insumo],
    base_ins: dict[str, Insumo | None],
    *,
    essencia_por_mil_override: int | None = None,
) -> dict[str, Any]:
    """Calcula custo real do líquido (essência + base + químicos) escalado para `volume_ml`."""
    vol = max(0.0, float(volume_ml))
    fator = vol / max(1.0, float(formula.volume_base_ml or 50.0))
    ess_ml = float(formula.essencia_ml) * fator
    prop_ml = float(formula.propileno_ml) * fator
    agua_ml = float(formula.agua_ml) * fator
    enh_ml = sum(float(it.quantidade_ml) for it in formula.itens) * fator
    alc_ml = max(0.0, vol - (ess_ml + prop_ml + agua_ml + enh_ml))

    ins_alc = ins_por_id.get(formula.solvente_insumo_id) if formula.solvente_insumo_id else base_ins.get("solvente")
    ins_prop = ins_por_id.get(formula.propileno_insumo_id) if formula.propileno_insumo_id else base_ins.get("propileno")
    ins_agua = ins_por_id.get(formula.agua_insumo_id) if formula.agua_insumo_id else base_ins.get("agua")
    ins_ess = ins_por_id.get(formula.essencia_insumo_id) if formula.essencia_insumo_id else base_ins.get("essencia")

    ess_pm = (
        essencia_por_mil_override
        if essencia_por_mil_override is not None
        else (ins_ess.custo_por_mil_cent if ins_ess else 280000)
    )
    c_ess = custo_quantidade_cent(ess_pm, ess_ml)
    c_alc = custo_quantidade_cent(ins_alc.custo_por_mil_cent, alc_ml) if ins_alc else 0
    c_prop = custo_quantidade_cent(ins_prop.custo_por_mil_cent, prop_ml) if ins_prop else 0
    c_agua = custo_quantidade_cent(ins_agua.custo_por_mil_cent, agua_ml) if ins_agua else 0
    c_enh = 0
    for it in formula.itens:
        ins = ins_por_id.get(it.insumo_id)
        if not ins:
            continue
        qtd_base = float(it.quantidade_g) if ins.unidade_estoque == "G" else float(it.quantidade_ml)
        c_enh += custo_quantidade_cent(ins.custo_por_mil_cent, qtd_base * fator)
    c_base_outros = c_alc + c_prop + c_agua + c_enh
    return {
        "ess_ml": round(ess_ml, 3),
        "alc_ml": round(alc_ml, 3),
        "prop_ml": round(prop_ml, 3),
        "agua_ml": round(agua_ml, 3),
        "enh_ml": round(enh_ml, 3),
        "c_ess": c_ess,
        "c_alc": c_alc,
        "c_prop": c_prop,
        "c_agua": c_agua,
        "c_enh": c_enh,
        "c_base_outros": c_base_outros,
        "c_liquido": c_ess + c_base_outros,
        "ins_alc": ins_alc,
        "ins_prop": ins_prop,
        "ins_agua": ins_agua,
    }
