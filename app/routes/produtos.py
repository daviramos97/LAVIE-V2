"""Rotas do módulo Produtos (padrão CRUD HTMX + reajuste em massa)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import Genero
from app.erros import RegraNegocioError
from app.services import config_service
from app.services import produtos as svc
from app.services._validacao import LIMITE_PADRAO, extrair_erros_pydantic
from app.web import (
    adicionar_hx_trigger,
    centavos_input,
    fechar_modal,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/produtos", tags=["produtos"])

_OPCOES_ORIGEM = [
    ("0", "0 - Nacional"),
    ("1", "1 - Estrangeira (Direta)"),
    ("2", "2 - Estrangeira (Mercado Interno)"),
]

_CAMPOS_TEXTO_FORM = (
    "codigo",
    "nome",
    "genero",
    "inspiracao",
    "colecao",
    "familia_olfativa",
    "custo_cent",
    "preco_cent",
    "estoque_inicial",
    "estoque_minimo",
    "ncm",
    "cest",
    "origem",
    "csosn",
    "pis_cofins_cst",
    "cfop_interno",
    "cfop_externo",
)


def _url_proxima_pagina(filtros: svc.ProdutosFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {
        "q": filtros.q,
        "genero": filtros.genero,
        "ativo": filtros.ativo,
        "estoque_baixo": "1" if filtros.estoque_baixo else "",
        "offset": proximo,
    }
    return f"/produtos/linhas?{urlencode({k: v for k, v in params.items() if v != ''})}"


def _enriquecer_produtos(itens: list, db: Session | None = None) -> list[dict]:
    from app.services.estoque_ambar import info_ambar_produto, mapa_saldos_ambar
    mapa = mapa_saldos_ambar(db) if db is not None else {}
    return [{
        "p": p, "margem": svc.calcular_margem(p.custo_cent, p.preco_cent), "lucro_cent": p.preco_cent - p.custo_cent,
        **dict(zip(("fragrancia_base", "volume_ml", "saldo_ml", "minimo_ml"), info_ambar_produto(p.nome, mapa))),
    } for p in itens]


def _dados_form_produto(
    produto=None,
    *,
    duplicar: bool = False,
    estoque_minimo_padrao: int = 5,
) -> dict[str, object]:
    if produto is None:
        return {
            "codigo": "",
            "nome": "",
            "genero": Genero.FEMININO.value,
            "inspiracao": "",
            "colecao": "",
            "familia_olfativa": "",
            "custo_cent": "0,00",
            "preco_cent": "0,00",
            "estoque_inicial": "0",
            "estoque_minimo": str(estoque_minimo_padrao),
            "ativo": True,
            **svc.DADOS_FISCAIS_PADRAO,
        }
    return {
        "codigo": f"{produto.codigo}-COPIA" if duplicar else produto.codigo,
        "nome": f"{produto.nome} (cópia)" if duplicar else produto.nome,
        "genero": produto.genero,
        "inspiracao": produto.inspiracao or "",
        "colecao": produto.colecao or "",
        "familia_olfativa": produto.familia_olfativa or "",
        "custo_cent": centavos_input(produto.custo_cent),
        "preco_cent": centavos_input(produto.preco_cent),
        "estoque_inicial": "0",
        "estoque_minimo": str(produto.estoque_minimo),
        "ativo": bool(produto.ativo),
        "ncm": produto.ncm or "",
        "cest": produto.cest or "",
        "origem": produto.origem or "",
        "csosn": produto.csosn or "",
        "pis_cofins_cst": produto.pis_cofins_cst or "",
        "cfop_interno": produto.cfop_interno or "",
        "cfop_externo": produto.cfop_externo or "",
    }


async def _ler_form_produto(request: Request) -> dict[str, object]:
    raw = await request.form()
    dados: dict[str, object] = {k: str(raw.get(k, "")) for k in _CAMPOS_TEXTO_FORM}
    dados["ativo"] = bool(raw.get("ativo"))
    return dados


def _contexto_form(
    *,
    titulo_modal: str,
    acao: str,
    eh_edicao: bool,
    produto,
    form: dict[str, object],
    erros: dict[str, str],
) -> dict[str, object]:
    return {
        "titulo_modal": titulo_modal,
        "acao": acao,
        "eh_edicao": eh_edicao,
        "produto": produto,
        "form": form,
        "erros": erros,
        "Genero": Genero,
        "opcoes_origem": _OPCOES_ORIGEM,
    }


@router.get("")
def listar_produtos(
    request: Request,
    q: str = Query(default=""),
    genero: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    estoque_baixo: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.ProdutosFiltro(q=q, genero=genero, ativo=ativo, estoque_baixo=estoque_baixo)
    itens, total = svc.listar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    contexto = {
        "titulo_pagina": "Produtos",
        "linhas": _enriquecer_produtos(itens, db),
        "total": total,
        "filtros": filtros,
        "Genero": Genero,
        "url_proxima": _url_proxima_pagina(filtros, 0, total),
    }
    return render(request, "produtos/lista.html", contexto, parcial="produtos/_tabela.html")


@router.get("/linhas")
def linhas_produtos(
    request: Request,
    q: str = Query(default=""),
    genero: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    estoque_baixo: bool = Query(default=False),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.ProdutosFiltro(q=q, genero=genero, ativo=ativo, estoque_baixo=estoque_baixo)
    itens, total = svc.listar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "produtos/_linhas.html",
        {
            "linhas": _enriquecer_produtos(itens, db),
            "url_proxima": _url_proxima_pagina(filtros, offset, total),
        },
    )


@router.get("/novo")
def novo_produto(request: Request, db: Session = Depends(get_db)) -> Response:
    est_min = config_service.estoque_minimo_padrao(db)
    ctx = _contexto_form(
        titulo_modal="Novo produto",
        acao="/produtos",
        eh_edicao=False,
        produto=None,
        form=_dados_form_produto(estoque_minimo_padrao=est_min),
        erros={},
    )
    return render(request, "produtos/_form.html", ctx)


@router.get("/reajuste")
def modal_reajuste(request: Request) -> Response:
    return render(
        request,
        "produtos/_reajuste.html",
        {
            "Genero": Genero,
            "form": {
                "genero": "",
                "termo": "",
                "apenas_ativos": True,
                "tipo": "PERCENTUAL",
                "alvo": "PRECO",
                "valor": "",
            },
            "erros": {},
        },
    )


async def _ler_form_reajuste(request: Request) -> dict[str, object]:
    raw = await request.form()
    return {
        "genero": str(raw.get("genero", "")),
        "termo": str(raw.get("termo", "")),
        "apenas_ativos": bool(raw.get("apenas_ativos")),
        "tipo": str(raw.get("tipo", "PERCENTUAL")),
        "alvo": str(raw.get("alvo", "PRECO")),
        "valor": str(raw.get("valor", "")),
    }


@router.post("/reajuste/previa")
async def previa_reajuste(request: Request, db: Session = Depends(get_db)) -> Response:
    form_dados = await _ler_form_reajuste(request)
    try:
        entrada = svc.ReajusteMassaEntrada(**form_dados)
        itens = svc.previa_reajuste(db, entrada)
    except ValidationError as exc:
        msg = next(iter(extrair_erros_pydantic(exc).values()), "Verifique os dados informados.")
        return render(request, "produtos/_reajuste_previa.html", {"erro": msg, "itens": []}, status=422)
    except RegraNegocioError as exc:
        return render(request, "produtos/_reajuste_previa.html", {"erro": exc.mensagem, "itens": []}, status=422)

    return render(
        request,
        "produtos/_reajuste_previa.html",
        {"erro": None, "itens": itens, "alvo": entrada.alvo},
    )


@router.post("/reajuste/aplicar")
async def aplicar_reajuste(request: Request, db: Session = Depends(get_db)) -> Response:
    form_dados = await _ler_form_reajuste(request)
    try:
        entrada = svc.ReajusteMassaEntrada(**form_dados)
        qtd = svc.aplicar_reajuste(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "produtos/_reajuste.html",
            {"Genero": Genero, "form": form_dados, "erros": extrair_erros_pydantic(exc)},
            mensagem_toast="Corrija os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "produtos/_reajuste.html",
            {"Genero": Genero, "form": form_dados, "erros": {exc.campo or "_geral": exc.mensagem}},
            mensagem_toast=exc.mensagem,
        )

    palavra = "produto atualizado" if qtd == 1 else "produtos atualizados"
    return fechar_modal(
        mensagem=f"Reajuste aplicado: {qtd} {palavra}.",
        eventos={"atualizarLista": True},
    )


@router.post("")
async def criar_produto(request: Request, db: Session = Depends(get_db)) -> Response:
    form_dados = await _ler_form_produto(request)
    try:
        entrada = svc.ProdutoEntrada(**form_dados)
        produto = svc.criar(db, entrada)
    except ValidationError as exc:
        ctx = _contexto_form(
            titulo_modal="Novo produto",
            acao="/produtos",
            eh_edicao=False,
            produto=None,
            form=form_dados,
            erros=extrair_erros_pydantic(exc),
        )
        return resposta_erro_formulario(request, "produtos/_form.html", ctx, mensagem_toast="Verifique os campos destacados.")
    except RegraNegocioError as exc:
        ctx = _contexto_form(
            titulo_modal="Novo produto",
            acao="/produtos",
            eh_edicao=False,
            produto=None,
            form=form_dados,
            erros={exc.campo or "_geral": exc.mensagem},
        )
        return resposta_erro_formulario(request, "produtos/_form.html", ctx, mensagem_toast=exc.mensagem)

    return fechar_modal(mensagem=f"Produto '{produto.nome}' cadastrado!", eventos={"atualizarLista": True})


@router.get("/{produto_id}/editar")
def editar_produto(request: Request, produto_id: int, db: Session = Depends(get_db)) -> Response:
    produto = svc.obter(db, produto_id)
    ctx = _contexto_form(
        titulo_modal=f"Editar produto — {produto.codigo}",
        acao=f"/produtos/{produto.id}",
        eh_edicao=True,
        produto=produto,
        form=_dados_form_produto(produto),
        erros={},
    )
    return render(request, "produtos/_form.html", ctx)


@router.get("/{produto_id}/duplicar")
def duplicar_produto(request: Request, produto_id: int, db: Session = Depends(get_db)) -> Response:
    produto = svc.obter(db, produto_id)
    ctx = _contexto_form(
        titulo_modal=f"Duplicar produto — {produto.codigo}",
        acao="/produtos",
        eh_edicao=False,
        produto=None,
        form=_dados_form_produto(produto, duplicar=True),
        erros={},
    )
    return render(request, "produtos/_form.html", ctx)


@router.post("/{produto_id}")
async def atualizar_produto(request: Request, produto_id: int, db: Session = Depends(get_db)) -> Response:
    atual = svc.obter(db, produto_id)
    form_dados = await _ler_form_produto(request)
    form_dados["estoque_inicial"] = "0"
    try:
        entrada = svc.ProdutoEntrada(**form_dados)
        produto = svc.atualizar(db, produto_id, entrada)
    except ValidationError as exc:
        ctx = _contexto_form(
            titulo_modal=f"Editar produto — {atual.codigo}",
            acao=f"/produtos/{produto_id}",
            eh_edicao=True,
            produto=atual,
            form=form_dados,
            erros=extrair_erros_pydantic(exc),
        )
        return resposta_erro_formulario(request, "produtos/_form.html", ctx, mensagem_toast="Verifique os campos destacados.")
    except RegraNegocioError as exc:
        ctx = _contexto_form(
            titulo_modal=f"Editar produto — {atual.codigo}",
            acao=f"/produtos/{produto_id}",
            eh_edicao=True,
            produto=atual,
            form=form_dados,
            erros={exc.campo or "_geral": exc.mensagem},
        )
        return resposta_erro_formulario(request, "produtos/_form.html", ctx, mensagem_toast=exc.mensagem)

    return fechar_modal(
        mensagem=f"Produto '{produto.nome}' atualizado!",
        eventos={"atualizarLista": True, "atualizarOffcanvas": {"url": f"/produtos/{produto.id}"}},
    )


@router.post("/{produto_id}/alternar-ativo")
def alternar_ativo_produto(produto_id: int, db: Session = Depends(get_db)) -> Response:
    produto = svc.alternar_ativo(db, produto_id)
    acao = "reativado" if produto.ativo else "desativado"
    resp = toast(Response(status_code=200), f"Produto '{produto.nome}' {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return adicionar_hx_trigger(resp, "atualizarOffcanvas", {"url": f"/produtos/{produto.id}"})


@router.post("/{produto_id}/excluir")
def excluir_produto(produto_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, produto_id)
    resp = Response(status_code=200)
    toast(resp, "Produto excluído com sucesso.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    return resp


@router.get("/{produto_id}")
def detalhe_produto(request: Request, produto_id: int, db: Session = Depends(get_db)) -> Response:
    return render(request, "produtos/_detalhe.html", svc.obter_detalhe(db, produto_id))
