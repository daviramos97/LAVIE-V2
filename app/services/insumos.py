"""Serviços de Insumos, Embalagens e Kits da bancada."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.enums import MotivoMovInsumo, SubgrupoInsumo, TipoInsumo, UnidadeInsumo
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models_producao import Insumo, KitEmbalagem, MovimentoInsumo
from app.services._custos_helpers import (
    custo_quantidade_cent,
    por_mil_para_reais,
    slug_codigo,
)
from app.util.datas import agora

__all__ = [
    "InsumoEntrada",
    "atualizar_insumo",
    "criar_insumo",
    "custo_quantidade_cent",
    "formatar_custo_unitario",
    "listar_insumos",
    "listar_kits",
    "listar_movimentos_insumo",
    "obter_insumo",
    "obter_insumo_por_codigo",
    "por_mil_para_reais",
    "reais_para_por_mil_cent",
    "registrar_movimento_insumo",
    "resolver_kit_padrao",
]


def reais_para_por_mil_cent(valor_reais: float) -> int:
    return max(0, int(round(float(valor_reais) * 100_000.0)))


def formatar_custo_unitario(custo_por_mil_cent: int, unidade: str) -> str:
    val = por_mil_para_reais(custo_por_mil_cent)
    if val >= 0.5:
        txt = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    else:
        txt = f"{val:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {txt}/{unidade.lower()}"


@dataclass
class InsumoEntrada:
    nome: str
    tipo: str
    codigo: str = ""
    subgrupo: str = "LIQUIDO"
    unidade_estoque: str = "ML"
    densidade_g_ml: float | None = None
    diluicao_pct: float | None = None
    gotas_por_ml: float | None = None
    custo_unitario_reais: float = 0.0
    estoque_minimo: float = 0.0
    fornecedor_id: int | None = None
    disponivel: int = 1
    observacoes: str | None = None


def _gerar_codigo_unico(db: Session, nome: str) -> str:
    base = slug_codigo(nome, "INS", 16)
    cod, seq = base, 2
    while obter_insumo_por_codigo(db, cod) is not None:
        cod = f"{base}_{seq}"
        seq += 1
    return cod


def listar_insumos(
    db: Session,
    q: str = "",
    tipo: str = "",
    subgrupo: str = "",
    apenas_ativos: bool = True,
) -> list[Insumo]:
    stmt = select(Insumo)
    if apenas_ativos:
        stmt = stmt.where(Insumo.ativo == 1)
    if tipo:
        stmt = stmt.where(Insumo.tipo == tipo.strip().upper())
    if subgrupo:
        stmt = stmt.where(Insumo.subgrupo == subgrupo.strip().upper())
    termo = (q or "").strip()
    if termo:
        like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(Insumo.codigo).like("%" + like + "%"),
                func.norm(Insumo.nome).like("%" + like + "%"),
                func.norm(func.coalesce(Insumo.observacoes, "")).like("%" + like + "%"),
            )
        )
    return list(db.execute(stmt.order_by(Insumo.tipo, Insumo.subgrupo, func.norm(Insumo.nome))).scalars())


def obter_insumo(db: Session, insumo_id: int) -> Insumo:
    ins = db.get(Insumo, insumo_id)
    if ins is None:
        raise NaoEncontradoError("Insumo não encontrado.")
    return ins


def obter_insumo_por_codigo(db: Session, codigo: str) -> Insumo | None:
    return db.execute(select(Insumo).where(func.lower(Insumo.codigo) == codigo.strip().lower())).scalar_one_or_none()


def _validar_insumo(dados: InsumoEntrada) -> None:
    if not (dados.nome or "").strip():
        raise RegraNegocioError("Informe o nome do insumo.", campo="nome")
    if dados.tipo not in {t.value for t in TipoInsumo}:
        raise RegraNegocioError("Tipo de insumo inválido.", campo="tipo")
    if dados.subgrupo not in {s.value for s in SubgrupoInsumo}:
        raise RegraNegocioError("Subgrupo inválido.", campo="subgrupo")
    if dados.unidade_estoque not in {u.value for u in UnidadeInsumo}:
        raise RegraNegocioError("Unidade de estoque inválida.", campo="unidade_estoque")
    if dados.gotas_por_ml is not None and dados.gotas_por_ml <= 0:
        raise RegraNegocioError("Gotas/ml deve ser maior que zero.", campo="gotas_por_ml")
    if dados.custo_unitario_reais < 0:
        raise RegraNegocioError("Custo não pode ser negativo.", campo="custo_unitario_reais")


def criar_insumo(db: Session, dados: InsumoEntrada) -> Insumo:
    _validar_insumo(dados)
    cod = (dados.codigo or "").strip().upper() or _gerar_codigo_unico(db, dados.nome)
    if obter_insumo_por_codigo(db, cod) is not None:
        raise RegraNegocioError(f"Já existe insumo com código {cod}.", campo="codigo")
    sub = dados.subgrupo if dados.tipo == "EMBALAGEM" else "LIQUIDO"
    novo_pm = reais_para_por_mil_cent(dados.custo_unitario_reais)
    from app.services.custos_matriz import registrar_historico_preco

    with transacao(db):
        ins = Insumo(
            codigo=cod,
            nome=dados.nome.strip(),
            tipo=dados.tipo,
            subgrupo=sub,
            unidade_estoque=dados.unidade_estoque,
            densidade_g_ml=float(dados.densidade_g_ml) if dados.densidade_g_ml else 1.0,
            diluicao_pct=float(dados.diluicao_pct) if dados.diluicao_pct else 100.0,
            gotas_por_ml=float(dados.gotas_por_ml) if dados.gotas_por_ml else 25.0,
            limite_seguro_pct=None,
            custo_por_mil_cent=novo_pm,
            estoque_minimo=max(0.0, float(dados.estoque_minimo)),
            fornecedor_id=dados.fornecedor_id,
            disponivel=1 if dados.disponivel else 0,
            observacoes=(dados.observacoes or "").strip() or None,
        )
        db.add(ins)
        db.flush()
        if novo_pm > 0:
            registrar_historico_preco(
                db, entidade_tipo="INSUMO", insumo_id=ins.id, referencia_nome=ins.nome,
                unidade=ins.unidade_estoque, custo_anterior_mil_cent=0,
                custo_novo_mil_cent=novo_pm, motivo="Cadastro inicial",
            )
            db.flush()
        iid = ins.id
    db.expire_all()
    return obter_insumo(db, iid)


def atualizar_insumo(db: Session, insumo_id: int, dados: InsumoEntrada) -> Insumo:
    _validar_insumo(dados)
    ins = obter_insumo(db, insumo_id)
    cod = (dados.codigo or "").strip().upper() or ins.codigo
    outro = obter_insumo_por_codigo(db, cod)
    if outro is not None and outro.id != insumo_id:
        raise RegraNegocioError(f"Código {cod} já está em uso por outro insumo.", campo="codigo")
    novo_pm = reais_para_por_mil_cent(dados.custo_unitario_reais)
    from app.services.custos_matriz import registrar_historico_preco

    with transacao(db):
        ant_pm = ins.custo_por_mil_cent
        ins.codigo = cod
        ins.nome = dados.nome.strip()
        ins.tipo = dados.tipo
        ins.subgrupo = dados.subgrupo if dados.tipo == "EMBALAGEM" else "LIQUIDO"
        ins.unidade_estoque = dados.unidade_estoque
        if dados.densidade_g_ml is not None and dados.densidade_g_ml > 0:
            ins.densidade_g_ml = float(dados.densidade_g_ml)
        if dados.diluicao_pct is not None and 0 < dados.diluicao_pct <= 100:
            ins.diluicao_pct = float(dados.diluicao_pct)
        if dados.gotas_por_ml is not None and dados.gotas_por_ml > 0:
            ins.gotas_por_ml = float(dados.gotas_por_ml)
        ins.custo_por_mil_cent = novo_pm
        ins.estoque_minimo = max(0.0, float(dados.estoque_minimo))
        ins.fornecedor_id = dados.fornecedor_id
        ins.disponivel = 1 if dados.disponivel else 0
        ins.observacoes = (dados.observacoes or "").strip() or None
        ins.atualizado_em = agora()
        if novo_pm != ant_pm:
            registrar_historico_preco(
                db, entidade_tipo="INSUMO", insumo_id=ins.id, referencia_nome=ins.nome,
                unidade=ins.unidade_estoque, custo_anterior_mil_cent=ant_pm,
                custo_novo_mil_cent=novo_pm, motivo="Edição de insumo",
            )
        db.flush()
    db.expire_all()
    return obter_insumo(db, insumo_id)


def registrar_movimento_insumo(
    db: Session,
    insumo_id: int,
    quantidade: float,
    motivo: str,
    observacao: str = "",
    custo_total_cent: int = 0,
) -> MovimentoInsumo:
    ins = obter_insumo(db, insumo_id)
    if abs(float(quantidade)) < 1e-6:
        raise RegraNegocioError("Informe uma quantidade diferente de zero.", campo="quantidade")
    if motivo not in {m.value for m in MotivoMovInsumo}:
        raise RegraNegocioError("Motivo inválido.", campo="motivo")
    with transacao(db):
        mov = MovimentoInsumo(
            insumo_id=ins.id,
            quantidade=round(float(quantidade), 4),
            motivo=motivo,
            custo_total_cent=max(0, int(custo_total_cent)),
            observacao=(observacao or "").strip() or None,
        )
        db.add(mov)
        db.flush()
        mid = mov.id
    db.expire_all()
    return db.get(MovimentoInsumo, mid)  # type: ignore[return-value]


def listar_movimentos_insumo(db: Session, insumo_id: int | None = None, limite: int = 40) -> list[dict[str, Any]]:
    stmt = select(MovimentoInsumo, Insumo.nome, Insumo.unidade_estoque).join(Insumo, Insumo.id == MovimentoInsumo.insumo_id)
    if insumo_id:
        stmt = stmt.where(MovimentoInsumo.insumo_id == insumo_id)
    rows = db.execute(stmt.order_by(MovimentoInsumo.criado_em.desc(), MovimentoInsumo.id.desc()).limit(limite)).all()
    return [{"mov": r[0], "insumo_nome": r[1], "unidade": r[2]} for r in rows]


def listar_kits(db: Session) -> list[dict[str, Any]]:
    kits = list(
        db.execute(
            select(KitEmbalagem)
            .options(selectinload(KitEmbalagem.itens))
            .where(KitEmbalagem.ativo == 1)
            .order_by(KitEmbalagem.volume_ml, KitEmbalagem.genero)
        ).scalars()
    )
    insumos_map = {i.id: i for i in db.execute(select(Insumo)).scalars()}
    resultado: list[dict[str, Any]] = []
    for k in kits:
        itens_fmt = []
        custo_total = 0
        for it in k.itens:
            ins = insumos_map.get(it.insumo_id)
            if not ins:
                continue
            c = custo_quantidade_cent(ins.custo_por_mil_cent, it.quantidade)
            custo_total += c
            itens_fmt.append({"item": it, "insumo": ins, "custo_cent": c})
        resultado.append({"kit": k, "itens": itens_fmt, "custo_total_cent": custo_total})
    return resultado


def resolver_kit_padrao(db: Session, volume_ml: float, genero: str | None) -> KitEmbalagem | None:
    gen = (genero or "MASCULINO").upper()
    if gen not in ("MASCULINO", "FEMININO"):
        gen = "MASCULINO"
    kits = list(db.execute(select(KitEmbalagem).options(selectinload(KitEmbalagem.itens)).where(KitEmbalagem.ativo == 1)).scalars())
    for k in kits:
        if abs(k.volume_ml - volume_ml) < 0.5 and k.genero == gen:
            return k
    for k in kits:
        if abs(k.volume_ml - volume_ml) < 0.5:
            return k
    return None
