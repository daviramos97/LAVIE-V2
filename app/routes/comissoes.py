"""Rotas do módulo Comissões (/comissoes)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.models import FechamentoComissao, Vendedor
from app.services import comissoes as svc
from app.services._custos_fixos_modelos import validar_competencia
from app.services._financeiro_modelos import MESES_PT
from app.util.datas import competencia as extrair_competencia, hoje
from app.web import (
    adicionar_hx_trigger,
    fechar_modal,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/comissoes", tags=["comissoes"])


def _int_opcional(valor: str | None) -> int | None:
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return int(texto)
    except ValueError:
        return None


def _resolver_competencia(comp: str, mes: str, ano: str) -> tuple[str, int, int]:
    hoje_dt = hoje()
    if comp.strip():
        try:
            comp_ok = validar_competencia(comp)
            a_s, m_s = comp_ok.split("-")
            return comp_ok, int(m_s), int(a_s)
        except RegraNegocioError:
            pass
    mes_int = _int_opcional(mes) or hoje_dt.month
    ano_int = _int_opcional(ano) or hoje_dt.year
    if not (1 <= mes_int <= 12):
        mes_int = hoje_dt.month
    if not (2000 <= ano_int <= 2100):
        ano_int = hoje_dt.year
    return f"{ano_int:04d}-{mes_int:02d}", mes_int, ano_int


def _anos_disponiveis(db: Session, ano_ref: int) -> list[int]:
    anos_db = {
        int(a)
        for a in db.execute(
            select(func.distinct(func.substr(FechamentoComissao.competencia, 1, 4)))
        ).scalars()
        if a and a.isdigit()
    }
    anos_db.update({ano_ref, hoje().year, hoje().year - 1})
    return sorted(anos_db, reverse=True)


def _vendedores_filtro(db: Session) -> list[Vendedor]:
    return list(
        db.execute(
            select(Vendedor).order_by(Vendedor.ativo.desc(), func.norm(Vendedor.nome))
        ).scalars()
    )


@router.get("")
def pagina_comissoes(
    request: Request,
    competencia: str = Query(default=""),
    mes: str = Query(default=""),
    ano: str = Query(default=""),
    aba: str = Query(default="resumo"),
    vendedor_id: str = Query(default=""),
    ano_hist: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    comp, mes_num, ano_num = _resolver_competencia(competencia, mes, ano)
    aba_norm = "historico" if aba.strip().lower() == "historico" else "resumo"
    vid = _int_opcional(vendedor_id)
    ano_h = _int_opcional(ano_hist)

    dados_resumo = svc.resumo_vendedores_competencia(db, comp)
    if vid is not None:
        dados_resumo["vendedores"] = [
            v for v in dados_resumo["vendedores"] if v["vendedor_id"] == vid
        ]

    fechamentos = svc.listar_fechamentos(db, vendedor_id=vid, ano=ano_h)
    parcial = "comissoes/_historico.html" if aba_norm == "historico" else "comissoes/_resumo.html"

    return render(
        request,
        "comissoes/pagina.html",
        {
            "titulo_pagina": "Comissões",
            "aba": aba_norm,
            "competencia": comp,
            "mes": mes_num,
            "ano": ano_num,
            "meses_opcoes": [(i, MESES_PT[i]) for i in range(1, 13)],
            "anos_opcoes": _anos_disponiveis(db, ano_num),
            "dados": dados_resumo,
            "fechamentos": fechamentos,
            "vendedores_todos": _vendedores_filtro(db),
            "vendedor_id": vid,
            "ano_hist": ano_h,
            "competencia_hoje": extrair_competencia(hoje()),
        },
        parcial=parcial,
    )


@router.get("/historico")
def historico_comissoes(
    request: Request,
    vendedor_id: str = Query(default=""),
    ano_hist: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    vid = _int_opcional(vendedor_id)
    ano_h = _int_opcional(ano_hist)
    fechamentos = svc.listar_fechamentos(db, vendedor_id=vid, ano=ano_h)
    return render(
        request,
        "comissoes/_historico.html",
        {
            "fechamentos": fechamentos,
            "vendedor_id": vid,
            "ano_hist": ano_h,
        },
    )


@router.get("/previa/{vendedor_id}")
def previa_vendedor(
    request: Request,
    vendedor_id: int,
    competencia: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    comp = competencia.strip() or extrair_competencia(hoje())
    dados = svc.previa_comissao(db, vendedor_id, comp)
    return render(
        request,
        "comissoes/_modal_previa.html",
        {
            "previa": dados,
            "vencimento": hoje().isoformat(),
            "observacao": "",
            "erro": "",
        },
    )


@router.post("/fechar")
def fechar_comissao_route(
    request: Request,
    vendedor_id: int = Form(...),
    competencia: str = Form(...),
    vencimento: str = Form(default=""),
    observacao: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    try:
        fech = svc.fechar_comissao(
            db,
            vendedor_id=vendedor_id,
            competencia=competencia,
            vencimento=vencimento or None,
            observacao=observacao or None,
        )
    except RegraNegocioError as exc:
        dados = svc.previa_comissao(db, vendedor_id, competencia)
        return resposta_erro_formulario(
            request,
            "comissoes/_modal_previa.html",
            {
                "previa": dados,
                "vencimento": vencimento or hoje().isoformat(),
                "observacao": observacao,
                "erro": exc.mensagem,
            },
            mensagem_toast=exc.mensagem,
        )

    return fechar_modal(
        mensagem=f"Comissão fechada ({fech.competencia}) e despesa gerada com sucesso!",
        eventos={"atualizarComissoes": True},
    )


@router.post("/fechamentos/{fechamento_id}/reabrir")
def reabrir_comissao_route(
    fechamento_id: int,
    confirmar_se_paga: str | None = Form(default=None),
    confirmacao_numero: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    confirmado = bool(confirmar_se_paga) or confirmacao_numero.strip().upper() == "REABRIR"
    svc.reabrir_comissao(db, fechamento_id, confirmar_se_paga=confirmado)
    resp = Response(status_code=200)
    toast(resp, "Fechamento reaberto. As vendas voltaram a ficar disponíveis.", tipo="aviso")
    adicionar_hx_trigger(resp, "atualizarComissoes", True)
    return resp
