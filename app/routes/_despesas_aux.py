"""Helpers de consulta, paginação, opções e detalhe das rotas de Despesas."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, TipoDespesa
from app.models import CartaoCredito, CategoriaDespesa, ContaBancaria, Fornecedor
from app.services._validacao import LIMITE_PADRAO
from app.services.despesas import DespesasFiltro, obter_despesa_detalhada, obter_linha_despesa
from app.util.datas import hoje
from app.web import opcoes_select, render, toast

OPCOES_STATUS_PAGAMENTO: list[tuple[str, str]] = [
    ("TODOS", "Todos os status"),
    ("PENDENTE", "Pendente"),
    ("PARCIAL", "Parcial"),
    ("PAGO", "Pago"),
    ("ATRASADO", "Atrasado"),
    ("CANCELADO", "Cancelado"),
]

OPCOES_TIPO_DESPESA: list[tuple[str, str]] = [
    ("TODOS", "Todos os tipos"),
    (TipoDespesa.UNICA.value, "Única"),
    (TipoDespesa.PARCELADA.value, "Parcelada"),
    (TipoDespesa.FIXA.value, "Fixa (mensal)"),
    (TipoDespesa.COMISSAO.value, "Comissão"),
]


def erro_json_htmx(mensagem: str, status: int = 422) -> JSONResponse:
    resp = JSONResponse(status_code=status, content={"erro": mensagem})
    return toast(resp, mensagem, tipo="erro")  # type: ignore[return-value]


def parse_int_opcional(valor: str | None) -> int | None:
    txt = (valor or "").strip()
    if not txt:
        return None
    try:
        num = int(txt)
        return num if num > 0 else None
    except ValueError:
        return None


def url_proxima_pagina(filtros: DespesasFiltro, offset: int, total: int) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params: dict[str, object] = {"offset": proximo}
    if filtros.busca:
        params["q"] = filtros.busca
    if filtros.inicio:
        params["inicio"] = filtros.inicio
    if filtros.fim:
        params["fim"] = filtros.fim
    if filtros.status_pagamento and filtros.status_pagamento != "TODOS":
        params["status_pagamento"] = filtros.status_pagamento
    if filtros.tipo and filtros.tipo != "TODOS":
        params["tipo"] = filtros.tipo
    if filtros.categoria_id:
        params["categoria_id"] = filtros.categoria_id
    if filtros.fornecedor_id:
        params["fornecedor_id"] = filtros.fornecedor_id
    if filtros.cartao_id:
        params["cartao_id"] = filtros.cartao_id
    return f"/despesas/linhas?{urlencode(params)}"


def listar_opcoes_filtros(db: Session) -> dict[str, Any]:
    categorias = list(
        db.execute(
            select(CategoriaDespesa).order_by(CategoriaDespesa.ativo.desc(), func.norm(CategoriaDespesa.nome))
        ).scalars()
    )
    fornecedores = list(
        db.execute(select(Fornecedor).order_by(Fornecedor.ativo.desc(), func.norm(Fornecedor.nome))).scalars()
    )
    cartoes = list(
        db.execute(select(CartaoCredito).order_by(CartaoCredito.ativo.desc(), func.norm(CartaoCredito.nome))).scalars()
    )
    contas = list(
        db.execute(select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))).scalars()
    )
    return {
        "categorias": categorias,
        "fornecedores": fornecedores,
        "cartoes": cartoes,
        "contas_ativas": contas,
    }


def opcoes_formulario_despesa(db: Session) -> dict[str, Any]:
    categorias = list(
        db.execute(
            select(CategoriaDespesa).where(CategoriaDespesa.ativo == 1).order_by(func.norm(CategoriaDespesa.nome))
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
    opcoes_cartoes = [
        (
            str(c.id),
            f"{c.nome} (fecha {c.dia_fechamento} / vence {c.dia_vencimento})"
            if c.dia_fechamento and c.dia_vencimento
            else c.nome,
        )
        for c in cartoes
    ]
    return {
        "opcoes_categorias": [(str(c.id), c.nome) for c in categorias],
        "opcoes_contas": [(str(c.id), c.nome) for c in contas],
        "opcoes_cartoes": opcoes_cartoes,
        "opcoes_formas": opcoes_select(FormaPagamento),
    }


def render_detalhe_com_linha(
    request: Request,
    db: Session,
    despesa_id: int,
    *,
    incluir_linha_oob: bool = False,
    em_painel: bool | None = None,
) -> Response:
    detalhe = obter_despesa_detalhada(db, despesa_id)
    linha_oob = obter_linha_despesa(db, despesa_id) if incluir_linha_oob else None
    eh_painel = (
        em_painel
        if em_painel is not None
        else request.headers.get("HX-Target", "").strip() == "despesa-detalhe-painel"
    )
    alvo = "#despesa-detalhe-painel" if eh_painel else "#offcanvas-conteudo"
    return render(
        request,
        "despesas/_detalhe.html",
        {
            "detalhe": detalhe,
            "linha_oob": linha_oob,
            "hoje_iso": hoje().isoformat(),
            "alvo_detalhe": alvo,
            "em_painel": eh_painel,
            "selecionado_id": despesa_id if eh_painel else None,
        },
    )


def contexto_detalhe_inicial(
    db: Session, itens: list[dict[str, Any]], selecionado_raw: str = ""
) -> dict[str, Any]:
    sel_id = parse_int_opcional(selecionado_raw)
    ids = [it["despesa"].id for it in itens]
    alvo_id = sel_id if (sel_id in ids) else (ids[0] if ids else None)
    base = {"alvo_detalhe": "#despesa-detalhe-painel", "em_painel": True, "hoje_iso": hoje().isoformat()}
    if alvo_id is None:
        return {"selecionado_id": None, "detalhe": None, **base}
    return {"selecionado_id": alvo_id, "detalhe": obter_despesa_detalhada(db, alvo_id), **base}
