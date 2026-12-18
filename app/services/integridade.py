"""Verificação de integridade do banco SQLite (PROJETO §7) em modo somente leitura."""

from __future__ import annotations

import platform
import sqlite3
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.services.config_service import formatar_tamanho
from app.util.datas import agora, formatar_pedido
from app.util.dinheiro import brl

_TABELAS_CONTAGEM: tuple[tuple[str, str], ...] = (
    ("produtos", "Produtos"),
    ("movimentos_estoque", "Movimentos de estoque"),
    ("clientes", "Clientes"),
    ("vendedores", "Vendedores"),
    ("fornecedores", "Fornecedores"),
    ("vendas", "Vendas"),
    ("venda_itens", "Itens de venda"),
    ("despesas", "Despesas"),
    ("custos_fixos", "Custos fixos"),
    ("parcelas", "Parcelas"),
    ("fechamentos_comissao", "Fechamentos de comissão"),
    ("contas_bancarias", "Contas bancárias"),
    ("cartoes_credito", "Cartões de crédito"),
    ("categorias_despesa", "Categorias de despesa"),
    ("insumos", "Insumos e embalagens"),
    ("formulas", "Fórmulas cadastradas"),
    ("lotes_producao", "Lotes de produção"),
)

_MAX_DETALHES = 20


@dataclass(frozen=True)
class ItemVerificacao:
    """Resultado individual de uma invariante verificada no banco."""

    codigo: str
    titulo: str
    ok: bool
    resumo: str
    detalhes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RelatorioIntegridade:
    """Relatório completo da verificação de integridade do banco."""

    ok: bool
    verificado_em: str
    caminho_banco: str
    tamanho_bytes: int
    tamanho_fmt: str
    versao_schema: int
    versao_python: str
    versao_sqlite: str
    journal_mode: str
    verificacoes: list[ItemVerificacao]
    contagens: list[dict[str, Any]]

    @property
    def total_ok(self) -> int:
        return sum(1 for item in self.verificacoes if item.ok)

    @property
    def total_falhas(self) -> int:
        return sum(1 for item in self.verificacoes if not item.ok)


def _abrir_somente_leitura(caminho: Path) -> sqlite3.Connection:
    uri = f"{caminho.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _checar_integrity_check(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
    ok = linhas == ["ok"]
    return ItemVerificacao(
        codigo="integrity_check",
        titulo="Estrutura do arquivo SQLite (PRAGMA integrity_check)",
        ok=ok,
        resumo="Estrutura íntegra (ok)." if ok else f"{len(linhas)} problema(s) de estrutura encontrado(s).",
        detalhes=[] if ok else linhas[:_MAX_DETALHES],
    )


def _checar_foreign_keys(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = conn.execute("PRAGMA foreign_key_check").fetchall()
    ok = len(linhas) == 0
    detalhes = [
        f"Tabela {r[0]} (rowid={r[1]}) -> referência inválida para {r[2]} (fkid={r[3]})"
        for r in linhas[:_MAX_DETALHES]
    ]
    return ItemVerificacao(
        codigo="foreign_key_check",
        titulo="Chaves estrangeiras (PRAGMA foreign_key_check)",
        ok=ok,
        resumo="Nenhuma violação de chave estrangeira." if ok else f"{len(linhas)} violação(ões) de chave estrangeira.",
        detalhes=detalhes,
    )


def _checar_estoque_produtos(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = conn.execute(
        "SELECT p.id, p.codigo, p.nome, p.estoque, COALESCE(SUM(m.quantidade), 0) AS soma_mov "
        "FROM produtos p "
        "LEFT JOIN movimentos_estoque m ON m.produto_id = p.id "
        "GROUP BY p.id "
        "HAVING p.estoque <> COALESCE(SUM(m.quantidade), 0) "
        "ORDER BY p.id"
    ).fetchall()
    ok = len(linhas) == 0
    detalhes = [
        f"Produto #{r['id']} ({r['codigo']} · {r['nome']}): cache={r['estoque']}, movimentos={r['soma_mov']}"
        for r in linhas[:_MAX_DETALHES]
    ]
    return ItemVerificacao(
        codigo="estoque_produtos",
        titulo="Reconciliação de estoque (cache igual à soma dos movimentos)",
        ok=ok,
        resumo=(
            "Todos os produtos batem exatamente com a soma dos movimentos."
            if ok
            else f"{len(linhas)} produto(s) com divergência entre cache e movimentos."
        ),
        detalhes=detalhes,
    )


def _checar_parcelas_vendas(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = conn.execute(
        "SELECT v.id, v.numero, v.total_cent, COUNT(p.id) AS qtd_parc, "
        "       COALESCE(SUM(p.valor_cent), 0) AS soma_parc "
        "FROM vendas v "
        "LEFT JOIN parcelas p ON p.venda_id = v.id "
        "GROUP BY v.id "
        "HAVING COUNT(p.id) < 1 OR COALESCE(SUM(p.valor_cent), 0) <> v.total_cent "
        "ORDER BY v.id"
    ).fetchall()
    ok = len(linhas) == 0
    detalhes = [
        (
            f"{formatar_pedido(int(r['numero']))} (id={r['id']}): "
            f"total={brl(int(r['total_cent']))}, parcelas={r['qtd_parc']} ({brl(int(r['soma_parc']))})"
        )
        for r in linhas[:_MAX_DETALHES]
    ]
    return ItemVerificacao(
        codigo="parcelas_vendas",
        titulo="Totais de vendas vs parcelas (≥ 1 parcela e Σ exata)",
        ok=ok,
        resumo=(
            "Todas as vendas possuem parcelas somando exatamente o total."
            if ok
            else f"{len(linhas)} venda(s) sem parcela ou com soma divergente."
        ),
        detalhes=detalhes,
    )


def _checar_parcelas_despesas(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = conn.execute(
        "SELECT d.id, d.descricao, d.valor_cent, COUNT(p.id) AS qtd_parc, "
        "       COALESCE(SUM(p.valor_cent), 0) AS soma_parc "
        "FROM despesas d "
        "LEFT JOIN parcelas p ON p.despesa_id = d.id "
        "GROUP BY d.id "
        "HAVING COUNT(p.id) < 1 OR COALESCE(SUM(p.valor_cent), 0) <> d.valor_cent "
        "ORDER BY d.id"
    ).fetchall()
    ok = len(linhas) == 0
    detalhes = [
        (
            f"Despesa #{r['id']} ({r['descricao'] or 'Sem descrição'}): "
            f"valor={brl(int(r['valor_cent']))}, parcelas={r['qtd_parc']} ({brl(int(r['soma_parc']))})"
        )
        for r in linhas[:_MAX_DETALHES]
    ]
    return ItemVerificacao(
        codigo="parcelas_despesas",
        titulo="Totais de despesas vs parcelas (≥ 1 parcela e Σ exata)",
        ok=ok,
        resumo=(
            "Todas as despesas possuem parcelas somando exatamente o valor."
            if ok
            else f"{len(linhas)} despesa(s) sem parcela ou com soma divergente."
        ),
        detalhes=detalhes,
    )


def _checar_consistencia_cancelamento(conn: sqlite3.Connection) -> ItemVerificacao:
    vendas_err = conn.execute(
        "SELECT p.id AS parcela_id, p.numero AS parcela_num, p.status AS parcela_status, "
        "       v.id AS venda_id, v.numero AS venda_num, v.status AS venda_status "
        "FROM parcelas p "
        "JOIN vendas v ON v.id = p.venda_id "
        "WHERE (v.status = 'ATIVA' AND p.status = 'CANCELADO') "
        "   OR (v.status = 'CANCELADA' AND p.status <> 'CANCELADO') "
        "ORDER BY v.id, p.numero"
    ).fetchall()
    despesas_err = conn.execute(
        "SELECT p.id AS parcela_id, p.despesa_id, p.numero AS parcela_num, "
        "       p.status AS parcela_status, d.status AS despesa_status "
        "FROM parcelas p "
        "JOIN despesas d ON d.id = p.despesa_id "
        "WHERE (d.status = 'ATIVA' AND p.status = 'CANCELADO') "
        "   OR (d.status = 'CANCELADA' AND p.status <> 'CANCELADO') "
        "ORDER BY p.despesa_id, p.numero"
    ).fetchall()

    total_erros = len(vendas_err) + len(despesas_err)
    ok = total_erros == 0
    detalhes = [
        (
            f"{formatar_pedido(int(r['venda_num']))} ({r['venda_status']}) possui "
            f"parcela #{r['parcela_num']} com status {r['parcela_status']}"
        )
        for r in vendas_err[:_MAX_DETALHES]
    ]
    restante = max(0, _MAX_DETALHES - len(detalhes))
    detalhes.extend(
        f"Despesa #{r['despesa_id']} ({r['despesa_status']}) possui "
        f"parcela #{r['parcela_num']} com status {r['parcela_status']}"
        for r in despesas_err[:restante]
    )
    return ItemVerificacao(
        codigo="consistencia_cancelamento",
        titulo="Consistência de parcelas canceladas vs vendas e despesas ativas/canceladas",
        ok=ok,
        resumo=(
            "Nenhuma parcela CANCELADO em registro ativo (nem parcela ativa em registro cancelado)."
            if ok
            else f"{total_erros} parcela(s) com status incompatível."
        ),
        detalhes=detalhes,
    )


def _checar_proximo_numero_pedido(conn: sqlite3.Connection) -> ItemVerificacao:
    cfg = conn.execute("SELECT valor FROM config WHERE chave = 'proximo_numero_pedido'").fetchone()
    max_row = conn.execute("SELECT COALESCE(MAX(numero), 0) AS max_num FROM vendas").fetchone()
    max_num = int(max_row["max_num"]) if max_row else 0

    if cfg is None:
        return ItemVerificacao(
            codigo="proximo_numero_pedido",
            titulo="Sequência de pedidos (config.proximo_numero_pedido > MAX(vendas.numero))",
            ok=False,
            resumo="Chave config.proximo_numero_pedido ausente.",
            detalhes=[f"Maior número de venda existente: {formatar_pedido(max_num) if max_num else 'nenhuma'}"],
        )

    try:
        proximo = int(str(cfg["valor"]).strip())
    except ValueError:
        return ItemVerificacao(
            codigo="proximo_numero_pedido",
            titulo="Sequência de pedidos (config.proximo_numero_pedido > MAX(vendas.numero))",
            ok=False,
            resumo=f"Valor inválido em config.proximo_numero_pedido: {cfg['valor']!r}.",
            detalhes=[],
        )

    ok = proximo > max_num
    maior_fmt = formatar_pedido(max_num) if max_num > 0 else "nenhuma venda"
    return ItemVerificacao(
        codigo="proximo_numero_pedido",
        titulo="Sequência de pedidos (config.proximo_numero_pedido > MAX(vendas.numero))",
        ok=ok,
        resumo=(
            f"Próximo pedido ({formatar_pedido(proximo)}) é maior que o último emitido ({maior_fmt})."
            if ok
            else f"Próximo pedido ({formatar_pedido(proximo)}) não é maior que o último ({maior_fmt})."
        ),
        detalhes=[] if ok else [f"config.proximo_numero_pedido={proximo}, MAX(vendas.numero)={max_num}"],
    )


def _checar_estoque_insumos(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = conn.execute(
        "SELECT i.id, i.codigo, i.nome, i.estoque_atual, "
        "       ROUND(COALESCE(SUM(m.quantidade), 0), 4) AS soma_mov "
        "FROM insumos i LEFT JOIN movimentos_insumos m ON m.insumo_id = i.id "
        "GROUP BY i.id HAVING ABS(i.estoque_atual - ROUND(COALESCE(SUM(m.quantidade), 0), 4)) > 0.001 "
        "ORDER BY i.id"
    ).fetchall()
    ok = len(linhas) == 0
    detalhes = [
        f"Insumo #{r['id']} ({r['codigo']} · {r['nome']}): cache={r['estoque_atual']}, mov={r['soma_mov']}"
        for r in linhas[:_MAX_DETALHES]
    ]
    return ItemVerificacao(
        codigo="estoque_insumos",
        titulo="Reconciliação de insumos (cache igual à soma dos movimentos)",
        ok=ok,
        resumo="Todos os insumos batem exatamente com os movimentos." if ok else f"{len(linhas)} insumo(s) divergente(s).",
        detalhes=detalhes,
    )


def _checar_estoque_ambar(conn: sqlite3.Connection) -> ItemVerificacao:
    linhas = conn.execute(
        "SELECT a.id, a.fragrancia_nome, a.saldo_ml, ROUND(COALESCE(SUM(m.quantidade_ml), 0), 2) AS soma_mov "
        "FROM estoques_ambar a LEFT JOIN movimentos_ambar m ON m.ambar_id = a.id "
        "GROUP BY a.id HAVING ABS(a.saldo_ml - ROUND(COALESCE(SUM(m.quantidade_ml), 0), 2)) > 0.01 ORDER BY a.id"
    ).fetchall()
    ok = len(linhas) == 0
    det = [f"Âmbar #{r['id']} ({r['fragrancia_nome']}): cache={r['saldo_ml']} ml, mov={r['soma_mov']} ml" for r in linhas[:_MAX_DETALHES]]
    return ItemVerificacao(codigo="estoque_ambar", titulo="Reconciliação de estoque em ml (âmbar)", ok=ok,
        resumo="Todos os âmbares batem exatamente com os movimentos." if ok else f"{len(linhas)} âmbar(es) divergente(s).", detalhes=det)


def _coletar_contagens(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    contagens: list[dict[str, Any]] = []
    for tabela, rotulo in _TABELAS_CONTAGEM:
        qtd = int(conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0])
        contagens.append({"tabela": tabela, "rotulo": rotulo, "quantidade": qtd})
    return contagens


def verificar_integridade(caminho_db: str | Path) -> RelatorioIntegridade:
    """Executa todas as invariantes de PROJETO §7 em modo somente leitura."""
    caminho = Path(caminho_db).resolve()
    if not caminho.is_file():
        raise FileNotFoundError(f"Banco de dados não encontrado: {caminho}")

    tamanho_bytes = caminho.stat().st_size
    conn = _abrir_somente_leitura(caminho)
    try:
        versao_schema = int(conn.execute("PRAGMA user_version").fetchone()[0])
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).upper()
        verificacoes = [
            _checar_integrity_check(conn),
            _checar_foreign_keys(conn),
            _checar_estoque_produtos(conn),
            _checar_estoque_insumos(conn),
            _checar_estoque_ambar(conn),
            _checar_parcelas_vendas(conn),
            _checar_parcelas_despesas(conn),
            _checar_consistencia_cancelamento(conn),
            _checar_proximo_numero_pedido(conn),
        ]
        contagens = _coletar_contagens(conn)
    finally:
        conn.close()

    return RelatorioIntegridade(
        ok=all(v.ok for v in verificacoes),
        verificado_em=agora(),
        caminho_banco=str(caminho),
        tamanho_bytes=tamanho_bytes,
        tamanho_fmt=formatar_tamanho(tamanho_bytes),
        versao_schema=versao_schema,
        versao_python=platform.python_version(),
        versao_sqlite=sqlite3.sqlite_version,
        journal_mode=journal_mode,
        verificacoes=verificacoes,
        contagens=contagens,
    )


def ler_logs_recentes(caminho_log: str | Path, linhas: int = 50) -> dict[str, Any]:
    """Lê com segurança as últimas N linhas do arquivo de log da aplicação."""
    caminho = Path(caminho_log).resolve()
    if not caminho.is_file():
        return {
            "caminho": str(caminho),
            "existe": False,
            "quantidade": 0,
            "linhas": [],
            "texto": "",
        }

    ultimas: deque[str] = deque(maxlen=max(1, linhas))
    with caminho.open("r", encoding="utf-8", errors="replace") as arq:
        for linha in arq:
            ultimas.append(linha.rstrip("\r\n"))

    lista = list(ultimas)
    return {
        "caminho": str(caminho),
        "existe": True,
        "quantidade": len(lista),
        "linhas": lista,
        "texto": "\n".join(lista),
    }
