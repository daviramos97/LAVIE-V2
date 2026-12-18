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


class StatusProducaoPedido(StrEnum):
    PRONTO = "PRONTO"
    A_PRODUZIR = "A_PRODUZIR"
    EM_PRODUCAO = "EM_PRODUCAO"


class TipoInsumo(StrEnum):
    SOLVENTE = "SOLVENTE"
    ADITIVO_BASE = "ADITIVO_BASE"
    QUIMICO_AROMATICO = "QUIMICO_AROMATICO"
    OLEO_ESSENCIAL = "OLEO_ESSENCIAL"
    ESSENCIA = "ESSENCIA"
    EMBALAGEM = "EMBALAGEM"


class SubgrupoInsumo(StrEnum):
    LIQUIDO = "LIQUIDO"
    FRASCO = "FRASCO"
    EMBALAGEM = "EMBALAGEM"


class UnidadeInsumo(StrEnum):
    ML = "ML"
    G = "G"
    UN = "UN"


class UnidadeMedidaFormula(StrEnum):
    ML = "ML"
    G = "G"
    GOTAS = "GOTAS"


class MotivoMovInsumo(StrEnum):
    SALDO_INICIAL = "SALDO_INICIAL"
    COMPRA = "COMPRA"
    ENTRADA = "ENTRADA"
    CONSUMO_LOTE = "CONSUMO_LOTE"
    DILUICAO = "DILUICAO"
    AJUSTE = "AJUSTE"
    ESTORNO_LOTE = "ESTORNO_LOTE"


class StatusLote(StrEnum):
    RASCUNHO = "RASCUNHO"
    EM_MACERACAO = "EM_MACERACAO"
    CONCLUIDO = "CONCLUIDO"
    CANCELADO = "CANCELADO"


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
    StatusProducaoPedido: {
        StatusProducaoPedido.PRONTO: "Pronto",
        StatusProducaoPedido.A_PRODUZIR: "A produzir",
        StatusProducaoPedido.EM_PRODUCAO: "Em produção",
    },
    TipoInsumo: {
        TipoInsumo.SOLVENTE: "Solvente",
        TipoInsumo.ADITIVO_BASE: "Aditivo de base",
        TipoInsumo.QUIMICO_AROMATICO: "Químico aromático",
        TipoInsumo.OLEO_ESSENCIAL: "Óleo essencial",
        TipoInsumo.ESSENCIA: "Essência",
        TipoInsumo.EMBALAGEM: "Embalagem / Frasco",
    },
    SubgrupoInsumo: {
        SubgrupoInsumo.LIQUIDO: "Líquido / Formulação",
        SubgrupoInsumo.FRASCO: "Frasco & Acabamento",
        SubgrupoInsumo.EMBALAGEM: "Embalagem Final",
    },
    UnidadeInsumo: {
        UnidadeInsumo.ML: "ml",
        UnidadeInsumo.G: "g",
        UnidadeInsumo.UN: "un",
    },
    UnidadeMedidaFormula: {
        UnidadeMedidaFormula.ML: "ml",
        UnidadeMedidaFormula.G: "g",
        UnidadeMedidaFormula.GOTAS: "gotas",
    },
    MotivoMovInsumo: {
        MotivoMovInsumo.SALDO_INICIAL: "Saldo inicial",
        MotivoMovInsumo.COMPRA: "Compra",
        MotivoMovInsumo.ENTRADA: "Entrada",
        MotivoMovInsumo.CONSUMO_LOTE: "Consumo em lote",
        MotivoMovInsumo.DILUICAO: "Diluição",
        MotivoMovInsumo.AJUSTE: "Ajuste",
        MotivoMovInsumo.ESTORNO_LOTE: "Estorno de lote",
    },
    StatusLote: {
        StatusLote.RASCUNHO: "Rascunho",
        StatusLote.EM_MACERACAO: "Em maceração",
        StatusLote.CONCLUIDO: "Concluído",
        StatusLote.CANCELADO: "Cancelado",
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
