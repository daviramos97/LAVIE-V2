"""CRUD de configurações dinâmicas da Produção V2: Formatos, Canais, Kits e Custo de Essência."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models_producao import (
    CanalVendaCusto,
    FormatoFrasco,
    FragranciaCustoEssencia,
    Insumo,
    KitEmbalagem,
    KitEmbalagemItem,
)
from app.services._custos_helpers import (
    atualizar_custo_flat_insumo,
    criar_insumo_flat,
    custo_quantidade_cent,
    extrair_fragrancia_e_volume,
    listar_insumos_ativos,
    obter_insumo_por_codigo,
    por_mil_para_reais,
    slug_codigo as _slug,
)
from app.util.datas import agora


@dataclass
class FormatoEntrada:
    nome: str
    volume_ml: float
    preco_venda_cent: int
    essencia_ml: float | None = None
    propileno_ml: float | None = None
    agua_ml: float | None = None
    enhancers_ml: float | None = None
    kit_masculino_id: int | None = None
    kit_feminino_id: int | None = None
    ordem: int = 10
    ativo: bool = True
    criar_kits_automaticos: bool = False
    clonar_de_kit_id: int | None = None


@dataclass
class CanalEntrada:
    nome: str
    taxa_pct: float = 0.0
    comissao_pct: float = 0.0
    taxa_fixa_cent: int = 0
    cor: str = "#647781"
    ordem: int = 10
    ativo: bool = True


# ==================== FORMATOS DE FRASCO ====================

def listar_formatos(db: Session, *, apenas_ativos: bool = True) -> list[FormatoFrasco]:
    stmt = select(FormatoFrasco)
    if apenas_ativos:
        stmt = stmt.where(FormatoFrasco.ativo == 1)
    stmt = stmt.order_by(FormatoFrasco.ordem, FormatoFrasco.volume_ml, FormatoFrasco.id)
    return list(db.execute(stmt).scalars())


def obter_formato(db: Session, formato_id: int) -> FormatoFrasco:
    fmt = db.get(FormatoFrasco, formato_id)
    if fmt is None:
        raise NaoEncontradoError("Formato de frasco não encontrado.")
    return fmt


def _criar_kit_para_formato(
    db: Session, volume_ml: float, genero: str, preco_cent: int, clonar_de_id: int | None
) -> KitEmbalagem:
    suf = "M" if genero == "MASCULINO" else "F"
    base_cod = f"KIT_{int(round(volume_ml))}_{suf}"
    cod = base_cod
    seq = 2
    while db.execute(select(KitEmbalagem.id).where(KitEmbalagem.codigo == cod)).first():
        cod = f"{base_cod}_{seq}"
        seq += 1
    kit = KitEmbalagem(
        codigo=cod,
        nome=f"Kit {volume_ml:g}ml {'Masculino' if suf == 'M' else 'Feminino'}",
        volume_ml=volume_ml,
        genero=genero,
        preco_venda_ref_cent=preco_cent,
        ativo=1,
    )
    db.add(kit)
    db.flush()
    if clonar_de_id:
        origem = db.execute(
            select(KitEmbalagem).options(selectinload(KitEmbalagem.itens)).where(KitEmbalagem.id == clonar_de_id)
        ).scalar_one_or_none()
        if origem:
            for it in origem.itens:
                db.add(KitEmbalagemItem(kit_id=kit.id, insumo_id=it.insumo_id, quantidade=it.quantidade, ordem=it.ordem))
            db.flush()
    return kit


def salvar_formato(db: Session, dados: FormatoEntrada, formato_id: int | None = None) -> FormatoFrasco:
    nome = (dados.nome or "").strip()
    if not nome:
        raise RegraNegocioError("Informe o nome do tamanho (ex.: 100 ml).", campo="nome")
    vol = float(dados.volume_ml)
    if vol <= 0:
        raise RegraNegocioError("Volume deve ser maior que zero.", campo="volume_ml")
    fator = vol / 50.0
    ess = round(vol * 0.2, 3) if dados.essencia_ml is None else max(0.0, float(dados.essencia_ml))
    prop = round(1.0 * fator, 3) if dados.propileno_ml is None else max(0.0, float(dados.propileno_ml))
    agua = round(1.0 * fator, 3) if dados.agua_ml is None else max(0.0, float(dados.agua_ml))
    enh = round(1.0 * fator, 3) if dados.enhancers_ml is None else max(0.0, float(dados.enhancers_ml))
    if ess + prop + agua + enh >= vol:
        raise RegraNegocioError("A soma de essência, aditivos e químicos deve ser menor que o volume do frasco.")
    preco = max(0, int(dados.preco_venda_cent))

    with transacao(db):
        kit_m_id = dados.kit_masculino_id
        kit_f_id = dados.kit_feminino_id
        if formato_id is None and dados.criar_kits_automaticos:
            if not kit_m_id:
                kit_m_id = _criar_kit_para_formato(db, vol, "MASCULINO", preco, dados.clonar_de_kit_id).id
            if not kit_f_id:
                kit_f_id = _criar_kit_para_formato(db, vol, "FEMININO", preco, dados.clonar_de_kit_id).id

        if formato_id is None:
            base_cod = _slug(f"{vol:g}ML", "FMT")
            cod = base_cod
            seq = 2
            while db.execute(select(FormatoFrasco.id).where(FormatoFrasco.codigo == cod)).first():
                cod = f"{base_cod}_{seq}"
                seq += 1
            fmt = FormatoFrasco(
                codigo=cod, nome=nome, volume_ml=vol, essencia_ml=ess, propileno_ml=prop,
                agua_ml=agua, enhancers_ml=enh, preco_venda_cent=preco,
                kit_masculino_id=kit_m_id, kit_feminino_id=kit_f_id,
                ordem=int(dados.ordem), ativo=1 if dados.ativo else 0,
            )
            db.add(fmt)
            db.flush()
        else:
            fmt = obter_formato(db, formato_id)
            fmt.nome = nome
            fmt.volume_ml = vol
            fmt.essencia_ml = ess
            fmt.propileno_ml = prop
            fmt.agua_ml = agua
            fmt.enhancers_ml = enh
            fmt.preco_venda_cent = preco
            fmt.kit_masculino_id = kit_m_id
            fmt.kit_feminino_id = kit_f_id
            fmt.ordem = int(dados.ordem)
            fmt.ativo = 1 if dados.ativo else 0
            db.flush()
        fid = fmt.id
    db.expire_all()
    return obter_formato(db, fid)


def alternar_ativo_formato(db: Session, formato_id: int) -> FormatoFrasco:
    with transacao(db):
        fmt = obter_formato(db, formato_id)
        fmt.ativo = 0 if fmt.ativo else 1
        db.flush()
    db.expire_all()
    return obter_formato(db, formato_id)


def excluir_formato(db: Session, formato_id: int) -> None:
    with transacao(db):
        fmt = obter_formato(db, formato_id)
        db.delete(fmt)
        db.flush()


# ==================== KITS DE EMBALAGEM ====================

def listar_kits_ativos(db: Session) -> list[KitEmbalagem]:
    return list(
        db.execute(
            select(KitEmbalagem)
            .options(selectinload(KitEmbalagem.itens))
            .where(KitEmbalagem.ativo == 1)
            .order_by(KitEmbalagem.volume_ml, KitEmbalagem.genero, KitEmbalagem.nome)
        ).scalars()
    )


def salvar_itens_kit(db: Session, kit_id: int, itens: list[dict[str, Any]]) -> KitEmbalagem:
    with transacao(db):
        kit = db.execute(
            select(KitEmbalagem).options(selectinload(KitEmbalagem.itens)).where(KitEmbalagem.id == kit_id)
        ).scalar_one_or_none()
        if kit is None:
            raise NaoEncontradoError("Kit de embalagem não encontrado.")
        for antigo in list(kit.itens):
            db.delete(antigo)
        db.flush()
        ordem = 10
        for row in itens:
            iid = int(row.get("insumo_id") or 0)
            qtd = float(row.get("quantidade") or 0)
            if iid > 0 and qtd > 0:
                if db.get(Insumo, iid) is None:
                    continue
                db.add(KitEmbalagemItem(kit_id=kit.id, insumo_id=iid, quantidade=round(qtd, 3), ordem=ordem))
                ordem += 10
        db.flush()
    db.expire_all()
    return db.execute(
        select(KitEmbalagem).options(selectinload(KitEmbalagem.itens)).where(KitEmbalagem.id == kit_id)
    ).scalar_one()


# ==================== CANAIS DE VENDA ====================

def listar_canais(db: Session, *, apenas_ativos: bool = True) -> list[CanalVendaCusto]:
    stmt = select(CanalVendaCusto)
    if apenas_ativos:
        stmt = stmt.where(CanalVendaCusto.ativo == 1)
    stmt = stmt.order_by(CanalVendaCusto.ordem, CanalVendaCusto.id)
    return list(db.execute(stmt).scalars())


def salvar_canal(db: Session, dados: CanalEntrada, canal_id: int | None = None) -> CanalVendaCusto:
    nome = (dados.nome or "").strip()
    if not nome:
        raise RegraNegocioError("Informe o nome do canal de venda.", campo="nome")
    taxa = max(0.0, min(99.9, float(dados.taxa_pct)))
    com = max(0.0, min(99.9, float(dados.comissao_pct)))
    if taxa + com >= 100.0:
        raise RegraNegocioError("A soma de taxa + comissão deve ser menor que 100%.")
    cor = (dados.cor or "#647781").strip()
    if not re.match(r"^#[0-9A-Fa-f]{6}$", cor):
        cor = "#647781"
    with transacao(db):
        if canal_id is None:
            base_cod = _slug(nome, "CANAL")
            cod = base_cod
            seq = 2
            while db.execute(select(CanalVendaCusto.id).where(CanalVendaCusto.codigo == cod)).first():
                cod = f"{base_cod}_{seq}"
                seq += 1
            canal = CanalVendaCusto(
                codigo=cod, nome=nome, taxa_pct=round(taxa, 2), comissao_pct=round(com, 2),
                taxa_fixa_cent=max(0, int(dados.taxa_fixa_cent)), cor=cor,
                ordem=int(dados.ordem), ativo=1 if dados.ativo else 0,
            )
            db.add(canal)
            db.flush()
        else:
            canal = db.get(CanalVendaCusto, canal_id)
            if canal is None:
                raise NaoEncontradoError("Canal de venda não encontrado.")
            canal.nome = nome
            canal.taxa_pct = round(taxa, 2)
            canal.comissao_pct = round(com, 2)
            canal.taxa_fixa_cent = max(0, int(dados.taxa_fixa_cent))
            canal.cor = cor
            canal.ordem = int(dados.ordem)
            canal.ativo = 1 if dados.ativo else 0
            db.flush()
        cid = canal.id
    db.expire_all()
    return db.get(CanalVendaCusto, cid)  # type: ignore[return-value]


def excluir_canal(db: Session, canal_id: int) -> None:
    with transacao(db):
        canal = db.get(CanalVendaCusto, canal_id)
        if canal is None:
            raise NaoEncontradoError("Canal de venda não encontrado.")
        db.delete(canal)
        db.flush()


# ==================== CUSTO VARIÁVEL DE ESSÊNCIA POR FRAGRÂNCIA ====================

def mapa_custos_essencia(db: Session) -> dict[str, FragranciaCustoEssencia]:
    rows = db.execute(select(FragranciaCustoEssencia)).scalars()
    return {r.fragrancia_nome.strip().upper(): r for r in rows}


def obter_custo_essencia_por_mil(db: Session, fragrancia_nome: str | None) -> tuple[int, bool]:
    """Retorna (custo_por_mil_cent, eh_personalizado) para a fragrância informada."""
    if fragrancia_nome:
        chave = fragrancia_nome.strip().upper()
        reg = db.execute(
            select(FragranciaCustoEssencia).where(func.upper(FragranciaCustoEssencia.fragrancia_nome) == chave)
        ).scalar_one_or_none()
        if reg is not None:
            return int(reg.custo_por_mil_cent), True
    pad = obter_insumo_por_codigo(db, "ESSPAD")
    return (int(pad.custo_por_mil_cent) if pad else 280000), False


def salvar_custo_essencia_fragrancia(
    db: Session,
    fragrancia_nome: str,
    valor_ref_cent: int,
    modo_entrada: str = "10ML",
    volume_ref_ml: float | None = None,
    observacao: str | None = None,
) -> FragranciaCustoEssencia:
    nome = (fragrancia_nome or "").strip().upper()
    if not nome:
        raise RegraNegocioError("Nome da fragrância é obrigatório.")
    modo = (modo_entrada or "10ML").strip().upper()
    if modo not in ("ML", "10ML", "100ML", "FRASCO"):
        raise RegraNegocioError("Modo de entrada inválido.")
    vol_map = {"ML": 1.0, "10ML": 10.0, "100ML": 100.0}
    vol = vol_map.get(modo, float(volume_ref_ml or 0))
    if vol <= 0:
        raise RegraNegocioError("Volume de referência deve ser maior que zero.")
    val = max(0, int(valor_ref_cent))
    custo_por_mil = int(round((val / vol) * 1000.0))

    from app.services.custos_matriz import registrar_historico_preco

    with transacao(db):
        reg = db.execute(
            select(FragranciaCustoEssencia).where(func.upper(FragranciaCustoEssencia.fragrancia_nome) == nome)
        ).scalar_one_or_none()
        anterior = int(reg.custo_por_mil_cent) if reg is not None else 0
        if reg is None:
            reg = FragranciaCustoEssencia(
                fragrancia_nome=nome, custo_por_mil_cent=custo_por_mil,
                modo_entrada=modo, valor_ref_cent=val, volume_ref_ml=round(vol, 3),
                observacao=(observacao or "").strip() or None, atualizado_em=agora(),
            )
            db.add(reg)
        else:
            reg.custo_por_mil_cent = custo_por_mil
            reg.modo_entrada = modo
            reg.valor_ref_cent = val
            reg.volume_ref_ml = round(vol, 3)
            reg.observacao = (observacao or "").strip() or None
            reg.atualizado_em = agora()
        registrar_historico_preco(
            db, entidade_tipo="ESSENCIA", referencia_nome=f"Essência {nome}",
            unidade="ML", custo_anterior_mil_cent=anterior, custo_novo_mil_cent=custo_por_mil,
            motivo=observacao,
        )
        db.flush()
        rid = reg.id
    db.expire_all()
    return db.get(FragranciaCustoEssencia, rid)  # type: ignore[return-value]


def remover_custo_essencia_fragrancia(db: Session, fragrancia_nome: str) -> None:
    nome = (fragrancia_nome or "").strip().upper()
    with transacao(db):
        reg = db.execute(
            select(FragranciaCustoEssencia).where(func.upper(FragranciaCustoEssencia.fragrancia_nome) == nome)
        ).scalar_one_or_none()
        if reg is not None:
            db.delete(reg)
            db.flush()
