"""Enums canônicos do ERP e seus rótulos de exibição em PT-BR (PROJETO §6.4)."""

from __future__ import annotations

from enum import StrEnum


class Genero(StrEnum):
    FEMININO = "FEMININO"
    MASCULINO = "MASCULINO"
    UNISSEX = "UNISSEX"
    NAO_INFORMADO = "NAO_INFORMADO"


class FormaPagamento(StrEnum):
    PIX = "PIX"
    DINHEIRO = "DINHEIRO"
    CARTAO_CREDITO = "CARTAO_CREDITO"
    CARTAO_DEBITO = "CARTAO_DEBITO"
    BOLETO = "BOLETO"
    A_PRAZO = "A_PRAZO"
    MARKETPLACE = "MARKETPLACE"
    OUTROS = "OUTROS"


class CanalVenda(StrEnum):
    PRESENCIAL = "PRESENCIAL"
    WHATSAPP = "WHATSAPP"
    SITE = "SITE"
    MARKETPLACE = "MARKETPLACE"


class StatusVenda(StrEnum):
    ATIVA = "ATIVA"
    CANCELADA = "CANCELADA"


class StatusDespesa(StrEnum):
    ATIVA = "ATIVA"
    CANCELADA = "CANCELADA"


class StatusEntrega(StrEnum):
    A_ENTREGAR = "A_ENTREGAR"
    ENTREGUE = "ENTREGUE"


class StatusParcela(StrEnum):
    PENDENTE = "PENDENTE"
    PAGO = "PAGO"
    CANCELADO = "CANCELADO"


class StatusPagamento(StrEnum):
    PENDENTE = "PENDENTE"
    PARCIAL = "PARCIAL"
    PAGO = "PAGO"
    CANCELADO = "CANCELADO"
    ATRASADO = "ATRASADO"


class TipoDespesa(StrEnum):
    UNICA = "UNICA"
    PARCELADA = "PARCELADA"
    FIXA = "FIXA"
    COMISSAO = "COMISSAO"


class MotivoEstoque(StrEnum):
    SALDO_INICIAL = "SALDO_INICIAL"
    ENTRADA = "ENTRADA"
    AJUSTE = "AJUSTE"
    VENDA = "VENDA"
    ESTORNO = "ESTORNO"


ROTULOS: dict[type[StrEnum], dict[StrEnum, str]] = {
    Genero: {
        Genero.FEMININO: "Feminino",
        Genero.MASCULINO: "Masculino",
        Genero.UNISSEX: "Unissex",
        Genero.NAO_INFORMADO: "Não informado",
    },
    FormaPagamento: {
        FormaPagamento.PIX: "Pix",
        FormaPagamento.DINHEIRO: "Dinheiro",
        FormaPagamento.CARTAO_CREDITO: "Cartão de crédito",
        FormaPagamento.CARTAO_DEBITO: "Cartão de débito",
        FormaPagamento.BOLETO: "Boleto",
        FormaPagamento.A_PRAZO: "A prazo / Fiado",
        FormaPagamento.MARKETPLACE: "Marketplace (Shopee etc.)",
        FormaPagamento.OUTROS: "Outros",
    },
    CanalVenda: {
        CanalVenda.PRESENCIAL: "Presencial",
        CanalVenda.WHATSAPP: "WhatsApp",
        CanalVenda.SITE: "Site (Nuvemshop)",
        CanalVenda.MARKETPLACE: "Marketplace",
    },
    StatusVenda: {
        StatusVenda.ATIVA: "Ativa",
        StatusVenda.CANCELADA: "Cancelada",
    },
    StatusDespesa: {
        StatusDespesa.ATIVA: "Ativa",
        StatusDespesa.CANCELADA: "Cancelada",
    },
    StatusEntrega: {
        StatusEntrega.A_ENTREGAR: "A entregar",
        StatusEntrega.ENTREGUE: "Entregue",
    },
    StatusParcela: {
        StatusParcela.PENDENTE: "Pendente",
        StatusParcela.PAGO: "Pago",
        StatusParcela.CANCELADO: "Cancelado",
    },
    StatusPagamento: {
        StatusPagamento.PENDENTE: "Pendente",
        StatusPagamento.PARCIAL: "Parcial",
        StatusPagamento.PAGO: "Pago",
        StatusPagamento.CANCELADO: "Cancelado",
        StatusPagamento.ATRASADO: "Atrasado",
    },
    TipoDespesa: {
        TipoDespesa.UNICA: "Única",
        TipoDespesa.PARCELADA: "Parcelada",
        TipoDespesa.FIXA: "Fixa (mensal)",
        TipoDespesa.COMISSAO: "Comissão",
    },
    MotivoEstoque: {
        MotivoEstoque.SALDO_INICIAL: "Saldo inicial",
        MotivoEstoque.ENTRADA: "Entrada",
        MotivoEstoque.AJUSTE: "Ajuste",
        MotivoEstoque.VENDA: "Venda",
        MotivoEstoque.ESTORNO: "Estorno",
    },
}

_ROTULOS_POR_VALOR: dict[str, str] = {
    str(chave): texto
    for mapa in ROTULOS.values()
    for chave, texto in mapa.items()
}


def rotulo(valor: StrEnum | str | None, enum_cls: type[StrEnum] | None = None) -> str:
    """Retorna o rótulo PT-BR correspondente a um enum ou código salvo no banco."""
    if valor is None:
        return ""
    if isinstance(valor, StrEnum):
        mapa = ROTULOS.get(type(valor), {})
        return mapa.get(valor, str(valor))
    if enum_cls is not None:
        mapa = ROTULOS.get(enum_cls, {})
        try:
            membro = enum_cls(valor)
            return mapa.get(membro, str(valor))
        except ValueError:
            return str(valor)
    return _ROTULOS_POR_VALOR.get(str(valor), str(valor))
