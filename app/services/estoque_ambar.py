"""Serviços do Estoque compartilhado em ml no âmbar por fragrância."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import Produto
from app.models_producao import EstoqueAmbar, FormatoFrasco, MovimentoAmbar
from app.services._custos_helpers import extrair_fragrancia_e_volume, listar_insumos_ativos
from app.util.datas import agora
from app.util.texto import normalizar

_IGNORAR = ("ESTOJO", "NAO ESPECIFICADA", "NÃO ESPECIFICADA")
_MOTIVOS_VALIDOS = frozenset({"SALDO_INICIAL", "ENTRADA", "VENDA", "ESTORNO", "PRODUCAO", "AJUSTE"})
_MOTIVOS_EXCLUIVEIS_AMBAR = frozenset({"SALDO_INICIAL", "ENTRADA", "AJUSTE"})


def _eh_fragrancia_valida(nome_base: str) -> bool:
    u = (nome_base or "").strip().upper()
    return bool(u) and not any(t in u for t in _IGNORAR)


def _catalogo_meta_fragrancias(db: Session) -> dict[str, dict[str, str]]:
    prods = db.execute(select(Produto).where(Produto.ativo == 1).order_by(func.norm(Produto.nome))).scalars().all()
    meta: dict[str, dict[str, str]] = {}
    for p in prods:
        base, vol = extrair_fragrancia_e_volume(p.nome)
        chave = (base or "").strip().upper()
        if not _eh_fragrancia_valida(chave) or vol <= 0:
            continue
        ent = meta.setdefault(chave, {"colecao": "", "genero": "", "inspiracao": ""})
        if p.colecao and not ent["colecao"]:
            ent["colecao"] = p.colecao
        if p.genero and not ent["genero"]:
            ent["genero"] = p.genero
        if p.inspiracao and not ent["inspiracao"]:
            ent["inspiracao"] = p.inspiracao
    return meta


def garantir_ambares_catalogo(db: Session) -> int:
    """Garante 1 registro em estoques_ambar para cada fragrância ativa do catálogo."""
    meta = _catalogo_meta_fragrancias(db)
    existentes = {a.fragrancia_nome.upper() for a in db.execute(select(EstoqueAmbar)).scalars()}
    faltantes = sorted(set(meta) - existentes)
    if not faltantes:
        return 0
    mom = agora()
    with transacao(db):
        for nome in faltantes:
            db.add(EstoqueAmbar(fragrancia_nome=nome, saldo_ml=0.0, minimo_ml=50.0, atualizado_em=mom))
        db.flush()
    db.expire_all()
    return len(faltantes)


def mapa_custo_liquido_por_mil(db: Session) -> dict[str, int]:
    """Retorna custo do líquido pronto em centavos por 1.000 ml (usando fórmula ativa se existir)."""
    from app.models_producao import Insumo
    from app.services._custos_helpers import calcular_custo_liquido_formula, mapa_formulas_ativas
    from app.services.custos_config import mapa_custos_essencia
    from app.services.custos_producao import _custo_medio_enhancer_por_mil, _resolver_insumos_base, custo_quantidade_cent

    fmt = db.execute(select(FormatoFrasco).where(FormatoFrasco.ativo == 1).order_by(func.abs(FormatoFrasco.volume_ml - 50.0))).scalars().first()
    vol = float(fmt.volume_ml) if fmt else 50.0
    ess_ml = float(fmt.essencia_ml) if fmt else 10.0
    prop_ml = float(fmt.propileno_ml) if fmt else 1.0
    agua_ml = float(fmt.agua_ml) if fmt else 1.0
    enh_ml = float(fmt.enhancers_ml) if fmt else 1.0
    alc_ml = max(0.0, vol - (ess_ml + prop_ml + agua_ml + enh_ml))

    ins_todos = list(db.execute(select(Insumo)).scalars())
    ins_por_id = {i.id: i for i in ins_todos}
    base = _resolver_insumos_base(ins_todos)
    enh_pm = _custo_medio_enhancer_por_mil(ins_todos)
    ess_pad = base["essencia"].custo_por_mil_cent if base["essencia"] else 280000

    c_fixo = (
        (custo_quantidade_cent(base["solvente"].custo_por_mil_cent, alc_ml) if base["solvente"] else 0)
        + (custo_quantidade_cent(base["propileno"].custo_por_mil_cent, prop_ml) if base["propileno"] else 0)
        + (custo_quantidade_cent(base["agua"].custo_por_mil_cent, agua_ml) if base["agua"] else 0)
        + custo_quantidade_cent(enh_pm, enh_ml)
    )
    fator = 1000.0 / max(1.0, vol)
    padrao_pm = int(round((c_fixo + custo_quantidade_cent(ess_pad, ess_ml)) * fator))
    ess_map = mapa_custos_essencia(db)
    formulas_ativas = mapa_formulas_ativas(db)
    out = {"__PADRAO__": padrao_pm}
    for k in set(ess_map) | set(formulas_ativas):
        reg = ess_map.get(k)
        ess_pm = reg.custo_por_mil_cent if reg else None
        form = formulas_ativas.get(k)
        if form is not None:
            vol_f = float(form.volume_base_ml or vol)
            liq = calcular_custo_liquido_formula(form, vol_f, ins_por_id, base, essencia_por_mil_override=ess_pm)
            out[k.upper()] = int(round(liq["c_liquido"] * (1000.0 / max(1.0, vol_f))))
        elif reg is not None:
            c_liq = c_fixo + custo_quantidade_cent(reg.custo_por_mil_cent, ess_ml)
            out[k.upper()] = int(round(c_liq * fator))
    # Hidratante usa o próprio custo/ml cadastrado em Produto (não a fórmula de perfume)
    hids = db.execute(select(Produto).where(Produto.ativo == 1, func.upper(Produto.nome).like("%HIDRATANTE%"), Produto.custo_cent > 0)).scalars().all()
    if hids:
        taxas = []
        for h in hids:
            _, v_h = extrair_fragrancia_e_volume(h.nome)
            if v_h > 0:
                taxas.append((h.custo_cent / v_h) * 1000.0)
        if taxas:
            out["HIDRATANTE"] = int(round(sum(taxas) / len(taxas)))
    return out


def obter_ou_criar_ambar(db: Session, fragrancia_nome: str) -> EstoqueAmbar:
    nome = fragrancia_nome.strip().upper()
    amb = db.execute(select(EstoqueAmbar).where(func.norm(EstoqueAmbar.fragrancia_nome) == normalizar(nome))).scalar_one_or_none()
    if amb is None:
        amb = EstoqueAmbar(fragrancia_nome=nome, saldo_ml=0.0, minimo_ml=50.0, atualizado_em=agora())
        db.add(amb)
        db.flush()
    return amb


def movimentar_ambar(
    db: Session,
    fragrancia_nome: str,
    quantidade_ml: float,
    motivo: str,
    *,
    venda_id: int | None = None,
    lote_id: int | None = None,
    observacao: str = "",
    commit: bool = True,
) -> MovimentoAmbar | None:
    qtd = round(float(quantidade_ml), 2)
    if abs(qtd) < 0.005 or not _eh_fragrancia_valida(fragrancia_nome):
        return None
    mot = motivo.strip().upper()
    if mot not in _MOTIVOS_VALIDOS:
        raise RegraNegocioError("Motivo de movimentação de âmbar inválido.")

    def _inserir() -> MovimentoAmbar:
        amb = obter_ou_criar_ambar(db, fragrancia_nome)
        mov = MovimentoAmbar(
            ambar_id=amb.id,
            quantidade_ml=qtd,
            motivo=mot,
            venda_id=venda_id,
            lote_id=lote_id,
            observacao=(observacao or "").strip() or None,
        )
        amb.atualizado_em = agora()
        db.add(mov)
        db.flush()
        return mov

    if commit:
        with transacao(db):
            mov = _inserir()
            mid = mov.id
        db.expire_all()
        return db.get(MovimentoAmbar, mid)
    return _inserir()


def movimentar_ambar_por_produto(
    db: Session,
    produto_nome: str,
    quantidade_un: float,
    motivo: str,
    *,
    venda_id: int | None = None,
    observacao: str = "",
    commit: bool = False,
) -> MovimentoAmbar | None:
    base, vol = extrair_fragrancia_e_volume(produto_nome)
    if vol <= 0 or not _eh_fragrancia_valida(base):
        return None
    return movimentar_ambar(
        db, base, float(quantidade_un) * float(vol), motivo,
        venda_id=venda_id, observacao=observacao, commit=commit,
    )


def ambar_insuficiente_para_venda(db: Session, produto_nome: str, quantidade_un: float) -> bool:
    """Retorna True se o âmbar já estiver em uso (tem carga inicial/entrada) e faltar ml."""
    base, vol = extrair_fragrancia_e_volume(produto_nome)
    if vol <= 0 or not _eh_fragrancia_valida(base):
        return False
    amb = db.execute(select(EstoqueAmbar).where(func.norm(EstoqueAmbar.fragrancia_nome) == normalizar(base))).scalar_one_or_none()
    if amb is None:
        return False
    tem_carga = db.execute(
        select(MovimentoAmbar.id).where(
            MovimentoAmbar.ambar_id == amb.id,
            MovimentoAmbar.motivo.in_(("SALDO_INICIAL", "ENTRADA", "PRODUCAO")),
        ).limit(1)
    ).first()
    return bool(tem_carga) and (amb.saldo_ml + 0.01 < float(quantidade_un) * float(vol))


def definir_saldo_ambar(db: Session, ambar_id: int, novo_saldo_ml: float, motivo: str = "AJUSTE", observacao: str = "") -> EstoqueAmbar:
    amb = db.get(EstoqueAmbar, ambar_id)
    if amb is None:
        raise NaoEncontradoError("Âmbar não encontrado.")
    delta = round(float(novo_saldo_ml) - float(amb.saldo_ml), 2)
    if abs(delta) >= 0.01:
        movimentar_ambar(db, amb.fragrancia_nome, delta, motivo, observacao=observacao or "Ajuste de saldo")
    db.expire_all()
    return db.get(EstoqueAmbar, ambar_id)  # type: ignore[return-value]


def atualizar_minimo_ambar(db: Session, ambar_id: int, minimo_ml: float) -> EstoqueAmbar:
    with transacao(db):
        amb = db.get(EstoqueAmbar, ambar_id)
        if amb is None:
            raise NaoEncontradoError("Âmbar não encontrado.")
        amb.minimo_ml = max(0.0, round(float(minimo_ml), 2))
        amb.atualizado_em = agora()
        db.flush()
    db.expire_all()
    return db.get(EstoqueAmbar, ambar_id)  # type: ignore[return-value]


def listar_ambares(db: Session, *, q: str = "", filtro: str = "TODOS", colecao: str = "") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    garantir_ambares_catalogo(db)
    meta = _catalogo_meta_fragrancias(db)
    ambares = db.execute(select(EstoqueAmbar).order_by(EstoqueAmbar.fragrancia_nome)).scalars().all()
    custos_pm = mapa_custo_liquido_por_mil(db)
    padrao_pm = custos_pm["__PADRAO__"]
    norm_q = normalizar(q)
    col_f = (colecao or "").strip().upper()
    flt = (filtro or "TODOS").strip().upper()

    total_ml = 0.0
    abaixo = 0
    zerados = 0
    com_saldo = 0
    linhas: list[dict[str, Any]] = []
    for a in ambares:
        k = a.fragrancia_nome.upper()
        if k not in meta and abs(a.saldo_ml) < 0.01:
            continue
        m = meta.get(k, {"colecao": "", "genero": "", "inspiracao": ""})
        saldo = round(float(a.saldo_ml), 2)
        if saldo > 0:
            total_ml += saldo
            com_saldo += 1
        if saldo <= 0:
            zerados += 1
        if a.minimo_ml > 0 and saldo <= a.minimo_ml:
            abaixo += 1

        if norm_q and norm_q not in normalizar(f"{a.fragrancia_nome} {m['inspiracao']} {m['colecao']}"):
            continue
        if col_f and (m["colecao"] or "").upper() != col_f:
            continue
        if flt == "COM_SALDO" and saldo <= 0:
            continue
        if flt == "BAIXO" and not (a.minimo_ml > 0 and saldo <= a.minimo_ml):
            continue
        if flt == "ZERADOS" and saldo > 0:
            continue

        c_pm = custos_pm.get(k, padrao_pm)
        val_c = int(round((max(0.0, saldo) * c_pm) / 1000.0))
        linhas.append({
            "ambar": a,
            "colecao": m["colecao"],
            "genero": m["genero"],
            "inspiracao": m["inspiracao"],
            "custo_ml_pm": c_pm,
            "valor_cent": val_c,
        })

    resumo = {
        "total_fragrancias": com_saldo + zerados,
        "total_ml": round(total_ml, 1),
        "com_saldo": com_saldo,
        "abaixo_minimo": abaixo,
        "zerados": zerados,
    }
    return linhas, resumo


def mapa_saldos_ambar(db: Session) -> dict[str, tuple[float, float]]:
    """Retorna {fragrancia_normalizada: (saldo_ml, minimo_ml)} em 1 query leve."""
    return {
        normalizar(a.fragrancia_nome): (round(float(a.saldo_ml), 2), round(float(a.minimo_ml), 2))
        for a in db.execute(select(EstoqueAmbar.fragrancia_nome, EstoqueAmbar.saldo_ml, EstoqueAmbar.minimo_ml)).all()
    }


def info_ambar_produto(nome_produto: str, mapa: dict[str, tuple[float, float]]) -> tuple[str, float, float, float]:
    """Retorna (fragrancia_base, volume_ml, saldo_ml, minimo_ml) para um produto."""
    base, vol = extrair_fragrancia_e_volume(nome_produto)
    chave = (base or "").strip().upper()
    if not chave or vol <= 0 or not _eh_fragrancia_valida(chave):
        return "", 0.0, 0.0, 0.0
    saldo, minimo = mapa.get(normalizar(chave), (0.0, 50.0))
    return chave, float(vol), saldo, minimo


def resumo_ambar(db: Session) -> dict[str, Any]:
    """Resumo rápido em 1 consulta SQL (evita custo pesado em toda abertura do Dashboard)."""
    from sqlalchemy import case

    row = db.execute(
        select(
            func.count(EstoqueAmbar.id),
            func.coalesce(func.sum(case((EstoqueAmbar.saldo_ml > 0, EstoqueAmbar.saldo_ml), else_=0.0)), 0.0),
            func.coalesce(func.sum(case((EstoqueAmbar.saldo_ml > 0, 1), else_=0)), 0),
            func.coalesce(func.sum(case(((EstoqueAmbar.minimo_ml > 0) & (EstoqueAmbar.saldo_ml <= EstoqueAmbar.minimo_ml), 1), else_=0)), 0),
            func.coalesce(func.sum(case((EstoqueAmbar.saldo_ml <= 0, 1), else_=0)), 0),
        )
    ).one()
    return {
        "total_fragrancias": int(row[0] or 0),
        "total_ml": round(float(row[1] or 0.0), 1),
        "com_saldo": int(row[2] or 0),
        "abaixo_minimo": int(row[3] or 0),
        "zerados": int(row[4] or 0),
    }


def atualizar_minimo_lote(db: Session, minimo_ml: float, *, colecao: str = "") -> int:
    """Atualiza minimo_ml em lote para todos os itens ou filtrando por coleção."""
    garantir_ambares_catalogo(db)
    val = max(0.0, round(float(minimo_ml), 2))
    col_f = (colecao or "").strip().upper()
    meta = _catalogo_meta_fragrancias(db) if col_f else None
    mom = agora()
    atualizados = 0
    with transacao(db):
        for amb in db.execute(select(EstoqueAmbar)).scalars():
            if meta is not None:
                m = meta.get(amb.fragrancia_nome.upper())
                if not m or (m["colecao"] or "").upper() != col_f:
                    continue
            amb.minimo_ml = val
            amb.atualizado_em = mom
            atualizados += 1
        db.flush()
    db.expire_all()
    return atualizados


def listar_movimentos_ambar(db: Session, limite: int = 40) -> list[dict[str, Any]]:
    from app.models import Venda

    rows = db.execute(
        select(MovimentoAmbar, EstoqueAmbar.fragrancia_nome, Venda.numero)
        .join(EstoqueAmbar, EstoqueAmbar.id == MovimentoAmbar.ambar_id)
        .outerjoin(Venda, Venda.id == MovimentoAmbar.venda_id)
        .order_by(MovimentoAmbar.criado_em.desc(), MovimentoAmbar.id.desc())
        .limit(limite)
    ).all()
    return [
        {
            "mov": r[0],
            "nome": r[1],
            "venda_numero": r[2],
            "pode_excluir": r[0].motivo in _MOTIVOS_EXCLUIVEIS_AMBAR,
        }
        for r in rows
    ]


def excluir_movimento_ambar(db: Session, movimento_id: int) -> None:
    mov = db.get(MovimentoAmbar, movimento_id)
    if mov is None:
        raise NaoEncontradoError("Movimento de estoque não encontrado.")
    if mov.motivo not in _MOTIVOS_EXCLUIVEIS_AMBAR:
        raise RegraNegocioError("Somente entradas manuais, ajustes e saldos iniciais podem ser excluídos.")
    with transacao(db):
        db.delete(mov)
    db.expire_all()
