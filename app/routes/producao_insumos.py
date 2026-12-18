"""Rotas do módulo Produção -> Insumos & Embalagens (cadastro e ajuste de saldo)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import MotivoMovInsumo, SubgrupoInsumo, TipoInsumo, UnidadeInsumo
from app.models import Fornecedor
from app.services.insumos import (
    InsumoEntrada,
    atualizar_insumo,
    criar_insumo,
    listar_insumos,
    listar_kits,
    listar_movimentos_insumo,
    obter_insumo,
    por_mil_para_reais,
    registrar_movimento_insumo,
)
from app.util.dinheiro import para_centavos
from app.web import fechar_modal, render

router = APIRouter(prefix="/producao/insumos", tags=["producao-insumos"])


def _parse_float(raw: str | None, default: float = 0.0) -> float:
    txt = (raw or "").strip().replace(".", "").replace(",", ".") if (raw and "," in raw) else (raw or "").strip()
    if not txt:
        return default
    try:
        return float(txt)
    except ValueError:
        return default


def _parse_opt_int(raw: str | None) -> int | None:
    txt = (raw or "").strip()
    if not txt:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


def _ref_preco(ins: Any | None) -> tuple[int, str]:
    if ins is None:
        return 100, "0,00"
    if ins.unidade_estoque == "ML" and ins.tipo == "SOLVENTE":
        ref = 1000
    elif ins.unidade_estoque in ("ML", "G"):
        ref = 100
    else:
        ref = 1
    reais = por_mil_para_reais(ins.custo_por_mil_cent) * ref
    return ref, f"{reais:.2f}".replace(".", ",")


def _contexto_lista(db: Session, q: str, aba: str) -> dict[str, Any]:
    aba_norm = (aba or "TODOS").upper()
    if aba_norm == "BASE":
        insumos = [i for i in listar_insumos(db, q=q) if i.tipo in ("SOLVENTE", "ADITIVO_BASE", "QUIMICO_AROMATICO", "OLEO_ESSENCIAL")]
    elif aba_norm == "ESSENCIA":
        insumos = listar_insumos(db, q=q, tipo="ESSENCIA")
    elif aba_norm == "EMBALAGEM":
        insumos = listar_insumos(db, q=q, tipo="EMBALAGEM")
    else:
        insumos = listar_insumos(db, q=q)

    todos = listar_insumos(db)
    return {
        "titulo_pagina": "Insumos & Embalagens",
        "insumos": insumos,
        "kits": listar_kits(db) if aba_norm == "KITS" else [],
        "movimentos": listar_movimentos_insumo(db, limite=25),
        "aba": aba_norm,
        "q": q,
        "kpi_total": len(todos),
        "kpi_baixo": sum(1 for i in todos if i.estoque_minimo > 0 and i.estoque_atual <= i.estoque_minimo),
        "kpi_em_breve": sum(1 for i in todos if not i.disponivel),
        "TipoInsumo": TipoInsumo,
    }


@router.get("")
def pagina_insumos(
    request: Request,
    q: str = Query(default=""),
    aba: str = Query(default="TODOS"),
    db: Session = Depends(get_db),
) -> Response:
    ctx = _contexto_lista(db, q, aba)
    return render(request, "producao/insumos_lista.html", ctx, parcial="producao/_insumos_conteudo.html")


@router.get("/novo")
def modal_novo_insumo(request: Request, db: Session = Depends(get_db)) -> Response:
    forns = list(db.execute(select(Fornecedor).where(Fornecedor.ativo == 1).order_by(func.norm(Fornecedor.nome))).scalars())
    ref_qtd, ref_val = _ref_preco(None)
    return render(
        request,
        "producao/_insumo_form.html",
        {
            "insumo": None, "ref_qtd": ref_qtd, "ref_val": ref_val, "fornecedores": forns,
            "TipoInsumo": TipoInsumo, "SubgrupoInsumo": SubgrupoInsumo, "UnidadeInsumo": UnidadeInsumo,
        },
    )


@router.get("/{insumo_id}/editar")
def modal_editar_insumo(insumo_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    ins = obter_insumo(db, insumo_id)
    forns = list(db.execute(select(Fornecedor).where(Fornecedor.ativo == 1).order_by(func.norm(Fornecedor.nome))).scalars())
    ref_qtd, ref_val = _ref_preco(ins)
    return render(
        request,
        "producao/_insumo_form.html",
        {
            "insumo": ins, "ref_qtd": ref_qtd, "ref_val": ref_val, "fornecedores": forns,
            "TipoInsumo": TipoInsumo, "SubgrupoInsumo": SubgrupoInsumo, "UnidadeInsumo": UnidadeInsumo,
        },
    )


@router.post("")
@router.post("/{insumo_id}")
def salvar_insumo_route(
    insumo_id: int | None = None,
    codigo: str = Form(default=""),
    nome: str = Form(default=""),
    tipo: str = Form(default="QUIMICO_AROMATICO"),
    subgrupo: str = Form(default="LIQUIDO"),
    unidade_estoque: str = Form(default="ML"),
    gotas_por_ml: str = Form(default=""),
    valor_ref: str = Form(default=""),
    por_quantidade: str = Form(default="1"),
    custo_unitario_reais: str = Form(default=""),
    estoque_minimo: str = Form(default="0"),
    fornecedor_id: str = Form(default=""),
    disponivel: str = Form(default=""),
    observacoes: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    if (valor_ref or "").strip():
        qtd_ref = max(0.0001, _parse_float(por_quantidade, 1.0))
        custo_unit = (para_centavos(valor_ref) / 100.0) / qtd_ref
    else:
        custo_unit = _parse_float(custo_unitario_reais, 0.0)

    gotas = _parse_float(gotas_por_ml, 25.0) if (gotas_por_ml or "").strip() else None
    dados = InsumoEntrada(
        codigo=codigo, nome=nome, tipo=tipo, subgrupo=subgrupo, unidade_estoque=unidade_estoque,
        gotas_por_ml=gotas,
        custo_unitario_reais=custo_unit,
        estoque_minimo=_parse_float(estoque_minimo, 0.0),
        fornecedor_id=_parse_opt_int(fornecedor_id),
        disponivel=1 if disponivel else 0,
        observacoes=observacoes,
    )
    if insumo_id:
        ins = atualizar_insumo(db, insumo_id, dados)
        msg = f"Insumo '{ins.nome}' atualizado."
    else:
        ins = criar_insumo(db, dados)
        msg = f"Insumo '{ins.nome}' cadastrado na bancada!"
    from app.services.custos_producao import sincronizar_custos_produtos

    sincronizar_custos_produtos(db, usar_essencia_individual=True)
    return fechar_modal(mensagem=msg, eventos={"atualizarLista": True})


@router.get("/ajuste")
def modal_ajuste_insumo(request: Request, db: Session = Depends(get_db)) -> Response:
    return render(
        request,
        "producao/_modal_ajuste.html",
        {"insumos": listar_insumos(db), "MotivoMovInsumo": MotivoMovInsumo},
    )


@router.post("/ajuste")
def registrar_ajuste_route(
    insumo_id: int = Form(...),
    quantidade: str = Form(...),
    motivo: str = Form(default="SALDO_INICIAL"),
    observacao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    qtd = _parse_float(quantidade, 0.0)
    registrar_movimento_insumo(db, insumo_id, qtd, motivo, observacao=observacao)
    return fechar_modal(mensagem="Movimentação de insumo registrada (sem impacto financeiro).", eventos={"atualizarLista": True})
