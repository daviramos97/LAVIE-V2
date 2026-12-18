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
from app.services import estoque_ambar as svc_amb
from app.services._validacao import LIMITE_PADRAO, converter_float_br, extrair_erros_pydantic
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


def _parse_num_ml(raw: str) -> float:
    val = converter_float_br(raw, float("nan"))
    if val != val:
        raise ValueError("invalid float")
    return val


@router.get("")
def pagina_estoque(
    request: Request,
    q: str = Query(default=""),
    filtro: str = Query(default="TODOS"),
    db: Session = Depends(get_db),
) -> Response:
    linhas_amb, res_amb = svc_amb.listar_ambares(db, q=q, filtro=filtro)
    ctx = {
        "titulo_pagina": "Estoque",
        "q": q,
        "filtro": filtro.upper(),
        "ambares": linhas_amb,
        "resumo_ambar": res_amb,
        "movimentos": svc_amb.listar_movimentos_ambar(db, limite=30),
    }
    return render(request, "estoque/lista.html", ctx, parcial="estoque/_ambar_conteudo.html")


@router.get("/ambar/entrada")
def modal_entrada_ambar(
    request: Request,
    ambar_id: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    linhas_amb, _ = svc_amb.listar_ambares(db)
    sel_id = int(ambar_id) if ambar_id.strip().isdigit() else None
    sel = next((ln["ambar"] for ln in linhas_amb if ln["ambar"].id == sel_id), None) if sel_id else None
    return render(
        request,
        "estoque/_ambar_modal_entrada.html",
        {"ambares": linhas_amb, "selecionado": sel},
    )


@router.post("/ambar/entrada")
def salvar_entrada_ambar(
    ambar_id: list[str] = Form(default=[]),
    motivo: str = Form(default="ENTRADA"),
    quantidade_ml: list[str] = Form(default=[]),
    minimo_ml: str = Form(default=""),
    observacao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    from app.db import transacao
    from app.models_producao import EstoqueAmbar

    mot = (motivo or "ENTRADA").strip().upper()
    if mot not in ("ENTRADA", "AJUSTE", "SALDO_INICIAL"):
        mot = "ENTRADA"
    obs_geral = (observacao or "").strip()
    n_linhas = max(len(ambar_id), len(quantidade_ml))
    lancados = 0
    with transacao(db):
        for idx in range(n_linhas):
            aid_raw = (ambar_id[idx] if idx < len(ambar_id) else "").strip()
            qtd_raw = (quantidade_ml[idx] if idx < len(quantidade_ml) else "").strip()
            if not aid_raw and not qtd_raw:
                continue
            if not aid_raw.isdigit():
                raise RegraNegocioError(f"Linha {idx + 1}: selecione um item válido.")
            try:
                qtd = _parse_num_ml(qtd_raw)
            except ValueError as exc:
                raise RegraNegocioError(f"Linha {idx + 1}: informe uma quantidade válida em ml.") from exc
            amb = db.get(EstoqueAmbar, int(aid_raw))
            if amb is None:
                raise RegraNegocioError(f"Linha {idx + 1}: item não encontrado.")
            if mot == "SALDO_INICIAL":
                delta = round(qtd - float(amb.saldo_ml), 2)
                if abs(delta) >= 0.01:
                    svc_amb.movimentar_ambar(db, amb.fragrancia_nome, delta, "SALDO_INICIAL", observacao=obs_geral or "Contagem de estoque", commit=False)
            elif mot == "ENTRADA":
                if qtd <= 0:
                    raise RegraNegocioError(f"{amb.fragrancia_nome}: informe uma quantidade maior que zero.")
                svc_amb.movimentar_ambar(db, amb.fragrancia_nome, qtd, "ENTRADA", observacao=obs_geral or "Entrada em lote", commit=False)
            else:
                if abs(qtd) < 0.01:
                    raise RegraNegocioError(f"{amb.fragrancia_nome}: informe uma quantidade diferente de zero.")
                svc_amb.movimentar_ambar(db, amb.fragrancia_nome, qtd, "AJUSTE", observacao=obs_geral or "Ajuste manual", commit=False)
            lancados += 1
            if (minimo_ml or "").strip() and n_linhas == 1:
                try:
                    amb.minimo_ml = max(0.0, round(_parse_num_ml(minimo_ml), 2))
                except ValueError:
                    pass
        if lancados == 0:
            raise RegraNegocioError("Adicione pelo menos um item e quantidade em ml.")
        db.flush()
    msg = f"{lancados} lançamento(s) de estoque registrado(s)!"
    resp = fechar_modal(mensagem=msg)
    resp.headers["HX-Refresh"] = "true"
    return resp


@router.get("/ambar/minimo-lote")
def modal_minimo_lote_ambar(request: Request, db: Session = Depends(get_db)) -> Response:
    linhas, res = svc_amb.listar_ambares(db)
    colecoes = sorted({ln["colecao"] for ln in linhas if ln["colecao"]})
    return render(request, "estoque/_ambar_modal_minimo.html", {"colecoes": colecoes, "total": res["total_fragrancias"]})


@router.post("/ambar/minimo-lote")
def salvar_minimo_lote_ambar(
    minimo_ml: str = Form(...),
    colecao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    try:
        val = _parse_num_ml(minimo_ml)
    except ValueError as exc:
        raise RegraNegocioError("Informe um valor numérico válido em ml.") from exc
    qtd = svc_amb.atualizar_minimo_lote(db, val, colecao=colecao)
    escopo = f"na coleção {colecao.upper()}" if colecao.strip() else "em todos os itens"
    resp = fechar_modal(mensagem=f"Mínimo atualizado para {val:g} ml ({qtd} item(ns) {escopo}).")
    resp.headers["HX-Refresh"] = "true"
    return resp


@router.post("/ambar/movimento/{movimento_id}/excluir")
def excluir_movimento_ambar_route(movimento_id: int, db: Session = Depends(get_db)) -> Response:
    svc_amb.excluir_movimento_ambar(db, movimento_id)
    resp = Response(status_code=200)
    resp.headers["HX-Refresh"] = "true"
    return toast(resp, "Movimentação removida e saldo estornado.")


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
