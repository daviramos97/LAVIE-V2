"""Regras de negócio de Produtos e Reajuste em Massa (PROJETO §8.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import Genero, MotivoEstoque
from app.erros import NaoEncontradoError, RegraNegocioError
from app.models import MovimentoEstoque, Produto, Venda, VendaItem
from app.services._validacao import (
    LIMITE_PADRAO,
    converter_centavos,
    converter_inteiro,
    limpar_obrigatorio,
    limpar_texto,
)
from app.util.datas import agora
from app.util.dinheiro import aplicar_percentual, para_centavos

DADOS_FISCAIS_PADRAO: dict[str, str] = {
    "ncm": "33030010",
    "cest": "2000700",
    "origem": "0",
    "csosn": "102",
    "pis_cofins_cst": "07",
    "cfop_interno": "5102",
    "cfop_externo": "6102",
}


class ProdutoEntrada(BaseModel):
    codigo: str
    nome: str
    genero: Genero = Genero.NAO_INFORMADO
    inspiracao: str | None = None
    colecao: str | None = None
    familia_olfativa: str | None = None
    custo_cent: int = 0
    preco_cent: int = 0
    estoque_inicial: int = 0
    estoque_minimo: int = 5
    ativo: bool = True
    ncm: str | None = None
    cest: str | None = None
    origem: str | None = None
    csosn: str | None = None
    pis_cofins_cst: str | None = None
    cfop_interno: str | None = None
    cfop_externo: str | None = None

    @field_validator("codigo", mode="before")
    @classmethod
    def _val_codigo(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Código")

    @field_validator("nome", mode="before")
    @classmethod
    def _val_nome(cls, v: Any) -> str:
        return limpar_obrigatorio(v, "Nome do produto")

    @field_validator("genero", mode="before")
    @classmethod
    def _val_genero(cls, v: Any) -> Genero:
        texto = limpar_texto(v)
        if not texto:
            return Genero.NAO_INFORMADO
        try:
            return Genero(texto)
        except ValueError as exc:
            raise ValueError("Gênero inválido.") from exc

    @field_validator("custo_cent", "preco_cent", mode="before")
    @classmethod
    def _val_dinheiro(cls, v: Any) -> int:
        return converter_centavos(v, padrao_zero=True, permitir_negativo=False)

    @field_validator("estoque_inicial", mode="before")
    @classmethod
    def _val_estoque_inicial(cls, v: Any) -> int:
        res = converter_inteiro(v, padrao=0, nome_campo="Estoque inicial")
        return 0 if res is None else res

    @field_validator("estoque_minimo", mode="before")
    @classmethod
    def _val_estoque_minimo(cls, v: Any) -> int:
        res = converter_inteiro(v, padrao=5, minimo=0, nome_campo="Estoque mínimo")
        return 5 if res is None else res

    @field_validator(
        "inspiracao", "colecao", "familia_olfativa",
        "ncm", "cest", "origem", "csosn", "pis_cofins_cst", "cfop_interno", "cfop_externo",
        mode="before",
    )
    @classmethod
    def _val_opcionais(cls, v: Any) -> str | None:
        return limpar_texto(v)


@dataclass
class ProdutosFiltro:
    q: str = ""
    genero: str = ""
    ativo: str = "ativos"  # ativos | inativos | todos
    estoque_baixo: bool = False


class ReajusteMassaEntrada(BaseModel):
    genero: str = ""
    termo: str = ""
    apenas_ativos: bool = True
    tipo: Literal["PERCENTUAL", "VALOR"] = "PERCENTUAL"
    alvo: Literal["PRECO", "CUSTO", "AMBOS"] = "PRECO"
    valor: str = Field(default="")

    @field_validator("genero", "termo", mode="before")
    @classmethod
    def _limpar_str(cls, v: Any) -> str:
        return limpar_texto(v) or ""

    @field_validator("valor", mode="before")
    @classmethod
    def _val_valor(cls, v: Any) -> str:
        texto = limpar_texto(v)
        if not texto:
            raise ValueError("Informe o valor do reajuste.")
        return texto


def calcular_margem(custo_cent: int, preco_cent: int) -> float | None:
    """Retorna a margem % sobre o preço ((preço - custo) / preço * 100), ou None se indefinida."""
    if preco_cent <= 0 or custo_cent <= 0:
        return None
    return round(((preco_cent - custo_cent) / preco_cent) * 100, 1)


def _aplicar_filtros_stmt(stmt, filtros: ProdutosFiltro):
    termo = (filtros.q or "").strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(Produto.codigo).like("%" + termo_like + "%"),
                func.norm(Produto.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Produto.inspiracao, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Produto.colecao, "")).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Produto.familia_olfativa, "")).like("%" + termo_like + "%"),
            )
        )
    if filtros.genero:
        stmt = stmt.where(Produto.genero == filtros.genero)
    if filtros.ativo == "ativos":
        stmt = stmt.where(Produto.ativo == 1)
    elif filtros.ativo == "inativos":
        stmt = stmt.where(Produto.ativo == 0)
    if filtros.estoque_baixo:
        stmt = stmt.where(Produto.estoque <= Produto.estoque_minimo)
    return stmt


def listar(
    db: Session,
    filtros: ProdutosFiltro | None = None,
    offset: int = 0,
    limite: int = LIMITE_PADRAO,
) -> tuple[list[Produto], int]:
    """Lista produtos filtrados com paginação e contagem total."""
    f = filtros or ProdutosFiltro()
    base = _aplicar_filtros_stmt(select(Produto), f)
    total = int(db.execute(select(func.count()).select_from(base.subquery())).scalar_one())
    itens = list(
        db.execute(
            base.order_by(func.norm(Produto.nome), Produto.codigo).offset(offset).limit(limite)
        ).scalars()
    )
    return itens, total


def obter(db: Session, produto_id: int) -> Produto:
    produto = db.get(Produto, produto_id)
    if produto is None:
        raise NaoEncontradoError("Produto não encontrado.")
    return produto


def obter_detalhe(db: Session, produto_id: int) -> dict[str, Any]:
    produto = obter(db, produto_id)
    movimentos = list(
        db.execute(
            select(MovimentoEstoque, Venda.numero)
            .outerjoin(Venda, Venda.id == MovimentoEstoque.venda_id)
            .where(MovimentoEstoque.produto_id == produto_id)
            .order_by(MovimentoEstoque.criado_em.desc(), MovimentoEstoque.id.desc())
            .limit(15)
        ).all()
    )
    vendas_row = db.execute(
        select(
            func.count(func.distinct(VendaItem.venda_id)),
            func.coalesce(func.sum(VendaItem.quantidade), 0),
        ).where(VendaItem.produto_id == produto_id)
    ).one()
    from app.services.estoque_ambar import info_ambar_produto, mapa_saldos_ambar
    f_base, f_vol, f_saldo, f_min = info_ambar_produto(produto.nome, mapa_saldos_ambar(db))
    return {
        "produto": produto, "margem": calcular_margem(produto.custo_cent, produto.preco_cent),
        "lucro_cent": produto.preco_cent - produto.custo_cent, "qtd_vendas": int(vendas_row[0] or 0),
        "qtd_vendida": int(vendas_row[1] or 0), "movimentos": [{"mov": m, "pedido_numero": num} for m, num in movimentos],
        "fragrancia_base": f_base, "volume_ml": f_vol, "saldo_ml": f_saldo, "minimo_ml": f_min,
    }


def _garantir_codigo_unico(db: Session, codigo: str, ignorar_id: int | None = None) -> None:
    stmt = select(Produto.id).where(func.norm(Produto.codigo) == func.norm(codigo))
    if ignorar_id is not None:
        stmt = stmt.where(Produto.id != ignorar_id)
    if db.execute(stmt).scalar_one_or_none() is not None:
        raise RegraNegocioError(
            f"Já existe um produto cadastrado com o código '{codigo}'.",
            campo="codigo",
        )


def criar(db: Session, dados: ProdutoEntrada) -> Produto:
    _garantir_codigo_unico(db, dados.codigo)
    with transacao(db):
        produto = Produto(
            codigo=dados.codigo,
            nome=dados.nome,
            genero=dados.genero.value,
            inspiracao=dados.inspiracao,
            colecao=dados.colecao,
            familia_olfativa=dados.familia_olfativa,
            custo_cent=dados.custo_cent,
            preco_cent=dados.preco_cent,
            estoque_minimo=dados.estoque_minimo,
            ativo=1 if dados.ativo else 0,
            ncm=dados.ncm,
            cest=dados.cest,
            origem=dados.origem,
            csosn=dados.csosn,
            pis_cofins_cst=dados.pis_cofins_cst,
            cfop_interno=dados.cfop_interno,
            cfop_externo=dados.cfop_externo,
        )
        db.add(produto)
        db.flush()
        if dados.estoque_inicial != 0:
            db.add(
                MovimentoEstoque(
                    produto_id=produto.id,
                    quantidade=dados.estoque_inicial,
                    motivo=MotivoEstoque.SALDO_INICIAL.value,
                    observacao="Saldo inicial no cadastro",
                )
            )
            db.flush()
    db.refresh(produto)
    return produto


def atualizar(db: Session, produto_id: int, dados: ProdutoEntrada) -> Produto:
    produto = obter(db, produto_id)
    _garantir_codigo_unico(db, dados.codigo, ignorar_id=produto_id)
    with transacao(db):
        produto.codigo = dados.codigo
        produto.nome = dados.nome
        produto.genero = dados.genero.value
        produto.inspiracao = dados.inspiracao
        produto.colecao = dados.colecao
        produto.familia_olfativa = dados.familia_olfativa
        produto.custo_cent = dados.custo_cent
        produto.preco_cent = dados.preco_cent
        produto.estoque_minimo = dados.estoque_minimo
        produto.ativo = 1 if dados.ativo else 0
        produto.ncm = dados.ncm
        produto.cest = dados.cest
        produto.origem = dados.origem
        produto.csosn = dados.csosn
        produto.pis_cofins_cst = dados.pis_cofins_cst
        produto.cfop_interno = dados.cfop_interno
        produto.cfop_externo = dados.cfop_externo
        produto.atualizado_em = agora()
    db.refresh(produto)
    return produto


def alternar_ativo(db: Session, produto_id: int) -> Produto:
    produto = obter(db, produto_id)
    with transacao(db):
        produto.ativo = 0 if produto.ativo else 1
        produto.atualizado_em = agora()
    db.refresh(produto)
    return produto


def excluir(db: Session, produto_id: int) -> None:
    produto = obter(db, produto_id)
    qtd_vendas = int(
        db.execute(
            select(func.count(func.distinct(VendaItem.venda_id))).where(
                VendaItem.produto_id == produto_id
            )
        ).scalar_one()
    )
    if qtd_vendas > 0:
        palavra = "venda" if qtd_vendas == 1 else "vendas"
        raise RegraNegocioError(
            f"Este produto tem {qtd_vendas} {palavra}. Não é possível excluir — desative-o."
        )
    with transacao(db):
        db.delete(produto)


def _interpretar_valor_reajuste(dados: ReajusteMassaEntrada) -> Decimal | int:
    if dados.tipo == "PERCENTUAL":
        texto = dados.valor.replace("%", "").replace(",", ".").strip()
        try:
            pct = Decimal(texto)
        except InvalidOperation as exc:
            raise RegraNegocioError("Informe um percentual válido (ex.: 10 ou -5).", campo="valor") from exc
        if not pct.is_finite() or pct == 0:
            raise RegraNegocioError("O percentual de reajuste deve ser diferente de zero.", campo="valor")
        return pct
    try:
        delta_cent = para_centavos(dados.valor)
    except ValueError as exc:
        raise RegraNegocioError("Informe um valor em R$ válido (ex.: 5,00 ou -3,50).", campo="valor") from exc
    if delta_cent == 0:
        raise RegraNegocioError("O valor do reajuste deve ser diferente de zero.", campo="valor")
    return delta_cent


def _calcular_novo_valor(atual_cent: int, tipo: str, ajuste: Decimal | int) -> int:
    if tipo == "PERCENTUAL":
        delta = aplicar_percentual(atual_cent, ajuste)
    else:
        delta = int(ajuste)
    return max(0, atual_cent + delta)


def previa_reajuste(db: Session, dados: ReajusteMassaEntrada) -> list[dict[str, Any]]:
    """Calcula a prévia do reajuste em massa sem gravar alterações no banco."""
    ajuste = _interpretar_valor_reajuste(dados)
    stmt = select(Produto)
    if dados.apenas_ativos:
        stmt = stmt.where(Produto.ativo == 1)
    if dados.genero:
        stmt = stmt.where(Produto.genero == dados.genero)
    if dados.termo:
        stmt = stmt.where(func.norm(Produto.nome).like("%" + func.norm(dados.termo) + "%"))

    produtos = list(db.execute(stmt.order_by(func.norm(Produto.nome), Produto.codigo)).scalars())
    altera_preco = dados.alvo in ("PRECO", "AMBOS")
    altera_custo = dados.alvo in ("CUSTO", "AMBOS")

    linhas: list[dict[str, Any]] = []
    for p in produtos:
        custo_depois = _calcular_novo_valor(p.custo_cent, dados.tipo, ajuste) if altera_custo else p.custo_cent
        preco_depois = _calcular_novo_valor(p.preco_cent, dados.tipo, ajuste) if altera_preco else p.preco_cent
        linhas.append(
            {
                "id": p.id,
                "codigo": p.codigo,
                "nome": p.nome,
                "custo_antes_cent": p.custo_cent,
                "custo_depois_cent": custo_depois,
                "preco_antes_cent": p.preco_cent,
                "preco_depois_cent": preco_depois,
            }
        )
    return linhas


def aplicar_reajuste(db: Session, dados: ReajusteMassaEntrada) -> int:
    """Aplica o reajuste em massa em uma única transação e retorna a quantidade alterada."""
    linhas = previa_reajuste(db, dados)
    if not linhas:
        raise RegraNegocioError("Nenhum produto encontrado com os filtros informados.")
    agora_iso = agora()
    with transacao(db):
        for item in linhas:
            p = db.get(Produto, item["id"])
            if p is None:
                continue
            p.custo_cent = item["custo_depois_cent"]
            p.preco_cent = item["preco_depois_cent"]
            p.atualizado_em = agora_iso
    return len(linhas)
