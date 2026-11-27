"""Helpers de formulário, prévia de parcelas e parsing das rotas de Despesas."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusParcela, TipoDespesa
from app.erros import RegraNegocioError
from app.routes._despesas_aux import opcoes_formulario_despesa
from app.services._validacao import converter_centavos, extrair_erros_pydantic
from app.services.despesas import DespesaEdicaoEntrada, DespesaEntrada, obter_despesa_detalhada
from app.services.parcelas import ParcelaItem, gerar_parcelas, validar_parcelas
from app.util.datas import hoje
from app.util.dinheiro import brl
from app.web import centavos_input, opcoes_select


def extrair_parcelas_customizadas(form_multi: Any) -> list[ParcelaItem] | None:
    """Lê campos parcela_valor[], parcela_vencimento[], parcela_forma[] do formulário."""
    valores = form_multi.getlist("parcela_valor")
    vencimentos = form_multi.getlist("parcela_vencimento")
    formas = form_multi.getlist("parcela_forma")
    if not valores:
        return None
    itens: list[ParcelaItem] = []
    n = len(valores)
    for idx in range(n):
        val_txt = str(valores[idx] or "").strip()
        venc_txt = str(vencimentos[idx] if idx < len(vencimentos) else "").strip()
        forma_txt = str(formas[idx] if idx < len(formas) else FormaPagamento.PIX.value).strip()
        try:
            cent = converter_centavos(val_txt, padrao_zero=False)
        except ValueError as exc:
            raise RegraNegocioError(f"Valor inválido na parcela {idx + 1}.", campo="parcelas") from exc
        itens.append(
            ParcelaItem(
                numero=idx + 1,
                total_parcelas=n,
                valor_cent=cent,
                vencimento=venc_txt,
                forma_pagamento=forma_txt or FormaPagamento.PIX.value,
            )
        )
    return itens


def montar_previa_parcelas(
    *,
    valor_str: str,
    qtd_parcelas: int,
    primeiro_vencimento: str,
    forma_pagamento: str,
    valor_ja_pago_cent: int = 0,
    parcelas_customizadas: list[ParcelaItem] | None = None,
) -> dict[str, Any]:
    """Calcula prévia de parcelas 100% no servidor (zero cálculo monetário em JS)."""
    formas = opcoes_select(FormaPagamento)
    try:
        total_cent = converter_centavos(valor_str, padrao_zero=True)
    except ValueError:
        return {
            "parcelas": [], "erro_parcelas": "Informe um valor válido para calcular as parcelas.",
            "soma_cent": 0, "esperado_cent": 0, "diferenca_cent": 0, "opcoes_formas": formas,
        }

    esperado = total_cent - max(0, valor_ja_pago_cent)
    if esperado < 0:
        return {
            "parcelas": [],
            "erro_parcelas": f"O valor ({brl(total_cent)}) é menor que o valor já pago ({brl(valor_ja_pago_cent)}).",
            "soma_cent": 0, "esperado_cent": esperado, "diferenca_cent": esperado, "opcoes_formas": formas,
        }
    if esperado == 0 and valor_ja_pago_cent > 0:
        return {
            "parcelas": [], "erro_parcelas": "", "soma_cent": 0,
            "esperado_cent": 0, "diferenca_cent": 0, "opcoes_formas": formas,
        }

    if parcelas_customizadas is not None:
        soma = sum(p.valor_cent for p in parcelas_customizadas)
        erro = ""
        try:
            validar_parcelas(parcelas_customizadas, esperado)
        except RegraNegocioError as exc:
            erro = exc.mensagem
        return {
            "parcelas": [
                {
                    "numero": p.numero, "valor": centavos_input(p.valor_cent),
                    "vencimento": p.vencimento, "forma_pagamento": p.forma_pagamento,
                }
                for p in parcelas_customizadas
            ],
            "erro_parcelas": erro, "soma_cent": soma, "esperado_cent": esperado,
            "diferenca_cent": esperado - soma, "opcoes_formas": formas,
        }

    venc_base = primeiro_vencimento.strip() or hoje().isoformat()
    try:
        date.fromisoformat(venc_base[:10])
    except ValueError:
        venc_base = hoje().isoformat()

    n = max(1, min(120, qtd_parcelas))
    geradas = gerar_parcelas(esperado, n, venc_base, forma_pagamento or FormaPagamento.PIX.value)
    return {
        "parcelas": [
            {
                "numero": p.numero, "valor": centavos_input(p.valor_cent),
                "vencimento": p.vencimento, "forma_pagamento": p.forma_pagamento,
            }
            for p in geradas
        ],
        "erro_parcelas": "", "soma_cent": sum(p.valor_cent for p in geradas),
        "esperado_cent": esperado, "diferenca_cent": 0, "opcoes_formas": formas,
    }


def contexto_form_nova(
    db: Session,
    form: dict[str, Any] | None = None,
    erros: dict[str, str] | None = None,
) -> dict[str, Any]:
    hoje_iso = hoje().isoformat()
    dados = form or {
        "tipo": TipoDespesa.UNICA.value, "data_compra": hoje_iso, "fornecedor_id": "",
        "fornecedor_texto": "", "categoria_id": "", "descricao": "", "valor": "",
        "forma_pagamento": FormaPagamento.PIX.value, "conta_id": "", "cartao_id": "",
        "primeiro_vencimento": hoje_iso, "qtd_parcelas": "2", "ja_paga": False,
        "dia_vencimento": str(hoje().day), "fim_competencia": "",
    }
    return {
        "titulo_modal": "Nova despesa", "acao": "/despesas", "eh_edicao": False,
        "eh_comissao": False, "form": dados, "erros": erros or {}, "parcelas_pagas": [],
        "valor_ja_pago_cent": 0, "info_cartao": None, "previa_parcelas": None,
        **opcoes_formulario_despesa(db),
    }


def contexto_form_edicao(
    db: Session,
    despesa_id: int,
    form: dict[str, Any] | None = None,
    erros: dict[str, str] | None = None,
) -> dict[str, Any]:
    det = obter_despesa_detalhada(db, despesa_id)
    desp = det["despesa"]
    parcelas_pagas = [p for p in det["parcelas"] if p.status == StatusParcela.PAGO.value]
    parcelas_pendentes = [p for p in det["parcelas"] if p.status != StatusParcela.PAGO.value]
    valor_ja_pago_cent = sum(p.valor_cent for p in parcelas_pagas)

    dados = form or {
        "tipo": desp.tipo, "data_compra": desp.data_compra,
        "fornecedor_id": str(desp.fornecedor_id) if desp.fornecedor_id else "",
        "fornecedor_texto": det["fornecedor"].nome if det["fornecedor"] else "",
        "vendedor_nome": det["vendedor"].nome if det["vendedor"] else "",
        "categoria_id": str(desp.categoria_id) if desp.categoria_id else "",
        "descricao": desp.descricao or "", "valor": centavos_input(desp.valor_cent),
        "forma_pagamento": desp.forma_pagamento,
        "conta_id": str(desp.conta_id) if desp.conta_id else "",
        "cartao_id": str(desp.cartao_id) if desp.cartao_id else "",
        "primeiro_vencimento": parcelas_pendentes[0].vencimento if parcelas_pendentes else desp.data_compra,
        "qtd_parcelas": str(max(1, len(parcelas_pendentes))),
        "ja_paga": False, "dia_vencimento": "", "fim_competencia": "",
    }

    previa = None
    if parcelas_pendentes and (desp.tipo == TipoDespesa.PARCELADA.value or len(parcelas_pendentes) > 1):
        previa = {
            "parcelas": [
                {
                    "numero": idx, "valor": centavos_input(p.valor_cent),
                    "vencimento": p.vencimento, "forma_pagamento": p.forma_pagamento,
                }
                for idx, p in enumerate(parcelas_pendentes, start=1)
            ],
            "erro_parcelas": "", "soma_cent": sum(p.valor_cent for p in parcelas_pendentes),
            "esperado_cent": desp.valor_cent - valor_ja_pago_cent, "diferenca_cent": 0,
            "opcoes_formas": opcoes_select(FormaPagamento),
        }

    return {
        "titulo_modal": f"Editar despesa #{desp.id}", "acao": f"/despesas/{desp.id}/editar",
        "eh_edicao": True, "eh_comissao": desp.tipo == TipoDespesa.COMISSAO.value,
        "despesa": desp, "form": dados, "erros": erros or {}, "parcelas_pagas": parcelas_pagas,
        "valor_ja_pago_cent": valor_ja_pago_cent, "info_cartao": None, "previa_parcelas": previa,
        **opcoes_formulario_despesa(db),
    }


def mapear_erro_validacao(exc: ValidationError) -> dict[str, str]:
    erros = extrair_erros_pydantic(exc)
    if "valor_cent" in erros and "valor" not in erros:
        erros["valor"] = erros["valor_cent"]
    return erros


def montar_entrada_criacao(form_multi: Any) -> tuple[DespesaEntrada, dict[str, Any]]:
    tipo = str(form_multi.get("tipo") or TipoDespesa.UNICA.value).strip().upper()
    usar_custom = str(form_multi.get("usar_parcelas_customizadas") or "").strip() == "1"
    parcelas_custom = extrair_parcelas_customizadas(form_multi) if (tipo == "PARCELADA" and usar_custom) else None
    form_dict: dict[str, Any] = {
        "tipo": tipo,
        "data_compra": str(form_multi.get("data_compra") or "").strip(),
        "fornecedor_id": str(form_multi.get("fornecedor_id") or "").strip(),
        "fornecedor_texto": str(form_multi.get("fornecedor_id_texto") or "").strip(),
        "categoria_id": str(form_multi.get("categoria_id") or "").strip(),
        "descricao": str(form_multi.get("descricao") or "").strip(),
        "valor": str(form_multi.get("valor") or "").strip(),
        "forma_pagamento": str(form_multi.get("forma_pagamento") or FormaPagamento.PIX.value).strip(),
        "conta_id": str(form_multi.get("conta_id") or "").strip(),
        "cartao_id": str(form_multi.get("cartao_id") or "").strip(),
        "primeiro_vencimento": str(form_multi.get("primeiro_vencimento") or "").strip(),
        "qtd_parcelas": str(form_multi.get("qtd_parcelas") or ("2" if tipo == "PARCELADA" else "1")).strip(),
        "ja_paga": bool(form_multi.get("ja_paga")),
        "dia_vencimento": str(form_multi.get("dia_vencimento") or "").strip(),
        "fim_competencia": str(form_multi.get("fim_competencia") or "").strip(),
    }
    entrada = DespesaEntrada(
        tipo=tipo, data_compra=form_dict["data_compra"], fornecedor_id=form_dict["fornecedor_id"],
        fornecedor_nome=form_dict["fornecedor_texto"], categoria_id=form_dict["categoria_id"],
        descricao=form_dict["descricao"], valor_cent=form_dict["valor"],
        forma_pagamento=form_dict["forma_pagamento"], conta_id=form_dict["conta_id"],
        cartao_id=form_dict["cartao_id"], primeiro_vencimento=form_dict["primeiro_vencimento"] or None,
        qtd_parcelas=form_dict["qtd_parcelas"] if tipo == "PARCELADA" else 1,
        parcelas_customizadas=parcelas_custom, ja_paga=form_dict["ja_paga"],
        dia_vencimento=form_dict["dia_vencimento"] or None,
        fim_competencia=form_dict["fim_competencia"] or None,
    )
    return entrada, form_dict


def montar_entrada_edicao(form_multi: Any, eh_comissao: bool) -> tuple[DespesaEdicaoEntrada, dict[str, Any]]:
    usar_custom = str(form_multi.get("usar_parcelas_customizadas") or "").strip() == "1"
    parcelas_custom = extrair_parcelas_customizadas(form_multi) if usar_custom else None
    form_dict: dict[str, Any] = {
        "tipo": str(form_multi.get("tipo") or TipoDespesa.UNICA.value).strip().upper(),
        "data_compra": str(form_multi.get("data_compra") or "").strip(),
        "fornecedor_id": str(form_multi.get("fornecedor_id") or "").strip(),
        "fornecedor_texto": str(form_multi.get("fornecedor_id_texto") or "").strip(),
        "categoria_id": str(form_multi.get("categoria_id") or "").strip(),
        "descricao": str(form_multi.get("descricao") or "").strip(),
        "valor": str(form_multi.get("valor") or "").strip(),
        "forma_pagamento": str(form_multi.get("forma_pagamento") or FormaPagamento.PIX.value).strip(),
        "conta_id": str(form_multi.get("conta_id") or "").strip(),
        "cartao_id": str(form_multi.get("cartao_id") or "").strip(),
        "primeiro_vencimento": str(form_multi.get("primeiro_vencimento") or "").strip(),
        "qtd_parcelas": str(form_multi.get("qtd_parcelas") or "1").strip(),
    }
    kwargs: dict[str, Any] = {
        "data_compra": form_dict["data_compra"] or None, "categoria_id": form_dict["categoria_id"],
        "descricao": form_dict["descricao"], "forma_pagamento": form_dict["forma_pagamento"],
        "conta_id": form_dict["conta_id"], "cartao_id": form_dict["cartao_id"],
        "primeiro_vencimento": form_dict["primeiro_vencimento"] or None,
        "qtd_parcelas": form_dict["qtd_parcelas"] or None,
        "parcelas_customizadas": parcelas_custom,
    }
    if not eh_comissao:
        kwargs["fornecedor_id"] = form_dict["fornecedor_id"]
        kwargs["fornecedor_nome"] = form_dict["fornecedor_texto"]
        kwargs["valor_cent"] = form_dict["valor"]
    return DespesaEdicaoEntrada(**kwargs), form_dict
