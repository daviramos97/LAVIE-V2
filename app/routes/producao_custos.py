"""Rotas da Engenharia de Custos V2 — 100% dinâmica (Formatos, Rentabilidade, Canais & Custos Flat)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.routes._producao_custos_matriz import matriz_router
from app.services.custos_config import (
    CanalEntrada,
    FormatoEntrada,
    alternar_ativo_formato,
    atualizar_custo_flat_insumo,
    criar_insumo_flat,
    excluir_canal,
    excluir_formato,
    listar_canais,
    listar_insumos_ativos,
    listar_kits_ativos,
    mapa_custos_essencia,
    obter_custo_essencia_por_mil,
    obter_formato,
    por_mil_para_reais,
    remover_custo_essencia_fragrancia,
    salvar_canal,
    salvar_custo_essencia_fragrancia,
    salvar_formato,
    salvar_itens_kit,
)
from app.services.custos_matriz import (
    comparar_snapshots,
    listar_historico_precos,
    listar_snapshots,
    montar_matriz_bom,
)
from app.services.custos_producao import (
    calcular_painel_formatos,
    calcular_rentabilidade_fragrancias,
    sincronizar_custos_produtos,
)
from app.util.dinheiro import para_centavos
from app.web import adicionar_hx_trigger, fechar_modal, fechar_offcanvas, render, toast

router = APIRouter(prefix="/producao/custos", tags=["producao-custos"])
router.include_router(matriz_router)


def _f(raw: str | None, default: float = 0.0) -> float:
    txt = (raw or "").strip()
    if not txt:
        return default
    if "," in txt:
        txt = txt.replace(".", "").replace(",", ".")
    try:
        return float(txt)
    except ValueError:
        return default


def _opt_int(raw: str | None) -> int | None:
    txt = (raw or "").strip()
    if not txt:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


def _opt_float(raw: str | None) -> float | None:
    txt = (raw or "").strip()
    if not txt:
        return None
    return _f(txt)


def _recarregar(msg: str, tipo: str = "sucesso") -> Response:
    resp = Response(status_code=200)
    resp.headers["HX-Refresh"] = "true"
    return toast(resp, msg, tipo=tipo)


@router.get("")
def pagina_custos(
    request: Request,
    aba: str = Query(default="formatos"),
    genero: str = Query(default="MASCULINO"),
    canal_id: str = Query(default=""),
    formato_id: str = Query(default=""),
    q: str = Query(default=""),
    colecao: str = Query(default=""),
    ordenar: str = Query(default="nome"),
    incluir_inativos: str = Query(default=""),
    snap_a: str = Query(default=""),
    snap_b: str = Query(default=""),
    tipo_hist: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    aba_norm = "matriz" if aba == "config" else aba
    aba_ativa = aba_norm if aba_norm in ("formatos", "matriz", "fragrancias", "historico", "canais") else "formatos"
    ctx: dict[str, Any] = {
        "titulo_pagina": "Engenharia de Custos",
        "aba": aba_ativa,
        "genero": genero.upper(),
        "incluir_inativos": incluir_inativos == "1",
    }
    if aba_ativa == "formatos":
        ctx["painel"] = calcular_painel_formatos(
            db, genero=genero, canal_id=_opt_int(canal_id), incluir_inativos=(incluir_inativos == "1")
        )
        parcial = "producao/_custos_aba_formatos.html"
    elif aba_ativa == "matriz":
        ctx["matriz"] = montar_matriz_bom(db, genero=genero, q=q)
        ctx["q"] = q
        parcial = "producao/_custos_aba_matriz.html"
    elif aba_ativa == "fragrancias":
        ctx["rent"] = calcular_rentabilidade_fragrancias(
            db, formato_id=_opt_int(formato_id), canal_id=_opt_int(canal_id),
            q=q, colecao=colecao, ordenar=ordenar,
        )
        ctx["q"] = q
        ctx["colecao"] = colecao
        ctx["ordenar"] = ordenar
        parcial = "producao/_custos_aba_fragrancias.html"
    elif aba_ativa == "historico":
        snaps = listar_snapshots(db)
        ids_ok = {s.id for s in snaps}
        sa_raw, sb_raw = _opt_int(snap_a), _opt_int(snap_b)
        sa_id = sa_raw if sa_raw in ids_ok else (snaps[0].id if snaps else None)
        sb_id = sb_raw if sb_raw in ids_ok else None
        ctx["snapshots"] = snaps
        ctx["snap_a_id"] = sa_id
        ctx["snap_b_id"] = sb_id
        ctx["comparacao"] = comparar_snapshots(db, sa_id, sb_id) if sa_id else None
        ctx["historico"] = listar_historico_precos(db, entidade_tipo=tipo_hist.upper(), limite=120)
        ctx["tipo_hist"] = tipo_hist.upper()
        parcial = "producao/_custos_aba_historico.html"
    else:
        ctx["canais_todos"] = listar_canais(db, apenas_ativos=False)
        parcial = "producao/_custos_aba_canais.html"

    return render(request, "producao/custos.html", ctx, parcial=parcial)


# ==================== FORMATOS ====================

@router.get("/formato/form")
def form_formato(
    request: Request,
    formato_id: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    fid = _opt_int(formato_id)
    fmt = obter_formato(db, fid) if fid else None
    kits = listar_kits_ativos(db)
    return render(request, "producao/_modal_formato_form.html", {"fmt": fmt, "kits": kits})


@router.post("/formato")
def salvar_formato_route(
    formato_id: str = Form(default=""),
    nome: str = Form(...),
    volume_ml: str = Form(...),
    preco_venda: str = Form(default="0"),
    essencia_ml: str = Form(default=""),
    propileno_ml: str = Form(default=""),
    agua_ml: str = Form(default=""),
    enhancers_ml: str = Form(default=""),
    kit_masculino_id: str = Form(default=""),
    kit_feminino_id: str = Form(default=""),
    criar_kits_automaticos: str = Form(default=""),
    clonar_de_kit_id: str = Form(default=""),
    ordem: str = Form(default="10"),
    db: Session = Depends(get_db),
) -> Response:
    fid = _opt_int(formato_id)
    fmt = salvar_formato(
        db,
        FormatoEntrada(
            nome=nome,
            volume_ml=_f(volume_ml, 50.0),
            preco_venda_cent=para_centavos(preco_venda),
            essencia_ml=_opt_float(essencia_ml),
            propileno_ml=_opt_float(propileno_ml),
            agua_ml=_opt_float(agua_ml),
            enhancers_ml=_opt_float(enhancers_ml),
            kit_masculino_id=_opt_int(kit_masculino_id),
            kit_feminino_id=_opt_int(kit_feminino_id),
            criar_kits_automaticos=bool(criar_kits_automaticos),
            clonar_de_kit_id=_opt_int(clonar_de_kit_id),
            ordem=_opt_int(ordem) or 10,
        ),
        formato_id=fid,
    )
    resp = fechar_modal(mensagem=f"Tamanho '{fmt.nome}' salvo!")
    resp.headers["HX-Refresh"] = "true"
    return resp


@router.post("/formato/{formato_id}/alternar")
def alternar_formato_route(formato_id: int, db: Session = Depends(get_db)) -> Response:
    fmt = alternar_ativo_formato(db, formato_id)
    estado = "ativado" if fmt.ativo else "arquivado"
    return _recarregar(f"Tamanho '{fmt.nome}' {estado}.")


@router.post("/formato/{formato_id}/excluir")
def excluir_formato_route(formato_id: int, db: Session = Depends(get_db)) -> Response:
    excluir_formato(db, formato_id)
    return _recarregar("Tamanho excluído.")


@router.get("/formato/{formato_id}/composicao")
def composicao_formato(
    formato_id: int,
    request: Request,
    genero: str = Query(default="MASCULINO"),
    db: Session = Depends(get_db),
) -> Response:
    painel = calcular_painel_formatos(db, genero=genero, incluir_inativos=True)
    card = next((c for c in painel["cards"] if c["formato"].id == formato_id), None)
    if card is None:
        raise RegraNegocioError("Formato não encontrado.")
    embs = listar_insumos_ativos(db, tipo="EMBALAGEM")
    embs_json = json.dumps(
        [
            {"id": i.id, "codigo": i.codigo, "nome": i.nome, "unidade": i.unidade_estoque, "custo_reais": por_mil_para_reais(i.custo_por_mil_cent)}
            for i in embs
        ],
        ensure_ascii=False,
    )
    itens_kit_json = json.dumps(card["comp"]["itens_kit"], ensure_ascii=False)
    return render(
        request,
        "producao/_offcanvas_formato_comp.html",
        {
            "card": card,
            "genero": genero.upper(),
            "embalagens_json": embs_json,
            "itens_kit_json": itens_kit_json,
            "embalagens": embs,
        },
    )


@router.post("/kit/{kit_id}/itens")
def salvar_kit_route(
    kit_id: int,
    itens_json: str = Form(default="[]"),
    db: Session = Depends(get_db),
) -> Response:
    try:
        itens = json.loads(itens_json or "[]")
    except json.JSONDecodeError as exc:
        raise RegraNegocioError("Lista de itens do kit inválida.") from exc
    salvar_itens_kit(db, kit_id, itens)
    resp = fechar_offcanvas(mensagem="Composição do kit atualizada!")
    resp.headers["HX-Refresh"] = "true"
    return resp


# ==================== CANAIS ====================

@router.post("/canal")
def salvar_canal_route(
    canal_id: str = Form(default=""),
    nome: str = Form(...),
    taxa_pct: str = Form(default="0"),
    comissao_pct: str = Form(default="0"),
    taxa_fixa: str = Form(default="0"),
    cor: str = Form(default="#647781"),
    ordem: str = Form(default="10"),
    db: Session = Depends(get_db),
) -> Response:
    c = salvar_canal(
        db,
        CanalEntrada(
            nome=nome,
            taxa_pct=_f(taxa_pct, 0.0),
            comissao_pct=_f(comissao_pct, 0.0),
            taxa_fixa_cent=para_centavos(taxa_fixa),
            cor=cor,
            ordem=_opt_int(ordem) or 10,
        ),
        canal_id=_opt_int(canal_id),
    )
    return _recarregar(f"Canal '{c.nome}' salvo!")


@router.post("/canal/{canal_id}/excluir")
def excluir_canal_route(canal_id: int, db: Session = Depends(get_db)) -> Response:
    excluir_canal(db, canal_id)
    return _recarregar("Canal removido.")


# ==================== ESSÊNCIA POR FRAGRÂNCIA ====================

@router.get("/essencia/form")
def form_essencia_custo(
    request: Request,
    fragrancia: str = Query(...),
    db: Session = Depends(get_db),
) -> Response:
    nome = fragrancia.strip().upper()
    reg = mapa_custos_essencia(db).get(nome)
    pm_pad, _ = obter_custo_essencia_por_mil(db, None)
    return render(
        request,
        "producao/_modal_essencia_custo.html",
        {
            "fragrancia": nome,
            "reg": reg,
            "padrao_10ml_cent": int(round(pm_pad / 100.0)),
        },
    )


@router.post("/essencia")
def salvar_essencia_custo_route(
    fragrancia_nome: str = Form(...),
    valor_ref: str = Form(...),
    modo_entrada: str = Form(default="10ML"),
    volume_ref_ml: str = Form(default="10"),
    observacao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    reg = salvar_custo_essencia_fragrancia(db, fragrancia_nome=fragrancia_nome, valor_ref_cent=para_centavos(valor_ref), modo_entrada=modo_entrada, volume_ref_ml=_f(volume_ref_ml, 10.0), observacao=observacao)
    sincronizar_custos_produtos(db, usar_essencia_individual=True)
    resp = fechar_modal(mensagem=f"Custo da essência de {reg.fragrancia_nome} atualizado!")
    resp.headers["HX-Refresh"] = "true"
    return resp


@router.post("/essencia/remover")
def remover_essencia_custo_route(fragrancia_nome: str = Form(...), db: Session = Depends(get_db)) -> Response:
    remover_custo_essencia_fragrancia(db, fragrancia_nome)
    sincronizar_custos_produtos(db, usar_essencia_individual=True)
    resp = fechar_modal(mensagem=f"{fragrancia_nome.upper()} voltou para o custo padrão de essência.")
    resp.headers["HX-Refresh"] = "true"
    return resp


# ==================== CUSTOS FLAT & SINCRONIZAÇÃO ====================

@router.post("/insumo-flat/novo")
def criar_flat_route(
    nome: str = Form(...),
    grupo: str = Form(default="EMBALAGEM"),
    unidade: str = Form(default="UN"),
    valor: str = Form(default="0,00"),
    por_quantidade: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    tipo = "EMBALAGEM" if grupo in ("FRASCO", "EMBALAGEM") else "ADITIVO_BASE"
    sub = grupo if grupo in ("FRASCO", "EMBALAGEM") else "LIQUIDO"
    ins = criar_insumo_flat(
        db, nome=nome, tipo=tipo, subgrupo=sub, unidade=unidade,
        valor_cent=para_centavos(valor), por_quantidade=_f(por_quantidade, 1.0),
    )
    return _recarregar(f"Item '{ins.nome}' cadastrado!")


@router.post("/insumo-flat/{insumo_id}")
def atualizar_flat_route(
    insumo_id: int,
    valor: str = Form(...),
    por_quantidade: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    ins = atualizar_custo_flat_insumo(db, insumo_id, para_centavos(valor), _f(por_quantidade, 1.0))
    resp = Response(status_code=200)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return toast(resp, f"Custo de '{ins.nome}' atualizado!", tipo="sucesso")


@router.post("/sincronizar")
def sincronizar_custos_route(
    formato_id: str = Form(default=""),
    usar_essencia_individual: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    qtd = sincronizar_custos_produtos(
        db,
        formato_id=_opt_int(formato_id),
        usar_essencia_individual=(usar_essencia_individual != "0"),
    )
    return _recarregar(f"Custos atualizados em {qtd} produto(s) do catálogo (vendas antigas intactas)!")
