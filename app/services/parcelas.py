"""Regras de negócio de Parcelas — contas a receber e a pagar (PROJETO §8.4)."""

from __future__ import annotations

from datetime import date
from typing import Sequence

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import FormaPagamento, StatusDespesa, StatusPagamento, StatusParcela, TipoDespesa
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import ContaBancaria, Despesa, Parcela, Venda
from app.util.datas import add_meses, agora, formatar_pedido, hoje
from app.util.dinheiro import brl, para_centavos, ratear


class ParcelaItem(BaseModel):
    """Representação de uma parcela antes de ser persistida no banco."""

    valor_cent: int
    vencimento: str
    forma_pagamento: str = FormaPagamento.PIX.value
    numero: int = 1
    total_parcelas: int = 1


def _normalizar_data_iso(valor: date | str | None, *, campo: str, padrao: date | None = None) -> date:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if padrao is not None:
            return padrao
        raise RegraNegocioError(f"Informe uma data válida para {campo}.", campo=campo)
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    try:
        return date.fromisoformat(texto[:10]) if len(texto) == 10 else date.fromisoformat(texto)
    except ValueError as exc:
        raise RegraNegocioError(f"Data inválida para {campo}: {texto!r}.", campo=campo) from exc


def _normalizar_forma(forma: FormaPagamento | str) -> FormaPagamento:
    if isinstance(forma, FormaPagamento):
        return forma
    texto = str(forma or "").strip().upper()
    try:
        return FormaPagamento(texto)
    except ValueError as exc:
        raise RegraNegocioError(f"Forma de pagamento inválida: {forma!r}.", campo="forma_pagamento") from exc


def gerar_parcelas(
    total_cent: int,
    n: int,
    primeiro_vencimento: date | str,
    forma_pagamento: FormaPagamento | str,
) -> list[ParcelaItem]:
    """Gera N parcelas rateando total_cent (última recebe a diferença) a partir de primeiro_vencimento.

    Garante no mínimo 1 parcela mesmo quando total_cent == 0.
    """
    if not isinstance(total_cent, int) or isinstance(total_cent, bool) or total_cent < 0:
        raise RegraNegocioError("O valor total para gerar parcelas deve ser maior ou igual a zero.")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise RegraNegocioError("O número de parcelas deve ser pelo menos 1.", campo="qtd_parcelas")

    data_base = _normalizar_data_iso(primeiro_vencimento, campo="primeiro_vencimento")
    forma = _normalizar_forma(forma_pagamento)
    valores = ratear(total_cent, n)

    return [
        ParcelaItem(
            numero=indice + 1,
            total_parcelas=n,
            valor_cent=valor,
            vencimento=add_meses(data_base, indice).isoformat(),
            forma_pagamento=forma.value,
        )
        for indice, valor in enumerate(valores)
    ]


def validar_parcelas(parcelas: Sequence[ParcelaItem], total_cent: int) -> list[ParcelaItem]:
    """Valida lista de parcelas contra o total esperado e retorna itens normalizados."""
    if not parcelas:
        raise RegraNegocioError("Informe pelo menos 1 parcela.", campo="parcelas")
    if total_cent < 0:
        raise RegraNegocioError("Total da operação não pode ser negativo.")

    normalizadas: list[ParcelaItem] = []
    soma = 0
    total_n = len(parcelas)

    for idx, item in enumerate(parcelas, start=1):
        if not isinstance(item.valor_cent, int) or isinstance(item.valor_cent, bool) or item.valor_cent < 0:
            raise RegraNegocioError(
                f"O valor da parcela {idx} deve ser maior ou igual a zero.",
                campo="parcelas",
            )
        venc = _normalizar_data_iso(item.vencimento, campo=f"vencimento da parcela {idx}")
        forma = _normalizar_forma(item.forma_pagamento)
        soma += item.valor_cent
        normalizadas.append(
            ParcelaItem(
                numero=idx,
                total_parcelas=total_n,
                valor_cent=item.valor_cent,
                vencimento=venc.isoformat(),
                forma_pagamento=forma.value,
            )
        )

    diferenca = total_cent - soma
    if diferenca != 0:
        if diferenca > 0:
            msg = (
                f"A soma das parcelas ({brl(soma)}) está {brl(diferenca)} abaixo "
                f"do total ({brl(total_cent)})."
            )
        else:
            msg = (
                f"A soma das parcelas ({brl(soma)}) excede o total ({brl(total_cent)}) "
                f"em {brl(abs(diferenca))}."
            )
        raise RegraNegocioError(msg, campo="parcelas")

    return normalizadas


def _validar_conta_opcional(db: Session, conta_id: int | None) -> int | None:
    if conta_id is None:
        return None
    conta = db.get(ContaBancaria, conta_id)
    if conta is None:
        raise RegraNegocioError("Conta bancária informada não foi encontrada.", campo="conta_id")
    return conta.id


def atualizar_conta_despesas(db: Session, despesa_ids: set[int], conta_id: int | None) -> None:
    """Propaga a conta usada no pagamento para despesas sem cartão vinculado."""
    if conta_id is None or not despesa_ids:
        return
    db.execute(
        update(Despesa)
        .where(Despesa.id.in_(despesa_ids), Despesa.cartao_id.is_(None))
        .values(conta_id=conta_id, atualizado_em=agora())
    )


def parse_valor_pago_opcional(valor: str | None) -> int | None:
    """Converte texto monetário opcional de pagamento em centavos (ou None se vazio)."""
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        cent = para_centavos(texto)
    except ValueError as exc:
        raise RegraNegocioError("Informe um valor pago válido.", campo="valor_pago") from exc
    if cent < 0:
        raise RegraNegocioError("O valor pago não pode ser negativo.", campo="valor_pago")
    return cent


def marcar_paga(
    db: Session,
    parcela_id: int,
    pago_em: date | str | None = None,
    conta_id: int | None = None,
    valor_cent: int | None = None,
) -> Parcela:
    """Marca uma parcela como PAGO na data informada (padrão hoje).

    Para parcelas de despesa (exceto COMISSAO), permite informar `valor_cent` real
    (juros, multa ou desconto), ajustando proporcionalmente `despesas.valor_cent`.
    """
    parcela = db.get(Parcela, parcela_id)
    if parcela is None:
        raise NaoEncontradoError("Parcela não encontrada.")
    if parcela.status == StatusParcela.CANCELADO.value:
        raise RegraNegocioError("Não é possível marcar como paga uma parcela cancelada.")
    if valor_cent is not None and (
        not isinstance(valor_cent, int) or isinstance(valor_cent, bool) or valor_cent < 0
    ):
        raise RegraNegocioError("O valor pago deve ser maior ou igual a zero.", campo="valor_pago")

    data_pagamento = _normalizar_data_iso(pago_em, campo="pago_em", padrao=hoje()).isoformat()
    conta_validada = _validar_conta_opcional(db, conta_id)

    with transacao(db):
        if valor_cent is not None and valor_cent != parcela.valor_cent:
            if parcela.despesa_id is None:
                raise RegraNegocioError(
                    "Não é possível alterar o valor ao receber uma parcela de venda. Edite o pedido.",
                    campo="valor_pago",
                )
            despesa = db.get(Despesa, parcela.despesa_id)
            if despesa is None:
                raise NaoEncontradoError("Despesa não encontrada.")
            if despesa.status == StatusDespesa.CANCELADA.value:
                raise RegraNegocioError("Não é possível pagar parcelas de uma despesa cancelada.")
            if despesa.tipo == TipoDespesa.COMISSAO.value:
                raise RegraNegocioError(
                    "Não é possível alterar o valor de uma despesa de comissão ao pagar. "
                    "Reabra o fechamento de comissão.",
                    campo="valor_pago",
                )
            diferenca = valor_cent - int(parcela.valor_cent)
            parcela.valor_cent = valor_cent
            despesa.valor_cent = int(despesa.valor_cent) + diferenca
            despesa.atualizado_em = agora()

        parcela.status = StatusParcela.PAGO.value
        parcela.pago_em = data_pagamento
        parcela.conta_id = conta_validada
        if parcela.despesa_id is not None:
            atualizar_conta_despesas(db, {parcela.despesa_id}, conta_validada)
        db.flush()

    return parcela


def estornar_pagamento(
    db: Session,
    parcela_id: int,
    *,
    valor_cent: int | None = None,
) -> Parcela:
    """Estorna o pagamento de uma parcela, retornando-a para PENDENTE."""
    parcela = db.get(Parcela, parcela_id)
    if parcela is None:
        raise NaoEncontradoError("Parcela não encontrada.")
    if parcela.status == StatusParcela.CANCELADO.value:
        raise RegraNegocioError("Não é possível estornar uma parcela cancelada.")
    if parcela.status != StatusParcela.PAGO.value:
        raise RegraNegocioError("Esta parcela não está marcada como paga.")

    with transacao(db):
        if (
            valor_cent is not None
            and isinstance(valor_cent, int)
            and not isinstance(valor_cent, bool)
            and valor_cent >= 0
            and parcela.despesa_id is not None
            and valor_cent != parcela.valor_cent
        ):
            despesa = db.get(Despesa, parcela.despesa_id)
            if despesa is not None and despesa.tipo != TipoDespesa.COMISSAO.value:
                despesa.valor_cent = int(despesa.valor_cent) + (valor_cent - int(parcela.valor_cent))
                despesa.atualizado_em = agora()
                parcela.valor_cent = valor_cent
        parcela.status = StatusParcela.PENDENTE.value
        parcela.pago_em = None
        parcela.conta_id = None
        db.flush()

    return parcela


def estornar_em_lote(db: Session, parcela_ids: Sequence[int]) -> int:
    """Estorna várias parcelas pagas em uma única transação (usado ao desfazer lote)."""
    ids_unicos = list(dict.fromkeys(int(pid) for pid in parcela_ids))
    if not ids_unicos:
        raise RegraNegocioError("Nenhuma parcela informada para estornar.")

    with transacao(db):
        parcelas = list(
            db.execute(
                select(Parcela).where(
                    Parcela.id.in_(ids_unicos),
                    Parcela.status == StatusParcela.PAGO.value,
                )
            ).scalars()
        )
        if not parcelas:
            raise RegraNegocioError("As parcelas selecionadas não estão mais marcadas como pagas.")
        venda_ids = {p.venda_id for p in parcelas if p.venda_id is not None}
        if venda_ids:
            travada = db.execute(
                select(Venda.id).where(Venda.id.in_(venda_ids), Venda.fechamento_comissao_id.is_not(None))
            ).first()
            if travada is not None:
                raise RegraNegocioError(
                    "Não é possível estornar parcela de venda já incluída em fechamento de comissão."
                )
        for parcela in parcelas:
            parcela.status = StatusParcela.PENDENTE.value
            parcela.pago_em = None
            parcela.conta_id = None
        db.flush()
    return len(parcelas)


def pagar_em_lote(
    db: Session,
    parcela_ids: Sequence[int],
    pago_em: date | str | None = None,
    conta_id: int | None = None,
) -> list[Parcela]:
    """Marca várias parcelas como PAGO em uma única transação atômica."""
    ids_unicos = list(dict.fromkeys(int(pid) for pid in parcela_ids))
    if not ids_unicos:
        raise RegraNegocioError("Selecione ao menos uma parcela para pagar em lote.")

    data_pagamento = _normalizar_data_iso(pago_em, campo="pago_em", padrao=hoje()).isoformat()
    conta_validada = _validar_conta_opcional(db, conta_id)

    with transacao(db):
        encontradas = list(
            db.execute(select(Parcela).where(Parcela.id.in_(ids_unicos))).scalars()
        )
        mapa = {p.id: p for p in encontradas}
        faltando = [pid for pid in ids_unicos if pid not in mapa]
        if faltando:
            raise NaoEncontradoError(f"Parcela não encontrada (ID {faltando[0]}).")

        ordenadas = [mapa[pid] for pid in ids_unicos]
        for parcela in ordenadas:
            if parcela.status == StatusParcela.CANCELADO.value:
                raise RegraNegocioError(
                    f"A parcela #{parcela.id} está cancelada e não pode ser paga."
                )

        for parcela in ordenadas:
            parcela.status = StatusParcela.PAGO.value
            parcela.pago_em = data_pagamento
            parcela.conta_id = conta_validada

        desp_ids = {p.despesa_id for p in ordenadas if p.despesa_id is not None}
        atualizar_conta_despesas(db, desp_ids, conta_validada)
        db.flush()

    return ordenadas


def montar_descricao_parcela(
    *,
    numero_parcela: int,
    total_parcelas: int,
    numero_pedido: int | None = None,
    cliente_nome: str | None = None,
    fornecedor_nome: str | None = None,
    categoria_nome: str | None = None,
    descricao: str | None = None,
) -> str:
    """Formata descrição de exibição da parcela sem persistir texto derivado (PROJETO §8.4).

    Exemplos:
    - Venda:   'PED-0910 · Fulano · 2/3'
    - Despesa: 'NY Perfumes · Insumos · 2/6'
    """
    sufixo = f"{int(numero_parcela)}/{int(total_parcelas)}"
    if numero_pedido is not None:
        cliente = (cliente_nome or "").strip() or "Balcão / Avulso"
        return f"{formatar_pedido(numero_pedido)} · {cliente} · {sufixo}"

    partes: list[str] = []
    if fornecedor_nome and fornecedor_nome.strip():
        partes.append(fornecedor_nome.strip())
    meio = (categoria_nome or "").strip() or (descricao or "").strip()
    if meio:
        partes.append(meio)
    partes.append(sufixo)
    return " · ".join(partes)


def status_pagamento_exibicao(
    status_pagamento: str | None,
    proximo_vencimento: str | None,
    data_ref: date | None = None,
) -> str:
    """Deriva o status de exibição incluindo ATRASADO (PROJETO §8.3)."""
    st = (status_pagamento or StatusPagamento.PENDENTE.value).upper()
    if st in (StatusPagamento.PENDENTE.value, StatusPagamento.PARCIAL.value) and proximo_vencimento:
        ref = (data_ref or hoje()).isoformat()
        if proximo_vencimento < ref:
            return StatusPagamento.ATRASADO.value
    return st
