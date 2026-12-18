"""Rotas do módulo Produção -> Lotes Multi-Fragrância, Folha A4 de Bancada e Status de Pedidos."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import StatusLote, StatusProducaoPedido
from app.erros import RegraNegocioError
from app.models import Config, Produto
from app.services.formulas import extrair_fragrancia_e_volume
from app.services.producao import (
    ItemLoteEntrada,
    LoteEntrada,
    alternar_status_producao_pedido,
    cancelar_lote,
    concluir_lote,
    criar_lote,
    iniciar_maceracao,
    itens_sugeridos_estoque_baixo,
    itens_sugeridos_pedidos,
    listar_lotes,
    obter_lote_detalhado,
)
from app.services.vendas import obter_linha_venda
from app.util.datas import agora, hoje
from app.web import adicionar_hx_trigger, classe_colecao, eh_htmx, render, toast

router = APIRouter(prefix="/producao", tags=["producao-lotes"])


def _f(raw: str | None, default: float = 0.0) -> float:
    txt = (raw or "").strip().replace(",", ".")
    if not txt:
        return default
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


@router.get("/lotes")
def pagina_lotes(
    request: Request,
    q: str = Query(default=""),
    status: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    lotes = listar_lotes(db, q=q, status=status)
    todos = listar_lotes(db)
    em_mac = [x for x in todos if x["lote"].status == StatusLote.EM_MACERACAO.value]
    prontos_mac = sum(1 for x in em_mac if x["dias_restantes"] is not None and x["dias_restantes"] <= 0)
    a_prod_itens = itens_sugeridos_pedidos(db, somente_a_produzir=True)
    ctx = {
        "titulo_pagina": "Lotes & Produção",
        "lotes": lotes,
        "em_maceracao": em_mac,
        "kpi_macerando": len(em_mac),
        "kpi_prontos_envase": prontos_mac,
        "kpi_concluidos": sum(1 for x in todos if x["lote"].status == StatusLote.CONCLUIDO.value),
        "kpi_pedidos_a_produzir": sum(x["quantidade"] for x in a_prod_itens),
        "q": q,
        "status": status,
        "StatusLote": StatusLote,
    }
    return render(request, "producao/lotes_lista.html", ctx, parcial="producao/_lotes_tabela.html")


@router.get("/lotes/novo")
def pagina_novo_lote(
    request: Request,
    origem: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    prods = list(db.execute(select(Produto).where(Produto.ativo == 1).order_by(func.norm(Produto.nome))).scalars())
    prods_json = []
    for p in prods:
        if "HIDRATANTE" in p.nome.upper():
            continue
        base, vol = extrair_fragrancia_e_volume(p.nome)
        prods_json.append({
            "id": p.id, "codigo": p.codigo, "nome": p.nome, "fragrancia": base,
            "volume_ml": vol, "genero": p.genero, "colecao": p.colecao or "",
            "classe_col": classe_colecao(p.colecao, p.genero),
            "inspiracao": p.inspiracao or "", "estoque": p.estoque,
        })

    iniciais = []
    aviso_origem = ""
    if origem == "a_produzir":
        iniciais = itens_sugeridos_pedidos(db, somente_a_produzir=True)
        if not iniciais:
            aviso_origem = "Nenhum pedido marcado como 'A produzir' no momento."
    elif origem == "pedidos":
        iniciais = itens_sugeridos_pedidos(db, somente_a_produzir=False)
        if not iniciais:
            aviso_origem = "Nenhum pedido 'A entregar' encontrado."
    elif origem == "estoque_baixo":
        iniciais = itens_sugeridos_estoque_baixo(db)
        if not iniciais:
            aviso_origem = "Nenhum produto com estoque baixo encontrado."

    for it in iniciais:
        p_match = next((x for x in prods_json if x["id"] == it.get("produto_id")), None)
        if p_match:
            it["colecao"] = p_match["colecao"]
            it["classe_col"] = p_match["classe_col"]

    return render(
        request,
        "producao/lote_novo.html",
        {
            "titulo_pagina": "Novo Lote de Produção",
            "hoje": hoje().isoformat(),
            "origem": origem,
            "aviso_origem": aviso_origem,
            "produtos_json": json.dumps(prods_json, ensure_ascii=False),
            "iniciais_json": json.dumps(iniciais, ensure_ascii=False),
        },
    )


@router.post("/lotes")
def criar_lote_route(
    data_producao: str = Form(default=""),
    margem_perda_pct: str = Form(default="0"),
    dias_maceracao: str = Form(default=""),
    observacoes: str = Form(default=""),
    itens_json: str = Form(default="[]"),
    db: Session = Depends(get_db),
) -> Response:
    try:
        bruto = json.loads(itens_json or "[]")
    except json.JSONDecodeError as exc:
        raise RegraNegocioError("Lista de fragrâncias do lote inválida.") from exc

    itens: list[ItemLoteEntrada] = []
    for row in bruto:
        qtd = _opt_int(str(row.get("quantidade", "0"))) or 0
        vol = _f(str(row.get("volume_ml", "50")), 50.0)
        frag = str(row.get("fragrancia") or row.get("nome") or "").strip()
        pid = _opt_int(str(row.get("produto_id", "")))
        if qtd > 0 and (pid or frag):
            itens.append(
                ItemLoteEntrada(
                    produto_id=pid,
                    fragrancia_nome=frag,
                    volume_unidade_ml=vol,
                    quantidade_unidades=qtd,
                    genero=str(row.get("genero") or "MASCULINO"),
                    incluir_embalagem=bool(row.get("incluir_embalagem", True)),
                )
            )

    lote = criar_lote(
        db,
        LoteEntrada(
            data_producao=(data_producao or hoje().isoformat())[:10],
            itens=itens,
            margem_perda_pct=_f(margem_perda_pct, 0.0),
            dias_maceracao=_opt_int(dias_maceracao),
            observacoes=observacoes,
        ),
    )
    return RedirectResponse(f"/producao/lotes/{lote.id}", status_code=303)


@router.get("/lotes/{lote_id}")
def pagina_detalhe_lote(lote_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    det = obter_lote_detalhado(db, lote_id)
    return render(
        request,
        "producao/lote_detalhe.html",
        {"titulo_pagina": f"Lote {det['lote'].codigo}", **det},
    )


@router.post("/lotes/{lote_id}/maceracao")
def iniciar_maceracao_route(
    lote_id: int,
    request: Request,
    baixar_insumos: str = Form(default="1"),
    db: Session = Depends(get_db),
) -> Response:
    iniciar_maceracao(db, lote_id, baixar_insumos=bool(baixar_insumos))
    if eh_htmx(request):
        resp = Response(status_code=200)
        resp.headers["HX-Refresh"] = "true"
        return toast(resp, "Maceração iniciada!", tipo="sucesso")
    return RedirectResponse(f"/producao/lotes/{lote_id}", status_code=303)


@router.post("/lotes/{lote_id}/concluir")
def concluir_lote_route(
    lote_id: int,
    creditar_produtos: str = Form(default=""),
    baixar_insumos: str = Form(default=""),
    baixar_embalagens: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    concluir_lote(
        db,
        lote_id,
        creditar_produtos=bool(creditar_produtos),
        baixar_insumos=bool(baixar_insumos),
        baixar_embalagens=bool(baixar_embalagens),
    )
    return RedirectResponse(f"/producao/lotes/{lote_id}", status_code=303)


@router.post("/lotes/{lote_id}/cancelar")
def cancelar_lote_route(lote_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    cancelar_lote(db, lote_id)
    if eh_htmx(request):
        resp = Response(status_code=200)
        resp.headers["HX-Refresh"] = "true"
        return toast(resp, "Lote cancelado e movimentos estornados.", tipo="info")
    return RedirectResponse(f"/producao/lotes/{lote_id}", status_code=303)


@router.get("/lotes/{lote_id}/imprimir")
def imprimir_folha_bancada(lote_id: int, request: Request, db: Session = Depends(get_db)) -> Response:
    """Folha A4 de Bancada para impressão / Salvar PDF (mesmo padrão limpo de recibo.css)."""
    det = obter_lote_detalhado(db, lote_id)
    cfg = db.get(Config, "empresa_nome")
    empresa = cfg.valor if cfg else "La Vie en Parfum"
    return render(
        request,
        "producao/lote_imprimir.html",
        {"empresa_nome": empresa, "emitido_em": agora(), **det},
    )


@router.post("/pedidos/{venda_id}/alternar-status")
def alternar_producao_pedido_route(
    venda_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    venda = alternar_status_producao_pedido(db, venda_id)
    linha = obter_linha_venda(db, venda_id)
    resp = render(request, "pedidos/_linha.html", {"item": linha, "oob": False})
    adicionar_hx_trigger(resp, "atualizarLista", True)
    msg = (
        "Pedido marcado como A produzir."
        if venda.status_producao == StatusProducaoPedido.A_PRODUZIR.value
        else "Pedido marcado como Pronto para entrega."
    )
    return toast(resp, msg, tipo="sucesso")
