"""Funções puras de conversão e mapeamento para a migração do sistema legado."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.enums import FormaPagamento, Genero, StatusEntrega, StatusParcela, TipoDespesa
from app.util.datas import agora
from app.util.dinheiro import para_centavos
from app.util.texto import normalizar, so_digitos

MAPA_INICIAL: dict[str, dict[str, Any]] = {
    "fornecedores_unificar": {"Ny perfumes": "NY Perfumes"},
    "vendedores_nome": {"nan": None},
    "categorias_unificar": {"Insumoms": "Insumos"},
    "produtos_codigo": {},
}

_RE_DATA_BR = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")
_RE_DATA_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_RE_HORA = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})")
_RE_PEDIDO = re.compile(r"^PED-(\d+)$", re.IGNORECASE)
_RE_REF_MM_AAAA = re.compile(r"Ref\.\s*(\d{2})/(\d{4})", re.IGNORECASE)
_RE_COMISSAO_MM_AAAA = re.compile(r"-\s*(\d{2})/(\d{4})")
_RE_FORNECEDOR_COMISSAO = re.compile(r"^(.+?)\s*\(\s*Comiss[aã]o\s*\)$", re.IGNORECASE)
_RE_DESC_COMISSAO = re.compile(r"^Comiss[aã]o\s+(.+?)\s*-", re.IGNORECASE)


@dataclass
class MapaLegado:
    """Regras manuais carregadas de scripts/mapa_legado.json."""

    fornecedores_unificar: dict[str, str] = field(default_factory=dict)
    vendedores_nome: dict[str, str | None] = field(default_factory=dict)
    categorias_unificar: dict[str, str] = field(default_factory=dict)
    produtos_codigo: dict[str, str] = field(default_factory=dict)

    def unificar_fornecedor(self, nome: str) -> str:
        limpo = nome.strip()
        chave = normalizar(limpo)
        for origem, destino in self.fornecedores_unificar.items():
            if normalizar(origem) == chave:
                return destino.strip()
        return limpo

    def unificar_categoria(self, nome: str) -> str:
        limpo = nome.strip()
        chave = normalizar(limpo)
        for origem, destino in self.categorias_unificar.items():
            if normalizar(origem) == chave:
                return destino.strip()
        return limpo

    def mapear_vendedor(self, nome: str | None) -> tuple[bool, str | None]:
        """Retorna (mapeado_no_json, nome_resultante)."""
        if nome is None:
            return False, None
        limpo = nome.strip()
        chave = normalizar(limpo)
        for origem, destino in self.vendedores_nome.items():
            if normalizar(origem) == chave:
                return True, (destino.strip() if isinstance(destino, str) else None)
        return False, limpo

    def codigo_produto(self, produto_id: int, codigo_orig: str, nome: str) -> str | None:
        for chave in (str(produto_id), f"{codigo_orig}:{nome}", nome):
            if chave in self.produtos_codigo:
                return str(self.produtos_codigo[chave]).strip()
        return None


@dataclass
class RegistroMigracao:
    """Coleta eventos informativos durante a migração para compor o relatório."""

    codigos_renomeados: list[dict[str, Any]] = field(default_factory=list)
    pedidos_renumerados: list[dict[str, Any]] = field(default_factory=list)
    vendedores_nao_encontrados: list[dict[str, Any]] = field(default_factory=list)
    fornecedores_criados: list[str] = field(default_factory=list)
    datas_nao_reconhecidas: list[dict[str, Any]] = field(default_factory=list)
    diferencas_arredondamento: list[dict[str, Any]] = field(default_factory=list)
    fretes_ajustados: list[dict[str, Any]] = field(default_factory=list)
    fechamentos_sem_despesa: list[dict[str, Any]] = field(default_factory=list)
    vendas_comissao_sem_vendedor: list[dict[str, Any]] = field(default_factory=list)
    custos_fixos_duplicados: list[dict[str, Any]] = field(default_factory=list)
    parcelas_ajustadas: list[dict[str, Any]] = field(default_factory=list)


def carregar_mapa(caminho: Path) -> MapaLegado:
    """Carrega mapa_legado.json, criando-o com a estrutura inicial se não existir."""
    if not caminho.exists():
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(
            json.dumps(MAPA_INICIAL, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        dados = MAPA_INICIAL
    else:
        dados = json.loads(caminho.read_text(encoding="utf-8"))

    return MapaLegado(
        fornecedores_unificar=dict(dados.get("fornecedores_unificar") or {}),
        vendedores_nome=dict(dados.get("vendedores_nome") or {}),
        categorias_unificar=dict(dados.get("categorias_unificar") or {}),
        produtos_codigo=dict(dados.get("produtos_codigo") or {}),
    )


def trim_ou_none(texto: str | None) -> str | None:
    if texto is None:
        return None
    limpo = str(texto).strip()
    return limpo if limpo else None


def so_digitos_ou_none(texto: str | None) -> str | None:
    digitos = so_digitos(texto)
    return digitos if digitos else None


def float_para_centavos(
    valor: float | int | Decimal | None,
    *,
    registro: RegistroMigracao | None = None,
    origem: str = "",
) -> int:
    """Converte valor float/numérico legado para centavos usando util/dinheiro."""
    if valor is None:
        return 0
    dec = Decimal(str(valor))
    cent = para_centavos(dec)
    diff = (Decimal(cent) / Decimal("100")) - dec
    if registro is not None and diff != 0:
        registro.diferencas_arredondamento.append(
            {
                "origem": origem,
                "valor_legado": str(dec),
                "valor_cent": cent,
                "diferenca_reais": str(diff),
            }
        )
    return cent


def normalizar_data_hora(texto: str | None, fallback: str | None = None) -> str:
    """Normaliza timestamp legado para 'YYYY-MM-DD HH:MM:SS' sem microssegundos."""
    if texto:
        limpo = str(texto).strip()
        m_hora = _RE_HORA.match(limpo)
        if m_hora:
            return f"{m_hora.group(1)} {m_hora.group(2)}"
        m_data = _RE_DATA_ISO.match(limpo)
        if m_data:
            return f"{m_data.group(1)}-{m_data.group(2)}-{m_data.group(3)} 00:00:00"
    return fallback if fallback is not None else agora()


def normalizar_data(texto: str | None) -> str | None:
    """Extrai 'YYYY-MM-DD' de texto ISO ou dd/mm/aaaa; retorna None se vazio/inválido."""
    if not texto:
        return None
    limpo = str(texto).strip()
    m_iso = _RE_DATA_ISO.match(limpo)
    if m_iso:
        try:
            dt = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            return dt.isoformat()
        except ValueError:
            return None
    m_br = _RE_DATA_BR.match(limpo)
    if m_br:
        try:
            dt = date(int(m_br.group(3)), int(m_br.group(2)), int(m_br.group(1)))
            return dt.isoformat()
        except ValueError:
            return None
    return None


def parse_data_nascimento(texto: str | None) -> tuple[str | None, str | None]:
    """Retorna (iso_date, texto_nao_reconhecido)."""
    limpo = trim_ou_none(texto)
    if not limpo:
        return None, None
    iso = normalizar_data(limpo)
    if iso:
        return iso, None
    return None, limpo


def mapear_genero(texto: str | None) -> str:
    chave = normalizar(texto)
    if chave == "feminino":
        return Genero.FEMININO.value
    if chave == "masculino":
        return Genero.MASCULINO.value
    if chave == "unissex":
        return Genero.UNISSEX.value
    return Genero.NAO_INFORMADO.value


def mapear_forma_venda(texto: str | None) -> str:
    chave = normalizar(texto)
    mapa = {
        "pix": FormaPagamento.PIX.value,
        "dinheiro": FormaPagamento.DINHEIRO.value,
        "cartao": FormaPagamento.CARTAO_CREDITO.value,
        "cartao de credito": FormaPagamento.CARTAO_CREDITO.value,
        "cartao credito": FormaPagamento.CARTAO_CREDITO.value,
        "cartao de debito": FormaPagamento.CARTAO_DEBITO.value,
        "cartao debito": FormaPagamento.CARTAO_DEBITO.value,
        "boleto": FormaPagamento.BOLETO.value,
        "parcelado": FormaPagamento.A_PRAZO.value,
        "a prazo": FormaPagamento.A_PRAZO.value,
        "shopee": FormaPagamento.MARKETPLACE.value,
        "marketplace": FormaPagamento.MARKETPLACE.value,
        "outros": FormaPagamento.OUTROS.value,
        "": FormaPagamento.OUTROS.value,
    }
    return mapa.get(chave, FormaPagamento.OUTROS.value)


def mapear_forma_despesa(texto: str | None) -> str:
    chave = normalizar(texto)
    mapa = {
        "pix": FormaPagamento.PIX.value,
        "dinheiro": FormaPagamento.DINHEIRO.value,
        "cartao credito": FormaPagamento.CARTAO_CREDITO.value,
        "cartao de credito": FormaPagamento.CARTAO_CREDITO.value,
        "cartao": FormaPagamento.CARTAO_CREDITO.value,
        "cartao debito": FormaPagamento.CARTAO_DEBITO.value,
        "cartao de debito": FormaPagamento.CARTAO_DEBITO.value,
        "boleto": FormaPagamento.BOLETO.value,
        "outros": FormaPagamento.OUTROS.value,
        "": FormaPagamento.OUTROS.value,
    }
    return mapa.get(chave, FormaPagamento.OUTROS.value)


def mapear_status_entrega(texto: str | None) -> str:
    if normalizar(texto) == "entregue":
        return StatusEntrega.ENTREGUE.value
    return StatusEntrega.A_ENTREGAR.value


def mapear_status_parcela(texto: str | None) -> str:
    chave = normalizar(texto)
    if chave == "pago":
        return StatusParcela.PAGO.value
    if chave == "cancelado":
        return StatusParcela.CANCELADO.value
    return StatusParcela.PENDENTE.value


def mapear_tipo_despesa(texto: str | None, qtd_lancamentos: int = 1) -> str:
    chave = normalizar(texto)
    if "fixa" in chave:
        return TipoDespesa.FIXA.value
    if "parcelada" in chave or qtd_lancamentos > 1:
        return TipoDespesa.PARCELADA.value
    return TipoDespesa.UNICA.value


def extrair_numero_pedido(numero_pedido: str | None) -> int | None:
    if not numero_pedido:
        return None
    m = _RE_PEDIDO.match(numero_pedido.strip())
    return int(m.group(1)) if m else None


def extrair_fornecedor_comissao(nome: str | None) -> str | None:
    """Se 'nome' segue padrão '<Nome> (Comissão)', retorna '<Nome>'; senão None."""
    if not nome:
        return None
    m = _RE_FORNECEDOR_COMISSAO.match(nome.strip())
    return m.group(1).strip() if m else None


def extrair_primeiro_nome_comissao(fornecedor: str | None, descricao: str | None) -> str | None:
    """Extrai o primeiro nome do vendedor a partir de fornecedor/descrição de comissão."""
    candidato = extrair_fornecedor_comissao(fornecedor)
    if not candidato and descricao:
        m = _RE_DESC_COMISSAO.match(descricao.strip())
        if m:
            candidato = m.group(1).strip()
    if not candidato:
        return None
    return candidato.split()[0]


def extrair_competencia_fixa(descricao: str | None, data_fallback: str | None) -> str | None:
    if descricao:
        m = _RE_REF_MM_AAAA.search(descricao)
        if m:
            return f"{m.group(2)}-{m.group(1)}"
    if data_fallback and len(data_fallback) >= 7:
        return data_fallback[:7]
    return None


def extrair_competencia_comissao(descricao: str | None, data_fallback: str | None) -> str | None:
    if descricao:
        m = _RE_COMISSAO_MM_AAAA.search(descricao)
        if m:
            return f"{m.group(2)}-{m.group(1)}"
    if data_fallback and len(data_fallback) >= 7:
        return data_fallback[:7]
    return None
