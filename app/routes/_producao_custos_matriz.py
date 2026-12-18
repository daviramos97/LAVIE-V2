"""Sub-rotas da Engenharia de Custos: Matriz BOM, Histórico de Preços, Snapshots e Exclusão."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models_producao import Insumo
from app.services._custos_helpers import (
    atualizar_custo_flat_insumo,
    criar_insumo_flat,
    excluir_insumo_flat,
)
from app.services.custos_matriz import (
    aplicar_item_todos_formatos,
    atualizar_celula_matriz,
    atualizar_escopo_insumo,
    criar_snapshot_custo,
    excluir_snapshot,
    listar_historico_precos,
)
from app.util.dinheiro import para_centavos
from app.services.custos_producao import sincronizar_custos_produtos
from app.web import fechar_modal, render, toast

matriz_router = APIRouter()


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


def _refresh(msg: str, tipo: str = "sucesso", db: Session | None = None) -> Response:
    if db is not None:
        sincronizar_custos_produtos(db, usar_essencia_individual=True)
    resp = Response(status_code=200)
    resp.headers["HX-Refresh"] = "true"
    return toast(resp, msg, tipo=tipo)


@matriz_router.post("/matriz/celula")
def salvar_celula_route(
    insumo_id: int = Form(...),
    formato_id: int = Form(...),
    quantidade: str = Form(default="0"),
    db: Session = Depends(get_db),
) -> Response:
    atualizar_celula_matriz(db, insumo_id, formato_id, max(0.0, _f(quantidade, 0.0)))
    return _refresh("Quantidade atualizada!", db=db)


@matriz_router.post("/matriz/aplicar-todos")
def aplicar_todos_route(
    insumo_id: int = Form(...),
    quantidade: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    qtd = max(0.0, _f(quantidade, 1.0))
    n = aplicar_item_todos_formatos(db, insumo_id, qtd)
    return _refresh(f"Quantidade aplicada em todos os {n} tamanho(s)!", db=db)


@matriz_router.post("/matriz/escopo/{insumo_id}")
def alterar_escopo_route(
    insumo_id: int,
    escopo_genero: str = Form(...),
    db: Session = Depends(get_db),
) -> Response:
    ins = atualizar_escopo_insumo(db, insumo_id, escopo_genero)
    return _refresh(f"Escopo de '{ins.nome}' alterado.", db=db)


@matriz_router.post("/matriz/novo-item")
def criar_item_matriz_route(
    nome: str = Form(...),
    grupo: str = Form(default="EMBALAGEM"),
    escopo_genero: str = Form(default="TODOS"),
    unidade: str = Form(default="UN"),
    valor: str = Form(default="0,00"),
    por_quantidade: str = Form(default="1"),
    aplicar_todos: str = Form(default=""),
    qtd_inicial: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    tipo = "EMBALAGEM" if grupo in ("FRASCO", "EMBALAGEM") else "ADITIVO_BASE"
    sub = grupo if grupo in ("FRASCO", "EMBALAGEM") else "LIQUIDO"
    ins = criar_insumo_flat(
        db, nome=nome, tipo=tipo, subgrupo=sub, unidade=unidade,
        escopo_genero=escopo_genero, valor_cent=para_centavos(valor),
        por_quantidade=_f(por_quantidade, 1.0),
    )
    if aplicar_todos and tipo == "EMBALAGEM":
        aplicar_item_todos_formatos(db, ins.id, max(0.01, _f(qtd_inicial, 1.0)))
    return _refresh(f"Item '{ins.nome}' cadastrado!", db=db)


@matriz_router.post("/matriz/preco/{insumo_id}")
def atualizar_preco_com_historico_route(
    insumo_id: int,
    valor: str = Form(...),
    por_quantidade: str = Form(default="1"),
    motivo: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    ins = atualizar_custo_flat_insumo(
        db, insumo_id, para_centavos(valor), _f(por_quantidade, 1.0), motivo=motivo
    )
    return _refresh(f"Preço de '{ins.nome}' salvo e registrado no histórico!", db=db)


@matriz_router.post("/insumo-flat/{insumo_id}/excluir")
def excluir_item_flat_route(insumo_id: int, db: Session = Depends(get_db)) -> Response:
    excluir_insumo_flat(db, insumo_id)
    return _refresh("Item excluído da matriz.", db=db)


@matriz_router.get("/historico/item/{insumo_id}")
def modal_historico_item(insumo_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    ins = db.get(Insumo, insumo_id)
    registros = listar_historico_precos(db, insumo_id=insumo_id, limite=60)
    return render(
        request,
        "producao/_modal_historico_item.html",
        {"ins": ins, "registros": registros},
    )


@matriz_router.post("/snapshots")
def criar_snapshot_route(
    titulo: str = Form(default=""),
    observacao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    snap = criar_snapshot_custo(db, titulo=titulo, observacao=observacao)
    resp = fechar_modal(mensagem=f"Foto '{snap.titulo}' salva!")
    resp.headers["HX-Refresh"] = "true"
    return resp


@matriz_router.post("/snapshots/{snapshot_id}/excluir")
def excluir_snapshot_route(snapshot_id: int, db: Session = Depends(get_db)) -> Response:
    excluir_snapshot(db, snapshot_id)
    resp = Response(status_code=200)
    resp.headers["HX-Redirect"] = "/producao/custos?aba=historico"
    return toast(resp, "Foto de custo removida.")
