"""Endpoints compartilhados de autocomplete HTMX (máx. 10 sugestões via norm())."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Cliente, Fornecedor, Produto, Vendedor
from app.util.dinheiro import brl
from app.util.texto import formatar_telefone, normalizar, so_digitos
from app.web import render

router = APIRouter(prefix="/busca", tags=["busca"])

_LIMITE_BUSCA = 10


def _render_sugestoes(
    request: Request,
    itens: list[dict[str, object]],
    termo: str,
    permitir_criar: bool,
    nomes_exatos: list[str],
) -> Response:
    termo_limpo = termo.strip()
    termo_norm = normalizar(termo_limpo)
    existe_exato = bool(termo_norm) and any(normalizar(n) == termo_norm for n in nomes_exatos)
    return render(
        request,
        "componentes/autocomplete_lista.html",
        {
            "itens": itens,
            "termo": termo_limpo,
            "permitir_criar": permitir_criar,
            "existe_exato": existe_exato,
        },
    )


@router.get("/produtos")
def buscar_produtos(
    request: Request,
    q: str = Query(default=""),
    permitir_criar: int = Query(default=0),
    incluir_inativos: int = Query(default=0),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(Produto)
    if not incluir_inativos:
        stmt = stmt.where(Produto.ativo == 1)
    termo = q.strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(Produto.codigo).like("%" + termo_like + "%"),
                func.norm(Produto.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Produto.inspiracao, "")).like("%" + termo_like + "%"),
            )
        )
    produtos = list(
        db.execute(stmt.order_by(func.norm(Produto.nome), Produto.codigo).limit(_LIMITE_BUSCA)).scalars()
    )
    itens = [
        {
            "id": p.id,
            "nome": f"[{p.codigo}] {p.nome}",
            "detalhe": f"Est: {p.estoque} · {brl(p.preco_cent)}",
        }
        for p in produtos
    ]
    return _render_sugestoes(
        request,
        itens,
        termo,
        bool(permitir_criar),
        [p.nome for p in produtos] + [p.codigo for p in produtos],
    )


@router.get("/clientes")
def buscar_clientes(
    request: Request,
    q: str = Query(default=""),
    permitir_criar: int = Query(default=0),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(Cliente)
    termo = q.strip()
    if termo:
        conds = [func.norm(Cliente.nome).like("%" + func.norm(termo) + "%")]
        digitos = so_digitos(termo)
        if digitos:
            conds.append(func.coalesce(Cliente.telefone, "").like(f"%{digitos}%"))
            conds.append(func.coalesce(Cliente.cpf, "").like(f"%{digitos}%"))
        stmt = stmt.where(or_(*conds))
    clientes = list(db.execute(stmt.order_by(func.norm(Cliente.nome)).limit(_LIMITE_BUSCA)).scalars())
    itens = [
        {
            "id": c.id,
            "nome": c.nome,
            "detalhe": formatar_telefone(c.telefone) or c.cidade or "",
        }
        for c in clientes
    ]
    return _render_sugestoes(request, itens, termo, bool(permitir_criar), [c.nome for c in clientes])


@router.get("/fornecedores")
def buscar_fornecedores(
    request: Request,
    q: str = Query(default=""),
    permitir_criar: int = Query(default=0),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(Fornecedor).where(Fornecedor.ativo == 1)
    termo = q.strip()
    if termo:
        termo_like = func.norm(termo)
        stmt = stmt.where(
            or_(
                func.norm(Fornecedor.nome).like("%" + termo_like + "%"),
                func.norm(func.coalesce(Fornecedor.tipo_contato, "")).like("%" + termo_like + "%"),
            )
        )
    fornecedores = list(
        db.execute(stmt.order_by(func.norm(Fornecedor.nome)).limit(_LIMITE_BUSCA)).scalars()
    )
    itens = [
        {"id": f.id, "nome": f.nome, "detalhe": f.tipo_contato or ""}
        for f in fornecedores
    ]
    return _render_sugestoes(
        request, itens, termo, bool(permitir_criar), [f.nome for f in fornecedores]
    )


@router.get("/vendedores")
def buscar_vendedores(
    request: Request,
    q: str = Query(default=""),
    permitir_criar: int = Query(default=0),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(Vendedor).where(Vendedor.ativo == 1)
    termo = q.strip()
    if termo:
        stmt = stmt.where(func.norm(Vendedor.nome).like("%" + func.norm(termo) + "%"))
    vendedores = list(
        db.execute(stmt.order_by(func.norm(Vendedor.nome)).limit(_LIMITE_BUSCA)).scalars()
    )
    itens = [
        {"id": v.id, "nome": v.nome, "detalhe": f"{v.percentual_comissao:g}%"}
        for v in vendedores
    ]
    return _render_sugestoes(
        request, itens, termo, bool(permitir_criar), [v.nome for v in vendedores]
    )
