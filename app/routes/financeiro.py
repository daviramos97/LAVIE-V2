"""Rotas do módulo Financeiro (Pagar, Receber, Fluxo de Caixa, Previsão e ações em parcelas)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import TipoDespesa
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import CartaoCredito, ContaBancaria, Despesa, Parcela
from app.services import custos_fixos as svc_fixos
from app.services import financeiro as svc_fin
from app.services import parcelas as svc_parc
from app.services._validacao import LIMITE_PADRAO
from app.util.datas import hoje
from app.util.dinheiro import brl
from app.web import (
    acao_desfazer,
    adicionar_hx_trigger,
    fechar_modal,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/financeiro", tags=["financeiro"])


def _int_opcional(valor: str | None) -> int | None:
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return int(texto)
    except ValueError:
        return None


def _contas_opcoes(db: Session) -> list[ContaBancaria]:
    return list(
        db.execute(
            select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))
        ).scalars()
    )


def _cartoes_opcoes(db: Session) -> list[CartaoCredito]:
    return list(
        db.execute(
            select(CartaoCredito).order_by(CartaoCredito.ativo.desc(), func.norm(CartaoCredito.nome))
        ).scalars()
    )


def _url_proxima_parcelas(
    base_url: str,
    filtros: svc_fin.ParcelasFinanceiroFiltro,
    offset: int,
    total: int,
) -> str | None:
    proximo = offset + LIMITE_PADRAO
    if proximo >= total:
        return None
    params = {
        "status": filtros.status,
        "inicio": filtros.inicio,
        "fim": filtros.fim,
        "busca": filtros.busca,
        "conta_id": filtros.conta_id or "",
        "cartao_id": filtros.cartao_id or "",
        "offset": proximo,
    }
    qs = urlencode({k: v for k, v in params.items() if v != ""})
    return f"{base_url}/linhas?{qs}"


def _montar_filtro_parcelas(
    status: str,
    inicio: str,
    fim: str,
    busca: str,
    conta_id: str,
    cartao_id: str = "",
) -> svc_fin.ParcelasFinanceiroFiltro:
    return svc_fin.normalizar_filtro_parcelas(
        svc_fin.ParcelasFinanceiroFiltro(
            status=status,
            inicio=inicio,
            fim=fim,
            busca=busca,
            conta_id=_int_opcional(conta_id),
            cartao_id=_int_opcional(cartao_id),
        )
    )


@router.get("/pagar")
def contas_pagar(
    request: Request,
    status: str = Query(default="ABERTAS"),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    busca: str = Query(default=""),
    conta_id: str = Query(default=""),
    cartao_id: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    svc_fixos.gerar_custos_fixos(db)
    filtros = _montar_filtro_parcelas(status, inicio, fim, busca, conta_id, cartao_id)
    itens, total, resumo = svc_fin.contas_a_pagar(db, filtros, offset=0, limite=LIMITE_PADRAO)
    return render(
        request,
        "financeiro/pagar.html",
        {
            "titulo_pagina": "Contas a Pagar",
            "tipo_tela": "PAGAR",
            "url_base": "/financeiro/pagar",
            "itens": itens,
            "total": total,
            "resumo": resumo,
            "filtros": filtros,
            "opcoes_status": svc_fin.STATUS_FILTRO_PARCELAS,
            "contas_ativas": _contas_opcoes(db),
            "cartoes": _cartoes_opcoes(db),
            "hoje_iso": hoje().isoformat(),
            "url_proxima": _url_proxima_parcelas("/financeiro/pagar", filtros, 0, total),
        },
        parcial="financeiro/_parcelas_tabela.html",
    )


@router.get("/pagar/linhas")
def linhas_pagar(
    request: Request,
    status: str = Query(default="ABERTAS"),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    busca: str = Query(default=""),
    conta_id: str = Query(default=""),
    cartao_id: str = Query(default=""),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _montar_filtro_parcelas(status, inicio, fim, busca, conta_id, cartao_id)
    itens, total, _ = svc_fin.contas_a_pagar(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "financeiro/_parcelas_linhas.html",
        {
            "tipo_tela": "PAGAR",
            "itens": itens,
            "url_proxima": _url_proxima_parcelas("/financeiro/pagar", filtros, offset, total),
        },
    )


@router.get("/receber")
def contas_receber(
    request: Request,
    status: str = Query(default="ABERTAS"),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    busca: str = Query(default=""),
    conta_id: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _montar_filtro_parcelas(status, inicio, fim, busca, conta_id)
    itens, total, resumo = svc_fin.contas_a_receber(db, filtros, offset=0, limite=LIMITE_PADRAO)
    return render(
        request,
        "financeiro/receber.html",
        {
            "titulo_pagina": "Contas a Receber",
            "tipo_tela": "RECEBER",
            "url_base": "/financeiro/receber",
            "itens": itens,
            "total": total,
            "resumo": resumo,
            "filtros": filtros,
            "opcoes_status": svc_fin.STATUS_FILTRO_PARCELAS,
            "contas_ativas": _contas_opcoes(db),
            "hoje_iso": hoje().isoformat(),
            "url_proxima": _url_proxima_parcelas("/financeiro/receber", filtros, 0, total),
        },
        parcial="financeiro/_parcelas_tabela.html",
    )


@router.get("/receber/linhas")
def linhas_receber(
    request: Request,
    status: str = Query(default="ABERTAS"),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    busca: str = Query(default=""),
    conta_id: str = Query(default=""),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Response:
    filtros = _montar_filtro_parcelas(status, inicio, fim, busca, conta_id)
    itens, total, _ = svc_fin.contas_a_receber(db, filtros, offset=offset, limite=LIMITE_PADRAO)
    return render(
        request,
        "financeiro/_parcelas_linhas.html",
        {
            "tipo_tela": "RECEBER",
            "itens": itens,
            "url_proxima": _url_proxima_parcelas("/financeiro/receber", filtros, offset, total),
        },
    )


def _sugerir_conta_parcela(db: Session, parcela: Parcela) -> int | None:
    if parcela.conta_id:
        return parcela.conta_id
    if parcela.despesa_id:
        desp = db.get(Despesa, parcela.despesa_id)
        if desp:
            if desp.cartao_id:
                cartao = db.get(CartaoCredito, desp.cartao_id)
                if cartao and cartao.conta_pagamento_id:
                    return cartao.conta_pagamento_id
            if desp.conta_id:
                return desp.conta_id
    return None


def _pode_alterar_valor_parcela(db: Session, parcela: Parcela) -> bool:
    if parcela.despesa_id is None:
        return False
    desp = db.get(Despesa, parcela.despesa_id)
    return desp is not None and desp.tipo != TipoDespesa.COMISSAO.value


@router.get("/parcelas/{parcela_id}/pagar")
def modal_pagar_parcela(request: Request, parcela_id: int, db: Session = Depends(get_db)) -> Response:
    parcela = db.get(Parcela, parcela_id)
    if parcela is None:
        raise NaoEncontradoError("Parcela não encontrada.")
    return render(
        request,
        "financeiro/_modal_pagar_parcela.html",
        {
            "parcela": parcela,
            "eh_receber": parcela.venda_id is not None,
            "pode_alterar_valor": _pode_alterar_valor_parcela(db, parcela),
            "valor_pago": brl(parcela.valor_cent),
            "pago_em": hoje().isoformat(),
            "conta_id": _sugerir_conta_parcela(db, parcela),
            "contas_ativas": _contas_opcoes(db),
            "erro": "",
        },
    )


@router.post("/parcelas/{parcela_id}/pagar")
def confirmar_pagar_parcela(
    request: Request,
    parcela_id: int,
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    valor_pago: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    cid = _int_opcional(conta_id)
    antes = db.get(Parcela, parcela_id)
    val_ant = int(antes.valor_cent) if antes is not None else None
    try:
        valor_cent = svc_parc.parse_valor_pago_opcional(valor_pago)
        parcela = svc_parc.marcar_paga(
            db, parcela_id, pago_em=pago_em or None, conta_id=cid, valor_cent=valor_cent
        )
    except RegraNegocioError as exc:
        parcela_atual = db.get(Parcela, parcela_id)
        if parcela_atual is None:
            raise
        return resposta_erro_formulario(
            request,
            "financeiro/_modal_pagar_parcela.html",
            {
                "parcela": parcela_atual,
                "eh_receber": parcela_atual.venda_id is not None,
                "pode_alterar_valor": _pode_alterar_valor_parcela(db, parcela_atual),
                "valor_pago": valor_pago or brl(parcela_atual.valor_cent),
                "pago_em": pago_em or hoje().isoformat(),
                "conta_id": cid,
                "contas_ativas": _contas_opcoes(db),
                "erro": exc.mensagem,
            },
            mensagem_toast=exc.mensagem,
        )

    msg = "Recebimento registrado!" if parcela.venda_id else f"Pagamento registrado ({brl(parcela.valor_cent)})!"
    dados_undo = {"valor_anterior_cent": str(val_ant)} if val_ant is not None and val_ant != parcela.valor_cent else None
    acao = acao_desfazer(f"/financeiro/parcelas/{parcela_id}/estornar", dados=dados_undo)
    return fechar_modal(
        mensagem=msg, acao=acao,
        eventos={"atualizarLista": True, "atualizarPrevisao": True, "atualizarOffcanvas": True},
    )


@router.post("/parcelas/{parcela_id}/estornar")
def estornar_parcela_route(
    parcela_id: int,
    valor_anterior_cent: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    val_ant = int(valor_anterior_cent) if valor_anterior_cent.strip().isdigit() else None
    svc_parc.estornar_pagamento(db, parcela_id, valor_cent=val_ant)
    resp = Response(status_code=200)
    toast(resp, "Pagamento estornado. Parcela voltou para pendente.", tipo="aviso")
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarPrevisao", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", True)
    return resp


@router.post("/parcelas/pagar-lote")
def pagar_parcelas_lote_route(
    parcela_ids: list[int] = Form(default=[]),
    pago_em: str = Form(default=""),
    conta_id: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    atualizadas = svc_parc.pagar_em_lote(
        db,
        parcela_ids,
        pago_em=pago_em or None,
        conta_id=_int_opcional(conta_id),
    )
    resp = Response(status_code=200)
    acao = acao_desfazer("/despesas/lote/estornar", dados={"parcela_ids": [str(p.id) for p in atualizadas]})
    toast(resp, f"{len(atualizadas)} parcela(s) marcada(s) como paga(s)!", tipo="sucesso", acao=acao)
    adicionar_hx_trigger(resp, "atualizarLista", True)
    adicionar_hx_trigger(resp, "atualizarPrevisao", True)
    adicionar_hx_trigger(resp, "atualizarOffcanvas", True)
    adicionar_hx_trigger(resp, "limparSelecaoParcelas", True)
    return resp


@router.get("/fluxo")
def fluxo_caixa(
    request: Request,
    visao: str = Query(default="REALIZADO"),
    agrupamento: str = Query(default="LINHA"),
    inicio: str = Query(default=""),
    fim: str = Query(default=""),
    conta_id: str = Query(default=""),
    db: Session = Depends(get_db),
) -> Response:
    visao_norm = visao.strip().upper()
    if visao_norm not in ("REALIZADO", "PREVISTO"):
        visao_norm = "REALIZADO"
    agrup_norm = agrupamento.strip().upper()
    if agrup_norm not in ("LINHA", "DIARIO"):
        agrup_norm = "LINHA"

    cid = _int_opcional(conta_id)
    dados = svc_fin.fluxo_de_caixa(db, inicio=inicio or None, fim=fim or None, conta_id=cid)
    return render(
        request,
        "financeiro/fluxo.html",
        {
            "titulo_pagina": "Fluxo de Caixa",
            "dados": dados,
            "visao": visao_norm,
            "agrupamento": agrup_norm,
            "bloco": dados["realizado"] if visao_norm == "REALIZADO" else dados["previsto"],
            "contas": _contas_opcoes(db),
            "conta_id": cid,
        },
        parcial="financeiro/_fluxo_conteudo.html",
    )


@router.get("/previsao")
def previsao_mensal_route(
    request: Request,
    meses_futuros: int = Query(default=6, ge=1, le=24),
    db: Session = Depends(get_db),
) -> Response:
    svc_fixos.gerar_custos_fixos(db)
    dados = svc_fin.previsao_mensal(db, meses_futuros=meses_futuros)
    return render(
        request,
        "financeiro/previsao.html",
        {
            "titulo_pagina": "Previsão Mensal",
            "dados": dados,
            "meses_futuros": meses_futuros,
            "hoje_iso": hoje().isoformat(),
        },
        parcial="financeiro/_previsao_conteudo.html",
    )
