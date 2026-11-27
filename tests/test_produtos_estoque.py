"""Testes dos services de Produtos, Reajuste em Massa e Estoque."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, Genero, MotivoEstoque, StatusVenda
from app.erros import RegraNegocioError
from app.models import MovimentoEstoque, Produto, Venda, VendaItem
from app.services import estoque as svc_estoque
from app.services import produtos as svc_produtos


def _criar_venda_com_item(db: Session, produto: Produto, qtd: int = 2) -> Venda:
    venda = Venda(
        numero=101,
        data_venda="2026-11-10 14:00:00",
        subtotal_cent=produto.preco_cent * qtd,
        desconto_cent=0,
        frete_cent=0,
        total_cent=produto.preco_cent * qtd,
        forma_pagamento=FormaPagamento.PIX.value,
        status=StatusVenda.ATIVA.value,
    )
    db.add(venda)
    db.flush()
    db.add(
        VendaItem(
            venda_id=venda.id,
            produto_id=produto.id,
            produto_nome=produto.nome,
            quantidade=qtd,
            preco_unit_cent=produto.preco_cent,
            custo_unit_cent=produto.custo_cent,
            desconto_cent=0,
            subtotal_cent=produto.preco_cent * qtd,
        )
    )
    db.add(
        MovimentoEstoque(
            produto_id=produto.id,
            quantidade=-qtd,
            motivo=MotivoEstoque.VENDA.value,
            venda_id=venda.id,
        )
    )
    db.commit()
    db.expire_all()
    return venda


def test_produtos_crud_dinheiro_br_e_estoque_inicial_via_trigger(db: Session) -> None:
    entrada = svc_produtos.ProdutoEntrada(
        codigo="LV-01",
        nome="Coração de Baunilha 50ML",
        genero="FEMININO",
        inspiracao="La Vie Est Belle",
        custo_cent="25,50",  # type: ignore[arg-type]
        preco_cent="1.234,56",  # type: ignore[arg-type]
        estoque_inicial=12,
        estoque_minimo=5,
    )
    p = svc_produtos.criar(db, entrada)
    assert p.id > 0
    assert p.custo_cent == 2550
    assert p.preco_cent == 123456
    assert p.estoque == 12  # atualizado exclusivamente pelo trigger via SALDO_INICIAL

    # Código duplicado (case-insensitive) é recusado
    with pytest.raises(RegraNegocioError, match="Já existe um produto"):
        svc_produtos.criar(
            db,
            svc_produtos.ProdutoEntrada(codigo="lv-01", nome="Outro", preco_cent="10,00"),  # type: ignore[arg-type]
        )

    # Busca ignora acentos ("coracao" encontra "Coração")
    achados, total = svc_produtos.listar(db, svc_produtos.ProdutosFiltro(q="coracao"))
    assert total == 1
    assert achados[0].id == p.id

    # Atualização preserva estoque (nunca sobrescreve produtos.estoque)
    atualizado = svc_produtos.atualizar(
        db,
        p.id,
        svc_produtos.ProdutoEntrada(
            codigo="LV-01",
            nome="Coração de Baunilha 100ML",
            genero=Genero.FEMININO,
            custo_cent="30,00",  # type: ignore[arg-type]
            preco_cent="100,00",  # type: ignore[arg-type]
            estoque_inicial=999,
            estoque_minimo=15,
        ),
    )
    assert atualizado.nome == "Coração de Baunilha 100ML"
    assert atualizado.estoque == 12
    assert svc_produtos.calcular_margem(atualizado.custo_cent, atualizado.preco_cent) == 70.0

    # Filtro de estoque baixo (12 <= 15)
    baixos, total_baixos = svc_produtos.listar(db, svc_produtos.ProdutosFiltro(estoque_baixo=True))
    assert total_baixos == 1
    assert baixos[0].id == p.id

    # Desativar e reativar
    svc_produtos.alternar_ativo(db, p.id)
    assert svc_produtos.obter(db, p.id).ativo == 0
    _, total_ativos = svc_produtos.listar(db, svc_produtos.ProdutosFiltro(ativo="ativos"))
    assert total_ativos == 0
    svc_produtos.alternar_ativo(db, p.id)
    assert svc_produtos.obter(db, p.id).ativo == 1


def test_produto_excluir_bloqueado_por_venda_e_permitido_sem_venda(db: Session) -> None:
    p_livre = svc_produtos.criar(
        db, svc_produtos.ProdutoEntrada(codigo="LIVRE-1", nome="Sem Venda", preco_cent=5000)
    )
    svc_produtos.excluir(db, p_livre.id)
    assert db.get(Produto, p_livre.id) is None

    p_vendido = svc_produtos.criar(
        db, svc_produtos.ProdutoEntrada(codigo="VEND-1", nome="Com Venda", preco_cent=8000, estoque_inicial=10)
    )
    _criar_venda_com_item(db, p_vendido, qtd=2)
    with pytest.raises(RegraNegocioError, match="1 venda"):
        svc_produtos.excluir(db, p_vendido.id)


def test_reajuste_em_massa_previa_nao_grava_e_aplicar_arredonda(db: Session) -> None:
    p50 = svc_produtos.criar(
        db,
        svc_produtos.ProdutoEntrada(
            codigo="P50", nome="Essência 50ML", genero=Genero.FEMININO, custo_cent=1005, preco_cent=1005
        ),
    )
    p100 = svc_produtos.criar(
        db,
        svc_produtos.ProdutoEntrada(
            codigo="P100", nome="Essência 100ML", genero=Genero.MASCULINO, custo_cent=2000, preco_cent=5000
        ),
    )

    dados = svc_produtos.ReajusteMassaEntrada(
        termo="50ml",
        tipo="PERCENTUAL",
        alvo="PRECO",
        valor="10",
    )
    previa = svc_produtos.previa_reajuste(db, dados)
    assert len(previa) == 1
    # 1005 + 10% (100.5 -> ROUND_HALF_UP = 101) = 1106
    assert previa[0]["preco_antes_cent"] == 1005
    assert previa[0]["preco_depois_cent"] == 1106
    # Prévia não gravou nada
    assert svc_produtos.obter(db, p50.id).preco_cent == 1005

    qtd = svc_produtos.aplicar_reajuste(db, dados)
    assert qtd == 1
    assert svc_produtos.obter(db, p50.id).preco_cent == 1106
    assert svc_produtos.obter(db, p100.id).preco_cent == 5000

    # Reajuste em R$ negativo com piso em zero
    qtd_val = svc_produtos.aplicar_reajuste(
        db,
        svc_produtos.ReajusteMassaEntrada(termo="100ml", tipo="VALOR", alvo="AMBOS", valor="-60,00"),
    )
    assert qtd_val == 1
    p100_atual = svc_produtos.obter(db, p100.id)
    assert p100_atual.preco_cent == 0
    assert p100_atual.custo_cent == 0


def test_estoque_entradas_ajuste_exclusao_e_resumo(db: Session) -> None:
    p1 = svc_produtos.criar(
        db, svc_produtos.ProdutoEntrada(codigo="E1", nome="Perfume Um", custo_cent=2000, preco_cent=8000, estoque_minimo=5)
    )
    p2 = svc_produtos.criar(
        db, svc_produtos.ProdutoEntrada(codigo="E2", nome="Perfume Dois", custo_cent=3000, preco_cent=9000, estoque_minimo=10)
    )

    # Entrada em lote em uma transação
    movs = svc_estoque.registrar_entradas(
        db,
        [
            svc_estoque.ItemEntradaEstoque(produto_id=p1.id, quantidade=10, observacao="Lote A"),
            svc_estoque.ItemEntradaEstoque(produto_id=p2.id, quantidade=4, observacao="Lote A"),
        ],
    )
    assert len(movs) == 2
    assert svc_produtos.obter(db, p1.id).estoque == 10
    assert svc_produtos.obter(db, p2.id).estoque == 4

    # Ajuste exige observação obrigatória
    with pytest.raises(ValidationError):
        svc_estoque.AjusteEstoqueEntrada(produto_id=p1.id, quantidade=-2, observacao="   ")

    mov_ajuste = svc_estoque.registrar_ajuste(
        db, svc_estoque.AjusteEstoqueEntrada(produto_id=p1.id, quantidade=-3, observacao="Frasco quebrado")
    )
    assert svc_produtos.obter(db, p1.id).estoque == 7

    # Resumo: p1=7 (custo 14000, ok >5), p2=4 (custo 12000, baixo <=10)
    resumo = svc_estoque.resumo_estoque(db)
    assert resumo["total_itens"] == 11
    assert resumo["produtos_estoque_baixo"] == 1
    assert resumo["valor_custo_cent"] == 7 * 2000 + 4 * 3000

    # Excluir ajuste estorna via trigger
    svc_estoque.excluir_movimento(db, mov_ajuste.id)
    assert svc_produtos.obter(db, p1.id).estoque == 10

    # Movimento de VENDA não pode ser excluído diretamente
    _criar_venda_com_item(db, p1, qtd=2)
    assert svc_produtos.obter(db, p1.id).estoque == 8
    mov_venda = (
        db.query(MovimentoEstoque)
        .filter(MovimentoEstoque.motivo == MotivoEstoque.VENDA.value)
        .first()
    )
    assert mov_venda is not None
    with pytest.raises(RegraNegocioError, match="Somente movimentos de Entrada ou Ajuste"):
        svc_estoque.excluir_movimento(db, mov_venda.id)


def test_nenhum_update_direto_em_produtos_estoque_no_codigo() -> None:
    """Garante que nenhum código em app/ altera produtos.estoque diretamente (PROJETO §8.1)."""
    raiz_app = Path(__file__).resolve().parent.parent / "app"
    padrao_sql = re.compile(r"UPDATE\s+produtos\s+SET\s+[^;]*\bestoque\b", re.IGNORECASE)
    padrao_orm = re.compile(r"\.estoque\s*=")

    violacoes: list[str] = []
    for arquivo in raiz_app.rglob("*.py"):
        texto = arquivo.read_text(encoding="utf-8")
        if padrao_sql.search(texto) or padrao_orm.search(texto):
            violacoes.append(str(arquivo.relative_to(raiz_app.parent)))

    assert not violacoes, f"Alteração direta proibida em produtos.estoque: {violacoes}"
