"""Helpers numéricos e de itens flat para a Engenharia de Custos."""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models_producao import Insumo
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


def atualizar_custo_flat_insumo(db: Session, insumo_id: int, valor_cent: int, por_quantidade: float = 1.0) -> Insumo:
    if por_quantidade <= 0:
        raise RegraNegocioError("Quantidade de referência deve ser maior que zero.")
    with transacao(db):
        ins = db.get(Insumo, insumo_id)
        if ins is None:
            raise NaoEncontradoError("Insumo não encontrado.")
        ins.custo_por_mil_cent = int(round((max(0, int(valor_cent)) / float(por_quantidade)) * 1000.0))
        ins.atualizado_em = agora()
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
    if por_quantidade <= 0:
        por_quantidade = 1.0
    pm = int(round((max(0, int(valor_cent)) / float(por_quantidade)) * 1000.0))
    with transacao(db):
        base_cod = slug_codigo(limpo, "ITEM", 16)
        cod, seq = base_cod, 2
        while db.execute(select(Insumo.id).where(func.upper(Insumo.codigo) == cod)).first():
            cod = f"{base_cod}_{seq}"
            seq += 1
        ins = Insumo(
            codigo=cod, nome=limpo, tipo=tp, subgrupo=sg, unidade_estoque=un,
            custo_por_mil_cent=pm, disponivel=1, ativo=1,
        )
        db.add(ins)
        db.flush()
        iid = ins.id
    db.expire_all()
    return db.get(Insumo, iid)  # type: ignore[return-value]
