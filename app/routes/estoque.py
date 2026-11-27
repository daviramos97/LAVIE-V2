"""Rotas do módulo Estoque: resumo, entradas em lote, ajustes e histórico."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import MotivoEstoque
from app.erros import RegraNegocioError
from app.services import estoque as svc
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.web import adicionar_hx_trigger, fechar_modal, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/estoque", tags=["estoque"])


def _url_proxima_pagina(filtros: svc.MovimentosFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {
        "q": filtros.q,
        "motivo": filtros.motivo,
        "data_inicio": filtros.data_inicio,
        "data_fim": filtros.data_fim,
        "offset": proximo,
    }
    return f"/estoque/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


@router.get("")
def pagina_estoque(
    request: Request,
    q: str = Query(default=""),
    motivo: str = Query(default=""),
    data_inicio: str = Query(default=""),
    data_fim: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.MovimentosFiltro(q=q, motivo=motivo, data_inicio=data_inicio, data_fim=data_fim)
    resumo = svc.resumo_estoque(db)
    itens, total = svc.listar_movimentos(db, filtros, offset=0, limite=LIMITE_PADRAO)
    contexto = {
        "titulo_pagina": "Estoque",
        "resumo": resumo,
        "itens": itens,
        "total": total,
        "filtros": filtros,
        "MotivoEstoque": MotivoEstoque,
        "url_proxima": _url_proxima_pagina(filtros, 0, total),
    }
    return render(request, "estoque/lista.html", contexto, parcial="estoque/_conteudo.html")


@router.get("/linhas")
def linhas_estoque(
    request: Request,
    q: str = Query(default=""),
    motivo: str = Query(default=""),
    data_inicio: str = Query(default=""),
    data_fim: str = Query(default=""),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.MovimentosFiltro(q=q, motivo=motivo, data_inicio=data_inicio, data_fim=data_fim)
    itens, total = svc.listar_movimentos(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "estoque/_linhas.html",
        {
            "itens": itens,
            "url_proxima": _url_proxima_pagina(filtros, offset, total),
        },
    )


@router.get("/entrada")
def modal_entrada(request: Request) -> Response:
    return render(
        request,
        "estoque/_form_entrada.html",
        {
            "linhas_iniciais": [{"produtoId": "", "produtoTexto": "", "quantidade": "", "observacao": ""}],
            "erro": None,
        },
    )


@router.post("/entrada")
def salvar_entrada(
    request: Request,
    produto_id: list[str] = Form(default=[]),
    produto_texto: list[str] = Form(default=[]),
    quantidade: list[str] = Form(default=[]),
    observacao: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
) -> Response:
    qtd_linhas = max(len(produto_id), len(quantidade), len(observacao), len(produto_texto))
    linhas_form: list[dict[str, str]] = []
    itens_validados: list[svc.ItemEntradaEstoque] = []
    erro_msg: str | None = None

    for idx in range(qtd_linhas):
        pid = produto_id[idx] if idx < len(produto_id) else ""
        ptxt = produto_texto[idx] if idx < len(produto_texto) else ""
        qtd = quantidade[idx] if idx < len(quantidade) else ""
        obs = observacao[idx] if idx < len(observacao) else ""
        linhas_form.append(
            {"produtoId": pid, "produtoTexto": ptxt, "quantidade": qtd, "observacao": obs}
        )
        if not pid.strip() and not ptxt.strip() and not qtd.strip() and not obs.strip():
            continue
        try:
            itens_validados.append(
                svc.ItemEntradaEstoque(produto_id=pid, quantidade=qtd, observacao=obs)  # type: ignore[arg-type]
            )
        except ValidationError as exc:
            erros = extrair_erros_pydantic(exc)
            erro_msg = f"Linha {idx + 1}: {next(iter(erros.values()))}"
            break

    if not erro_msg:
        try:
            criados = svc.registrar_entradas(db, itens_validados)
        except RegraNegocioError as exc:
            erro_msg = exc.mensagem

    if erro_msg:
        return resposta_erro_formulario(
            request,
            "estoque/_form_entrada.html",
            {
                "linhas_iniciais": linhas_form
                or [{"produtoId": "", "produtoTexto": "", "quantidade": "", "observacao": ""}],
                "erro": erro_msg,
            },
            mensagem_toast=erro_msg,
        )

    n = len(criados)
    msg = f"{n} entrada registrada no estoque!" if n == 1 else f"{n} entradas registradas no estoque!"
    return fechar_modal(mensagem=msg, eventos={"atualizarLista": True})


@router.get("/ajuste")
def modal_ajuste(request: Request) -> Response:
    return render(
        request,
        "estoque/_form_ajuste.html",
        {
            "form": {"produto_id": "", "produto_id_texto": "", "quantidade": "", "observacao": ""},
            "erros": {},
        },
    )


@router.post("/ajuste")
def salvar_ajuste(
    request: Request,
    produto_id: str = Form(default=""),
    produto_id_texto: str = Form(default=""),
    quantidade: str = Form(default=""),
    observacao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "produto_id": produto_id,
        "produto_id_texto": produto_id_texto,
        "quantidade": quantidade,
        "observacao": observacao,
    }
    try:
        entrada = svc.AjusteEstoqueEntrada(
            produto_id=produto_id,  # type: ignore[arg-type]
            quantidade=quantidade,  # type: ignore[arg-type]
            observacao=observacao,
        )
        svc.registrar_ajuste(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "estoque/_form_ajuste.html",
            {"form": form_dados, "erros": extrair_erros_pydantic(exc)},
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "estoque/_form_ajuste.html",
            {"form": form_dados, "erros": {exc.campo or "_geral": exc.mensagem}},
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem="Ajuste de estoque registrado!",
        eventos={"atualizarLista": True},
    )


@router.post("/{movimento_id}/excluir")
def excluir_movimento(movimento_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir_movimento(db, movimento_id)
    resp = Response(status_code=200)
    toast(resp, "Movimento excluído e estoque estornado.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp
