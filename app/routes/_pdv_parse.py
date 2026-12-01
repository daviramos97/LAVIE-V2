"""Parsers de entrada HTTP do PDV (JSON ou formulário) para VendaEntrada."""

from __future__ import annotations

import json
from typing import Any

from fastapi import Request
from pydantic import ValidationError

from app.enums import FormaPagamento
from app.erros import RegraNegocioError
from app.services._validacao import converter_centavos, extrair_erros_pydantic
from app.services.parcelas import ParcelaItem
from app.services.vendas import ItemVendaEntrada, VendaEdicaoEntrada, VendaEntrada


async def ler_payload_pdv(request: Request) -> dict[str, Any]:
    tipo = (request.headers.get("content-type") or "").lower()
    if "application/json" in tipo:
        try:
            corpo = await request.json()
        except Exception as exc:
            raise RegraNegocioError("Corpo JSON inválido.") from exc
        if not isinstance(corpo, dict):
            raise RegraNegocioError("Formato de dados inválido.")
        return corpo

    form = await request.form()
    if "payload" in form and str(form.get("payload") or "").strip():
        try:
            corpo = json.loads(str(form["payload"]))
        except json.JSONDecodeError as exc:
            raise RegraNegocioError("Dados do pedido inválidos.") from exc
        if not isinstance(corpo, dict):
            raise RegraNegocioError("Formato de dados inválido.")
        return corpo
    return dict(form)


def _eh_tipo_percentual(tipo: Any) -> bool:
    return str(tipo or "").strip().upper() in ("%", "PCT", "PERCENTUAL")


def _parse_itens(brutos: Any) -> list[ItemVendaEntrada]:
    if not brutos:
        return []
    if not isinstance(brutos, list):
        raise RegraNegocioError("Lista de itens inválida.", campo="itens")

    itens: list[ItemVendaEntrada] = []
    for raw in brutos:
        if not isinstance(raw, dict):
            raise RegraNegocioError("Item inválido na lista.", campo="itens")
        preco = raw.get("preco_unit_cent")
        if preco is None or preco == "":
            preco = raw.get("preco_unit")

        desc_cent: Any = raw.get("desconto_cent", 0)
        desc_pct: Any = raw.get("desconto_pct")
        if "desconto_valor" in raw and str(raw.get("desconto_valor") or "").strip():
            if _eh_tipo_percentual(raw.get("desconto_tipo")):
                desc_pct = raw.get("desconto_valor")
                desc_cent = 0
            else:
                desc_cent = raw.get("desconto_valor")
                desc_pct = None

        itens.append(
            ItemVendaEntrada(
                produto_id=raw.get("produto_id"),
                quantidade=raw.get("quantidade", 1),
                preco_unit_cent=preco,
                desconto_cent=desc_cent,
                desconto_pct=desc_pct,
            )
        )
    return itens


def _parse_parcelas_customizadas(brutas: Any, forma_padrao: str) -> list[ParcelaItem] | None:
    if not brutas:
        return None
    if not isinstance(brutas, list):
        return None

    resultado: list[ParcelaItem] = []
    for idx, raw in enumerate(brutas, start=1):
        if not isinstance(raw, dict):
            raise RegraNegocioError(f"Parcela {idx} inválida.", campo="parcelas")
        val_bruto = raw.get("valor_cent")
        if val_bruto is None or val_bruto == "":
            val_bruto = raw.get("valor", "0,00")
        try:
            valor_cent = converter_centavos(val_bruto, padrao_zero=True)
        except ValueError as exc:
            raise RegraNegocioError(f"Valor inválido na parcela {idx}.", campo="parcelas") from exc

        resultado.append(
            ParcelaItem(
                numero=idx,
                total_parcelas=len(brutas),
                valor_cent=valor_cent,
                vencimento=str(raw.get("vencimento") or "").strip(),
                forma_pagamento=str(raw.get("forma_pagamento") or forma_padrao).strip().upper(),
            )
        )
    return resultado


def montar_venda_entrada(payload: dict[str, Any]) -> VendaEntrada:
    desc_geral_cent: Any = payload.get("desconto_geral_cent", 0)
    desc_geral_pct: Any = payload.get("desconto_geral_pct")
    if "desconto_geral_valor" in payload and str(payload.get("desconto_geral_valor") or "").strip():
        if _eh_tipo_percentual(payload.get("desconto_geral_tipo")):
            desc_geral_pct = payload.get("desconto_geral_valor")
            desc_geral_cent = 0
        else:
            desc_geral_cent = payload.get("desconto_geral_valor")
            desc_geral_pct = None

    frete = payload.get("frete_cent")
    if frete is None or frete == "":
        frete = payload.get("frete", 0)

    forma = str(payload.get("forma_pagamento") or FormaPagamento.PIX.value).strip().upper()
    recebido_raw = payload.get("recebido_agora", False)
    recebido = (
        recebido_raw
        if isinstance(recebido_raw, bool)
        else str(recebido_raw).strip().lower() in ("1", "true", "on", "sim")
    )

    taxa_raw = payload.get("taxa_plataforma_cent")
    if taxa_raw is None or taxa_raw == "":
        taxa_raw = payload.get("taxa_plataforma", 0)

    return VendaEntrada(
        data_venda=payload.get("data_venda"),
        cliente_id=payload.get("cliente_id"),
        cliente_nome=payload.get("cliente_nome"),
        vendedor_id=payload.get("vendedor_id"),
        percentual_comissao=payload.get("percentual_comissao"),
        itens=_parse_itens(payload.get("itens")),
        desconto_geral_cent=desc_geral_cent,
        desconto_geral_pct=desc_geral_pct,
        frete_cent=frete,
        forma_pagamento=forma,
        qtd_parcelas=payload.get("qtd_parcelas", 1),
        primeiro_vencimento=payload.get("primeiro_vencimento"),
        parcelas_customizadas=_parse_parcelas_customizadas(payload.get("parcelas_customizadas"), forma),
        recebido_agora=recebido,
        conta_id=payload.get("conta_id"),
        observacoes=payload.get("observacoes"),
        canal=payload.get("canal") or "PRESENCIAL",
        pedido_externo=payload.get("pedido_externo"),
        taxa_plataforma_cent=taxa_raw,
    )


def montar_venda_edicao_entrada(payload: dict[str, Any]) -> VendaEdicaoEntrada:
    """Converte payload de edição de pedido em VendaEdicaoEntrada (reutilizando o parser do PDV)."""
    if "itens" not in payload and set(payload.keys()).issubset({"observacoes", "status_entrega"}):
        campos: dict[str, Any] = {}
        if "observacoes" in payload:
            campos["observacoes"] = payload.get("observacoes")
        if "status_entrega" in payload and str(payload.get("status_entrega") or "").strip():
            campos["status_entrega"] = payload.get("status_entrega")
        return VendaEdicaoEntrada.model_validate(campos)

    base = montar_venda_entrada(payload)
    dados = base.model_dump()
    if "itens" not in payload:
        dados["itens"] = None
    if "status_entrega" in payload and str(payload.get("status_entrega") or "").strip():
        dados["status_entrega"] = payload.get("status_entrega")
    return VendaEdicaoEntrada.model_validate(dados)


def mensagem_erro_validacao(exc: ValidationError) -> str:
    erros = extrair_erros_pydantic(exc)
    return next(iter(erros.values()), "Verifique os dados informados.")
