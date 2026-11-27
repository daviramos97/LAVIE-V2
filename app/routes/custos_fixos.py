"""Rotas do módulo Custos Fixos (/custos-fixos — PROJETO §8.6)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import FormaPagamento
from app.erros import RegraNegocioError
from app.models import CartaoCredito, CategoriaDespesa, ContaBancaria, Fornecedor
from app.services import custos_fixos as svc
from app.services._validacao import extrair_erros_pydantic
from app.util.datas import competencia, hoje
from app.web import (
    adicionar_hx_trigger,
    centavos_input,
    fechar_modal,
    opcoes_select,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/custos-fixos", tags=["custos_fixos"])


def _opcoes_formulario(db: Session) -> dict[str, object]:
    categorias = list(
        db.execute(
            select(CategoriaDespesa)
            .where(CategoriaDespesa.ativo == 1)
            .order_by(func.norm(CategoriaDespesa.nome))
        ).scalars()
    )
    contas = list(
        db.execute(
            select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))
        ).scalars()
    )
    cartoes = list(
        db.execute(
            select(CartaoCredito).where(CartaoCredito.ativo == 1).order_by(func.norm(CartaoCredito.nome))
        ).scalars()
    )
    return {
        "opcoes_categorias": [(str(c.id), c.nome) for c in categorias],
        "opcoes_contas": [(str(c.id), c.nome) for c in contas],
        "opcoes_cartoes": [(str(c.id), c.nome) for c in cartoes],
        "opcoes_formas": opcoes_select(FormaPagamento),
    }


def _dados_form(db: Session, custo=None) -> dict[str, object]:
    if custo is None:
        return {
            "fornecedor_id": "",
            "fornecedor_texto": "",
            "categoria_id": "",
            "descricao": "",
            "valor": "",
            "dia_vencimento": str(hoje().day),
            "forma_pagamento": FormaPagamento.PIX.value,
            "conta_id": "",
            "cartao_id": "",
            "inicio": competencia(hoje()),
            "fim": "",
            "ativo": True,
        }
    forn = db.get(Fornecedor, custo.fornecedor_id)
    return {
        "fornecedor_id": str(custo.fornecedor_id),
        "fornecedor_texto": forn.nome if forn else "",
        "categoria_id": str(custo.categoria_id) if custo.categoria_id else "",
        "descricao": custo.descricao or "",
        "valor": centavos_input(custo.valor_cent),
        "dia_vencimento": str(custo.dia_vencimento),
        "forma_pagamento": custo.forma_pagamento,
        "conta_id": str(custo.conta_id) if custo.conta_id else "",
        "cartao_id": str(custo.cartao_id) if custo.cartao_id else "",
        "inicio": custo.inicio,
        "fim": custo.fim or "",
        "ativo": bool(custo.ativo),
    }


@router.get("")
def listar_custos_fixos(
    request: Request,
    q: str = Query(default=""),
    ativo: str = Query(default="ativos"),
    db: Session = Depends(get_db),
) -> Response:
    filtros = svc.CustosFixosFiltro(q=q, ativo=ativo)
    itens, resumo = svc.listar(db, filtros)
    return render(
        request,
        "custos_fixos/lista.html",
        {
            "titulo_pagina": "Custos Fixos",
            "itens": itens,
            "resumo": resumo,
            "filtros": filtros,
            "competencia_atual": competencia(hoje()),
        },
        parcial="custos_fixos/_tabela.html",
    )


@router.post("/gerar")
def gerar_pendencias_mes(db: Session = Depends(get_db)) -> Response:
    qtd = svc.gerar_custos_fixos(db)
    resp = Response(status_code=200)
    if qtd == 0:
        toast(resp, "Nenhuma despesa fixa pendente para gerar neste mês.", tipo="info")
    elif qtd == 1:
        toast(resp, "1 nova despesa fixa gerada com sucesso!", tipo="sucesso")
    else:
        toast(resp, f"{qtd} novas despesas fixas geradas com sucesso!", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.get("/novo")
def novo_custo_fixo(request: Request, db: Session = Depends(get_db)) -> Response:
    return render(
        request,
        "custos_fixos/_form.html",
        {
            "titulo_modal": "Novo custo fixo mensal",
            "acao": "/custos-fixos",
            "eh_edicao": False,
            "form": _dados_form(db),
            "erros": {},
            **_opcoes_formulario(db),
        },
    )


@router.post("")
def criar_custo_fixo(
    request: Request,
    fornecedor_id: str = Form(default=""),
    fornecedor_id_texto: str = Form(default=""),
    categoria_id: str = Form(default=""),
    descricao: str = Form(default=""),
    valor: str = Form(default=""),
    dia_vencimento: str = Form(default=""),
    forma_pagamento: str = Form(default="PIX"),
    conta_id: str = Form(default=""),
    cartao_id: str = Form(default=""),
    inicio: str = Form(default=""),
    fim: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form_dados = {
        "fornecedor_id": fornecedor_id,
        "fornecedor_texto": fornecedor_id_texto,
        "categoria_id": categoria_id,
        "descricao": descricao,
        "valor": valor,
        "dia_vencimento": dia_vencimento,
        "forma_pagamento": forma_pagamento,
        "conta_id": conta_id,
        "cartao_id": cartao_id,
        "inicio": inicio,
        "fim": fim,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.CustoFixoEntrada(
            fornecedor_id=fornecedor_id,
            fornecedor_nome=fornecedor_id_texto,
            categoria_id=categoria_id,
            descricao=descricao,
            valor_cent=valor,
            dia_vencimento=dia_vencimento,
            forma_pagamento=forma_pagamento,
            conta_id=conta_id,
            cartao_id=cartao_id,
            inicio=inicio,
            fim=fim,
            ativo=bool(ativo),
        )
        svc.criar(db, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "custos_fixos/_form.html",
            {
                "titulo_modal": "Novo custo fixo mensal",
                "acao": "/custos-fixos",
                "eh_edicao": False,
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                **_opcoes_formulario(db),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "custos_fixos/_form.html",
            {
                "titulo_modal": "Novo custo fixo mensal",
                "acao": "/custos-fixos",
                "eh_edicao": False,
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                **_opcoes_formulario(db),
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem="Custo fixo cadastrado com sucesso!",
        eventos={"atualizarLista": True},
    )


@router.get("/{custo_fixo_id}/editar")
def editar_custo_fixo(request: Request, custo_fixo_id: int, db: Session = Depends(get_db)) -> Response:
    custo = svc.obter(db, custo_fixo_id)
    return render(
        request,
        "custos_fixos/_form.html",
        {
            "titulo_modal": "Editar custo fixo",
            "acao": f"/custos-fixos/{custo.id}",
            "eh_edicao": True,
            "form": _dados_form(db, custo),
            "erros": {},
            **_opcoes_formulario(db),
        },
    )


@router.post("/{custo_fixo_id}")
def atualizar_custo_fixo(
    request: Request,
    custo_fixo_id: int,
    fornecedor_id: str = Form(default=""),
    fornecedor_id_texto: str = Form(default=""),
    categoria_id: str = Form(default=""),
    descricao: str = Form(default=""),
    valor: str = Form(default=""),
    dia_vencimento: str = Form(default=""),
    forma_pagamento: str = Form(default="PIX"),
    conta_id: str = Form(default=""),
    cartao_id: str = Form(default=""),
    inicio: str = Form(default=""),
    fim: str = Form(default=""),
    ativo: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    svc.obter(db, custo_fixo_id)
    form_dados = {
        "fornecedor_id": fornecedor_id,
        "fornecedor_texto": fornecedor_id_texto,
        "categoria_id": categoria_id,
        "descricao": descricao,
        "valor": valor,
        "dia_vencimento": dia_vencimento,
        "forma_pagamento": forma_pagamento,
        "conta_id": conta_id,
        "cartao_id": cartao_id,
        "inicio": inicio,
        "fim": fim,
        "ativo": bool(ativo),
    }
    try:
        entrada = svc.CustoFixoEntrada(
            fornecedor_id=fornecedor_id,
            fornecedor_nome=fornecedor_id_texto,
            categoria_id=categoria_id,
            descricao=descricao,
            valor_cent=valor,
            dia_vencimento=dia_vencimento,
            forma_pagamento=forma_pagamento,
            conta_id=conta_id,
            cartao_id=cartao_id,
            inicio=inicio,
            fim=fim,
            ativo=bool(ativo),
        )
        svc.atualizar(db, custo_fixo_id, entrada)
    except ValidationError as exc:
        return resposta_erro_formulario(
            request,
            "custos_fixos/_form.html",
            {
                "titulo_modal": "Editar custo fixo",
                "acao": f"/custos-fixos/{custo_fixo_id}",
                "eh_edicao": True,
                "form": form_dados,
                "erros": extrair_erros_pydantic(exc),
                **_opcoes_formulario(db),
            },
            mensagem_toast="Verifique os campos destacados.",
        )
    except RegraNegocioError as exc:
        return resposta_erro_formulario(
            request,
            "custos_fixos/_form.html",
            {
                "titulo_modal": "Editar custo fixo",
                "acao": f"/custos-fixos/{custo_fixo_id}",
                "eh_edicao": True,
                "form": form_dados,
                "erros": {exc.campo or "_geral": exc.mensagem},
                **_opcoes_formulario(db),
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem="Custo fixo atualizado! Alterações valem para as próximas competências.",
        eventos={"atualizarLista": True},
    )


@router.post("/{custo_fixo_id}/alternar-ativo")
def alternar_ativo_custo_fixo(custo_fixo_id: int, db: Session = Depends(get_db)) -> Response:
    custo = svc.alternar_ativo(db, custo_fixo_id)
    acao = "reativado" if custo.ativo else "desativado"
    resp = Response(status_code=200)
    toast(resp, f"Custo fixo {acao}.", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp


@router.post("/{custo_fixo_id}/excluir")
def excluir_custo_fixo(custo_fixo_id: int, db: Session = Depends(get_db)) -> Response:
    svc.excluir(db, custo_fixo_id)
    resp = Response(status_code=200)
    toast(resp, "Custo fixo excluído (despesas já geradas foram preservadas).", tipo="sucesso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    return resp
