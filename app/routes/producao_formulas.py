"""Rotas do módulo Produção -> Construtor de Fórmulas & Engenharia de Custos."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import UnidadeMedidaFormula
from app.erros import RegraNegocioError
from app.models import Produto
from app.services.custos_config import listar_formatos, obter_custo_essencia_por_mil
from app.services.custos_producao import sincronizar_custos_produtos
from app.services.formulas import (
    EnhancerEntrada,
    FormulaEntrada,
    aplicar_template_em_colecao,
    aplicar_template_em_fragrancia,
    calcular_composicao,
    extrair_fragrancia_e_volume,
    listar_fragrancias_catalogo,
    listar_templates,
    listar_versoes_formula,
    obter_formula_ativa,
    restaurar_versao_formula,
    salvar_formula,
)
from app.services.insumos import listar_insumos, obter_insumo_por_codigo, por_mil_para_reais
from app.web import eh_htmx, fechar_modal, render

router = APIRouter(prefix="/producao", tags=["producao-formulas"])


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


@router.get("/formulas")
def pagina_formulas(
    request: Request,
    q: str = Query(default=""),
    colecao: str = Query(default=""),
    genero: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    frags = listar_fragrancias_catalogo(db, q=q, colecao=colecao, genero=genero)
    templates_lista = listar_templates(db)
    colecoes = sorted(
        c for c in db.execute(select(Produto.colecao).where(Produto.ativo == 1).distinct()).scalars() if c
    )
    configuradas = sum(1 for f in frags if f["formula"] is not None)
    ctx = {
        "titulo_pagina": "Construtor de Fórmulas",
        "fragrancias": frags,
        "templates": templates_lista,
        "colecoes": colecoes,
        "q": q,
        "colecao": colecao,
        "genero": genero,
        "total_fragrancias": len(frags),
        "total_configuradas": configuradas,
    }
    return render(request, "producao/formulas_lista.html", ctx, parcial="producao/_formulas_tabela.html")


@router.get("/formulas/resumo")
def modal_resumo_formula(
    request: Request,
    fragrancia: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    nome = fragrancia.strip().upper()
    if not nome:
        raise RegraNegocioError("Informe a fragrância para visualizar.")

    colecao, genero, inspiracao = "", "MASCULINO", ""
    for p in db.execute(select(Produto).where(Produto.ativo == 1)).scalars():
        base, _ = extrair_fragrancia_e_volume(p.nome)
        if base == nome:
            colecao = p.colecao or colecao
            genero = p.genero or genero
            inspiracao = p.inspiracao or inspiracao
            break

    ativa = obter_formula_ativa(db, nome)
    if ativa:
        colecao = ativa.colecao or colecao
        genero = ativa.genero or genero
    ess_pm, ess_custom = obter_custo_essencia_por_mil(db, nome)
    ess_override = ess_pm if ess_custom else None

    if ativa is not None:
        enh = [EnhancerEntrada(i.insumo_id, i.unidade_entrada, i.quantidade_entrada) for i in ativa.itens]
        calc = calcular_composicao(
            db, ativa.volume_base_ml, ativa.essencia_ml, ativa.propileno_ml, ativa.agua_ml, enh,
            ativa.essencia_insumo_id, ativa.solvente_insumo_id, ativa.propileno_insumo_id, ativa.agua_insumo_id,
            genero, custo_essencia_por_mil_override=ess_override,
        )
        dias_mac = ativa.dias_maceracao
    else:
        calc = calcular_composicao(
            db, 50.0, 10.0, 1.0, 1.0, [], genero=genero, custo_essencia_por_mil_override=ess_override,
        )
        dias_mac = 15

    return render(
        request,
        "producao/_formula_resumo_modal.html",
        {
            "fragrancia_nome": nome,
            "colecao": colecao,
            "genero": genero,
            "inspiracao": inspiracao,
            "ativa": ativa,
            "calc": calc,
            "dias_maceracao": dias_mac,
        },
    )


@router.get("/formulas/editor")
def pagina_editor_formula(
    request: Request,
    fragrancia: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    nome = fragrancia.strip().upper()
    if not nome:
        return RedirectResponse("/producao/formulas", status_code=303)

    # Descobre metadados da fragrância nos produtos ativos
    colecao, genero, inspiracao, custo_50_erp = "", "MASCULINO", "", 0
    for p in db.execute(select(Produto).where(Produto.ativo == 1)).scalars():
        base, vol = extrair_fragrancia_e_volume(p.nome)
        if base == nome:
            colecao = p.colecao or colecao
            genero = p.genero or genero
            inspiracao = p.inspiracao or inspiracao
            if abs(vol - 50.0) < 0.5:
                custo_50_erp = p.custo_cent

    ativa = obter_formula_ativa(db, nome)
    versoes = listar_versoes_formula(db, nome)
    insumos_todos = listar_insumos(db)
    enhancers_disp = [i for i in insumos_todos if i.tipo in ("QUIMICO_AROMATICO", "OLEO_ESSENCIAL")]
    essencias_disp = [i for i in insumos_todos if i.tipo == "ESSENCIA"]
    solventes_disp = [i for i in insumos_todos if i.tipo == "SOLVENTE"]
    aditivos_disp = [i for i in insumos_todos if i.tipo == "ADITIVO_BASE"]

    alc_def = obter_insumo_por_codigo(db, "ALC96")
    ess_def = obter_insumo_por_codigo(db, "ESSPAD")
    prop_def = obter_insumo_por_codigo(db, "PROP")
    agua_def = obter_insumo_por_codigo(db, "AGUA")

    # Estado inicial para o editor reativo Alpine.js
    itens_iniciais = []
    if ativa is not None:
        for it in ativa.itens:
            itens_iniciais.append({
                "insumo_id": it.insumo_id,
                "unidade_entrada": it.unidade_entrada,
                "quantidade_entrada": it.quantidade_entrada,
            })

    insumos_meta = {
        str(i.id): {
            "id": i.id, "codigo": i.codigo, "nome": i.nome, "tipo": i.tipo,
            "densidade": i.densidade_g_ml, "diluicao": i.diluicao_pct,
            "gotas_por_ml": i.gotas_por_ml, "limite_seguro": i.limite_seguro_pct,
            "custo_reais": por_mil_para_reais(i.custo_por_mil_cent),
            "unidade_estoque": i.unidade_estoque, "disponivel": bool(i.disponivel),
        }
        for i in insumos_todos
    }

    templates_data = []
    for tpl in listar_templates(db):
        templates_data.append({
            "id": tpl.id, "nome": tpl.nome, "descricao": tpl.descricao or "",
            "volume_base_ml": tpl.volume_base_ml, "essencia_ml": tpl.essencia_ml,
            "propileno_ml": tpl.propileno_ml, "agua_ml": tpl.agua_ml, "dias_maceracao": tpl.dias_maceracao,
            "itens": [
                {"insumo_id": ti.insumo_id, "unidade_entrada": ti.unidade_entrada, "quantidade_entrada": ti.quantidade_entrada}
                for ti in tpl.itens
            ],
        })

    # Custo de essência real da fragrância (se cadastrado) e embalagem por formato ativo
    ess_pm_frag, ess_personalizada = obter_custo_essencia_por_mil(db, nome)
    ess_10ml_cent = int(round(ess_pm_frag / 100.0))
    formatos_ativos = listar_formatos(db, apenas_ativos=True)
    formatos_prev = []
    for fmt in formatos_ativos:
        c_ref = calcular_composicao(db, float(fmt.volume_ml), 0.0, 0.0, 0.0, [], genero=genero)
        formatos_prev.append({
            "nome": fmt.nome,
            "volume_ml": float(fmt.volume_ml),
            "emb_reais": round(c_ref["custo_embalagem_cent"] / 100.0, 2),
        })
    if not formatos_prev:
        c_ref = calcular_composicao(db, 50.0, 0.0, 0.0, 0.0, [], genero=genero)
        formatos_prev.append({"nome": "50 ml", "volume_ml": 50.0, "emb_reais": round(c_ref["custo_embalagem_cent"] / 100.0, 2)})

    vol_inicial = float(ativa.volume_base_ml if ativa else 50.0)
    if not any(abs(x["volume_ml"] - vol_inicial) < 0.01 for x in formatos_prev):
        vol_inicial = formatos_prev[-1]["volume_ml"]

    enhancers_lista = [
        {
            "id": i.id,
            "codigo": i.codigo,
            "nome": i.nome,
            "tipo": i.tipo,
            "diluicao": i.diluicao_pct,
            "disponivel": bool(i.disponivel),
            "obs": (i.observacoes or "")[:80],
        }
        for i in sorted(enhancers_disp, key=lambda x: (not bool(x.disponivel), x.nome.lower()))
    ]

    estado_inicial = {
        "fragrancia_nome": nome,
        "colecao": (ativa.colecao if ativa and ativa.colecao else colecao),
        "genero": (ativa.genero if ativa and ativa.genero else genero),
        "volume_base_ml": ativa.volume_base_ml if ativa else 50.0,
        "essencia_insumo_id": (ativa.essencia_insumo_id if ativa and ativa.essencia_insumo_id else (ess_def.id if ess_def else None)),
        "essencia_padrao_id": ess_def.id if ess_def else None,
        "essencia_real_reais": por_mil_para_reais(ess_pm_frag) if ess_personalizada else None,
        "essencia_ml": ativa.essencia_ml if ativa else 10.0,
        "solvente_insumo_id": (ativa.solvente_insumo_id if ativa and ativa.solvente_insumo_id else (alc_def.id if alc_def else None)),
        "propileno_insumo_id": (ativa.propileno_insumo_id if ativa and ativa.propileno_insumo_id else (prop_def.id if prop_def else None)),
        "propileno_ml": ativa.propileno_ml if ativa else 1.0,
        "agua_insumo_id": (ativa.agua_insumo_id if ativa and ativa.agua_insumo_id else (agua_def.id if agua_def else None)),
        "agua_ml": ativa.agua_ml if ativa else 1.0,
        "dias_maceracao": ativa.dias_maceracao if ativa else 15,
        "notas_perfumista": (ativa.notas_perfumista or "") if ativa else "",
        "avaliacao": ativa.avaliacao if ativa else None,
        "itens": itens_iniciais,
        "escala_inicial": vol_inicial,
    }

    return render(
        request,
        "producao/formula_editor.html",
        {
            "titulo_pagina": f"Fórmula · {nome}",
            "fragrancia_nome": nome,
            "colecao": estado_inicial["colecao"],
            "genero": estado_inicial["genero"],
            "inspiracao": inspiracao,
            "custo_50_erp_cent": custo_50_erp,
            "ess_personalizada": ess_personalizada,
            "ess_10ml_cent": ess_10ml_cent,
            "ativa": ativa,
            "versoes": versoes,
            "enhancers_disp": enhancers_disp,
            "essencias_disp": essencias_disp,
            "solventes_disp": solventes_disp,
            "aditivos_disp": aditivos_disp,
            "templates_lista": templates_data,
            "formatos_prev": formatos_prev,
            "formatos_prev_json": json.dumps(formatos_prev, ensure_ascii=False),
            "enhancers_lista_json": json.dumps(enhancers_lista, ensure_ascii=False),
            "estado_json": json.dumps(estado_inicial, ensure_ascii=False),
            "insumos_json": json.dumps(insumos_meta, ensure_ascii=False),
            "templates_json": json.dumps(templates_data, ensure_ascii=False),
            "UnidadeMedidaFormula": UnidadeMedidaFormula,
        },
    )


@router.post("/formulas/salvar")
def salvar_formula_route(
    fragrancia_nome: str = Form(...),
    colecao: str = Form(default=""),
    genero: str = Form(default="MASCULINO"),
    volume_base_ml: str = Form(default="50"),
    essencia_insumo_id: str = Form(default=""),
    essencia_ml: str = Form(default="10"),
    solvente_insumo_id: str = Form(default=""),
    propileno_insumo_id: str = Form(default=""),
    propileno_ml: str = Form(default="1"),
    agua_insumo_id: str = Form(default=""),
    agua_ml: str = Form(default="1"),
    dias_maceracao: str = Form(default="15"),
    notas_perfumista: str = Form(default=""),
    avaliacao: str = Form(default=""),
    forcar_nova_versao: str = Form(default=""),
    itens_json: str = Form(default="[]"),
    db: Session = Depends(get_db),
) -> Response:
    try:
        raw_itens = json.loads(itens_json or "[]")
    except json.JSONDecodeError as exc:
        raise RegraNegocioError("Lista de químicos inválida.") from exc

    itens: list[EnhancerEntrada] = []
    for row in raw_itens:
        iid = _opt_int(str(row.get("insumo_id", "")))
        qtd = _f(str(row.get("quantidade_entrada", "0")), 0.0)
        un = str(row.get("unidade_entrada") or "ML").upper()
        if iid and qtd > 0:
            itens.append(EnhancerEntrada(insumo_id=iid, unidade_entrada=un, quantidade_entrada=qtd))

    form = salvar_formula(
        db,
        FormulaEntrada(
            fragrancia_nome=fragrancia_nome,
            colecao=colecao.strip() or None,
            genero=genero.strip() or None,
            volume_base_ml=_f(volume_base_ml, 50.0),
            essencia_insumo_id=_opt_int(essencia_insumo_id),
            essencia_ml=_f(essencia_ml, 10.0),
            solvente_insumo_id=_opt_int(solvente_insumo_id),
            propileno_insumo_id=_opt_int(propileno_insumo_id),
            propileno_ml=_f(propileno_ml, 1.0),
            agua_insumo_id=_opt_int(agua_insumo_id),
            agua_ml=_f(agua_ml, 1.0),
            dias_maceracao=max(0, _opt_int(dias_maceracao) or 15),
            notas_perfumista=notas_perfumista,
            avaliacao=_opt_int(avaliacao),
            itens=itens,
            forcar_nova_versao=bool(forcar_nova_versao),
        ),
    )
    sincronizar_custos_produtos(db, usar_essencia_individual=True)
    resp = RedirectResponse(f"/producao/formulas/editor?fragrancia={form.fragrancia_nome}&salvo=v{form.versao}", status_code=303)
    return resp


@router.post("/formulas/{formula_id}/restaurar")
def restaurar_versao_route(formula_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    f = restaurar_versao_formula(db, formula_id)
    sincronizar_custos_produtos(db, usar_essencia_individual=True)
    destino = f"/producao/formulas/editor?fragrancia={f.fragrancia_nome}&salvo=v{f.versao}"
    if eh_htmx(request):
        resp = Response(status_code=200)
        resp.headers["HX-Redirect"] = destino
        return resp
    return RedirectResponse(destino, status_code=303)


@router.post("/formulas/aplicar-template")
def aplicar_template_lote_route(
    template_id: int = Form(...),
    colecao: str = Form(default=""),
    genero: str = Form(default=""),
    apenas_sem_formula: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    qtd = aplicar_template_em_colecao(
        db,
        template_id=template_id,
        colecao=colecao,
        genero=genero,
        apenas_sem_formula=bool(apenas_sem_formula),
    )
    if qtd > 0:
        sincronizar_custos_produtos(db, usar_essencia_individual=True)
    return fechar_modal(mensagem=f"Template aplicado em {qtd} fragrância(s)!", eventos={"atualizarLista": True})
