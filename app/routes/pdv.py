"""Rotas do módulo PDV — ponto de venda ágil (PROJETO §8.3, §8.4, §9)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import CanalVenda, FormaPagamento
from app.erros import RegraNegocioError
from app.models import Config, ContaBancaria, Produto, Vendedor
from app.routes._pdv_parse import ler_payload_pdv, mensagem_erro_validacao, montar_venda_entrada
from app.services.parcelas import gerar_parcelas
from app.services.vendas import (
    FORMAS_RECEBIDO_PADRAO,
    calcular_totais,
    criar_venda,
    obter_venda_detalhada,
    proximo_numero_pedido_previa,
)
from app.util.datas import formatar_pedido, hoje
from app.util.dinheiro import brl
from app.web import adicionar_hx_trigger, centavos_input, opcoes_select, render, toast

router = APIRouter(prefix="/pdv", tags=["pdv"])


@router.get("")
def pagina_pdv(request: Request, db: Session = Depends(get_db)) -> Response:
    vendedores = list(
        db.execute(
            select(Vendedor).where(Vendedor.ativo == 1).order_by(func.norm(Vendedor.nome))
        ).scalars()
    )
    contas = list(
        db.execute(
            select(ContaBancaria).where(ContaBancaria.ativo == 1).order_by(func.norm(ContaBancaria.nome))
        ).scalars()
    )
    cfg_com = db.get(Config, "comissao_padrao")

    return render(
        request,
        "pdv/pagina.html",
        {
            "titulo_pagina": "PDV — Nova Venda",
            "vendedores": vendedores,
            "contas": contas,
            "formas_pagamento": opcoes_select(FormaPagamento),
            "canais_venda": opcoes_select(CanalVenda),
            "formas_recebido_padrao": sorted(FORMAS_RECEBIDO_PADRAO),
            "proximo_numero": proximo_numero_pedido_previa(db),
            "data_hoje": hoje().isoformat(),
            "comissao_padrao": cfg_com.valor if cfg_com else "31.25",
        },
    )


@router.get("/produtos.json")
def listar_produtos_json(db: Session = Depends(get_db)) -> JSONResponse:
    produtos = list(
        db.execute(
            select(Produto)
            .where(Produto.ativo == 1)
            .order_by(func.norm(Produto.nome), Produto.codigo)
        ).scalars()
    )
    from app.services.estoque_ambar import info_ambar_produto, mapa_saldos_ambar

    mapa_amb = mapa_saldos_ambar(db)
    payload = []
    for p in produtos:
        base, vol, saldo_ml, min_ml = info_ambar_produto(p.nome, mapa_amb)
        payload.append({
            "id": p.id, "codigo": p.codigo, "nome": p.nome,
            "inspiracao": p.inspiracao or "", "genero": p.genero,
            "preco_cent": p.preco_cent, "estoque": p.estoque, "estoque_minimo": p.estoque_minimo,
            "fragrancia_base": base, "volume_ml": vol, "saldo_ml": saldo_ml, "minimo_ml": min_ml,
        })
    return JSONResponse(content=payload)


@router.post("/calcular")
async def calcular_pdv(request: Request, db: Session = Depends(get_db)) -> Response:
    try:
        payload = await ler_payload_pdv(request)
        entrada = montar_venda_entrada(payload)

        if not entrada.itens:
            valor_ja_pago_vazio = max(0, int(payload.get("valor_ja_pago_cent") or 0))
            vazio = {
                "subtotal_cent": 0, "desconto_cent": 0, "frete_cent": 0, "total_cent": 0,
                "valor_ja_pago_cent": valor_ja_pago_vazio, "restante_cent": 0,
                "itens_subtotais": [], "parcelas_sugeridas": [],
                "custom_ok": True, "custom_diff_cent": 0, "custom_diff_msg": "",
            }
            return render(
                request,
                "pdv/_resumo_pagamento.html",
                {
                    "totais": None, "parcelas_sugeridas": [], "erro_calculo": None,
                    "custom_info": None, "calculo_json": json.dumps(vazio, ensure_ascii=False),
                },
            )

        prod_ids = {i.produto_id for i in entrada.itens}
        prods = {p.id: p for p in db.execute(select(Produto).where(Produto.id.in_(prod_ids))).scalars()}
        itens_ok = [
            it.model_copy(update={"preco_unit_cent": prods[it.produto_id].preco_cent})
            if it.preco_unit_cent is None and it.produto_id in prods
            else it
            for it in entrada.itens
        ]

        totais = calcular_totais(
            itens_ok,
            desconto_geral_cent=entrada.desconto_geral_cent,
            frete_cent=entrada.frete_cent,
            desconto_geral_pct=entrada.desconto_geral_pct,
        )
        data_base = (
            entrada.primeiro_vencimento
            or (entrada.data_venda[:10] if entrada.data_venda else hoje().isoformat())
        )
        valor_ja_pago_cent = max(0, int(payload.get("valor_ja_pago_cent") or 0))
        if valor_ja_pago_cent > totais.total_cent:
            msg_pago = (
                f"O total ({brl(totais.total_cent)}) é menor que o valor já pago ({brl(valor_ja_pago_cent)}). "
                "Estorne um pagamento antes de reduzir o valor."
            )
            calculo_err = {
                "subtotal_cent": totais.subtotal_cent, "desconto_cent": totais.desconto_cent,
                "frete_cent": totais.frete_cent, "total_cent": totais.total_cent,
                "valor_ja_pago_cent": valor_ja_pago_cent, "restante_cent": 0,
                "itens_subtotais": [brl(it.subtotal_cent) for it in totais.itens],
                "parcelas_sugeridas": [], "custom_ok": False, "erro": msg_pago,
            }
            return render(
                request,
                "pdv/_resumo_pagamento.html",
                {
                    "totais": totais, "parcelas_sugeridas": [], "erro_calculo": msg_pago,
                    "custom_info": None, "valor_ja_pago_cent": valor_ja_pago_cent, "restante_cent": 0,
                    "calculo_json": json.dumps(calculo_err, ensure_ascii=False),
                },
            )

        alvo_parcelas_cent = totais.total_cent - valor_ja_pago_cent
        if valor_ja_pago_cent > 0 and alvo_parcelas_cent == 0:
            sugeridas = []
        else:
            sugeridas = gerar_parcelas(alvo_parcelas_cent, entrada.qtd_parcelas, data_base, entrada.forma_pagamento)

        custom_info: dict[str, Any] | None = None
        custom_ok, custom_diff, custom_msg = True, 0, ""
        mostrar_status = bool(payload.get("mostrar_status_parcelas"))
        rotulo_alvo = "o saldo restante" if valor_ja_pago_cent > 0 else "o total"
        if entrada.parcelas_customizadas is not None:
            soma_custom = sum(p.valor_cent for p in entrada.parcelas_customizadas)
            custom_diff = alvo_parcelas_cent - soma_custom
            custom_ok = custom_diff == 0
            if custom_diff > 0:
                custom_msg = f"Faltam {brl(custom_diff)} para fechar {rotulo_alvo}."
            elif custom_diff < 0:
                custom_msg = f"Excede {rotulo_alvo} em {brl(abs(custom_diff))}."
            else:
                custom_msg = f"Soma das parcelas confere com {rotulo_alvo}."
            custom_info = {"ok": custom_ok, "diff_cent": custom_diff, "mensagem": custom_msg}
        elif mostrar_status:
            custom_msg = (
                "Pedido integralmente coberto pelas parcelas pagas."
                if valor_ja_pago_cent > 0 and alvo_parcelas_cent == 0
                else f"Soma das parcelas confere com {rotulo_alvo}."
            )
            custom_info = {"ok": True, "diff_cent": 0, "mensagem": custom_msg}

        calculo_json = {
            "subtotal_cent": totais.subtotal_cent,
            "desconto_cent": totais.desconto_cent,
            "frete_cent": totais.frete_cent,
            "total_cent": totais.total_cent,
            "valor_ja_pago_cent": valor_ja_pago_cent,
            "restante_cent": alvo_parcelas_cent,
            "itens_subtotais": [brl(it.subtotal_cent) for it in totais.itens],
            "parcelas_sugeridas": [
                {
                    "numero": p.numero,
                    "valor_cent": p.valor_cent,
                    "valor_input": centavos_input(p.valor_cent),
                    "valor_brl": brl(p.valor_cent),
                    "vencimento": p.vencimento,
                    "forma_pagamento": p.forma_pagamento,
                }
                for p in sugeridas
            ],
            "custom_ok": custom_ok,
            "custom_diff_cent": custom_diff,
            "custom_diff_msg": custom_msg,
        }
        return render(
            request,
            "pdv/_resumo_pagamento.html",
            {
                "totais": totais,
                "parcelas_sugeridas": sugeridas,
                "erro_calculo": None,
                "custom_info": custom_info,
                "valor_ja_pago_cent": valor_ja_pago_cent,
                "restante_cent": alvo_parcelas_cent,
                "calculo_json": json.dumps(calculo_json, ensure_ascii=False),
            },
        )
    except (RegraNegocioError, ValidationError, ValueError) as exc:
        msg = (
            exc.mensagem if isinstance(exc, RegraNegocioError)
            else (mensagem_erro_validacao(exc) if isinstance(exc, ValidationError) else str(exc))
        )
        return render(
            request,
            "pdv/_resumo_pagamento.html",
            {
                "totais": None, "parcelas_sugeridas": [], "erro_calculo": msg,
                "custom_info": None, "calculo_json": json.dumps({"erro": msg}, ensure_ascii=False),
            },
        )


@router.post("/finalizar")
async def finalizar_pdv(request: Request, db: Session = Depends(get_db)) -> Response:
    try:
        payload = await ler_payload_pdv(request)
        entrada = montar_venda_entrada(payload)
        venda = criar_venda(db, entrada)
    except RegraNegocioError as exc:
        resp = render(request, "pdv/_erro_finalizar.html", {"erro": exc.mensagem}, status=422)
        return toast(resp, exc.mensagem, tipo="erro")
    except ValidationError as exc:
        msg = mensagem_erro_validacao(exc)
        resp = render(request, "pdv/_erro_finalizar.html", {"erro": msg}, status=422)
        return toast(resp, msg, tipo="erro")

    detalhe = obter_venda_detalhada(db, venda.id)
    proximo = proximo_numero_pedido_previa(db)
    resp = render(
        request,
        "pdv/_modal_sucesso.html",
        {"detalhe": detalhe, "proximo_numero": proximo},
        status=200,
    )
    toast(resp, f"Venda {formatar_pedido(venda.numero)} registrada com sucesso!", tipo="sucesso")
    adicionar_hx_trigger(
        resp,
        "vendaFinalizada",
        {
            "venda_id": venda.id,
            "numero": venda.numero,
            "codigo": formatar_pedido(venda.numero),
            "proximo_numero": proximo,
            "proximo_codigo": formatar_pedido(proximo),
        },
    )
    return resp
