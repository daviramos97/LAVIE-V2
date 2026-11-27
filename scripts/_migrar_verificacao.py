"""Verificações críticas e informativas da migração legado -> v2."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from app.util.texto import normalizar
from scripts._migrar_conversoes import MapaLegado, RegistroMigracao


@dataclass
class ResultadoVerificacao:
    """Agrega resultados de verificações críticas e informativas."""

    criticas_ok: bool = True
    falhas_criticas: list[str] = field(default_factory=list)
    contagens: list[dict[str, Any]] = field(default_factory=list)
    totais_vendas_ano: list[dict[str, Any]] = field(default_factory=list)
    total_vendas_geral: dict[str, Any] = field(default_factory=dict)
    divergencias_status_vendas: list[dict[str, Any]] = field(default_factory=list)
    divergencias_status_despesas: list[dict[str, Any]] = field(default_factory=list)
    pendentes: dict[str, Any] = field(default_factory=dict)
    fornecedores_similares: list[dict[str, Any]] = field(default_factory=list)
    fornecedores_mojibake: list[str] = field(default_factory=list)


def _norm_status_legado(status: str | None) -> str:
    return {
        "pago": "PAGO",
        "parcial": "PARCIAL",
        "pendente": "PENDENTE",
        "cancelado": "CANCELADO",
    }.get(normalizar(status), "PENDENTE")


def _detectar_fornecedores_suspeitos(
    nomes: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Identifica possíveis fornecedores duplicados/parecidos e nomes com mojibake."""
    mojibake = sorted(n for n in nomes if "Ã" in n or "Â" in n)
    similares: list[dict[str, Any]] = []
    ordenados = sorted(nomes, key=lambda x: normalizar(x))
    norm_list = [(n, normalizar(n)) for n in ordenados]

    for i in range(len(norm_list)):
        n1, k1 = norm_list[i]
        for j in range(i + 1, len(norm_list)):
            n2, k2 = norm_list[j]
            if not k1 or not k2:
                continue
            ratio = SequenceMatcher(None, k1, k2).ratio()
            contido = (len(k1) >= 4 and k1 in k2) or (len(k2) >= 4 and k2 in k1)
            if ratio >= 0.78 or contido:
                similares.append({"a": n1, "b": n2, "similaridade": round(ratio, 2)})
    return similares, mojibake


def executar_verificacoes(
    orig: sqlite3.Connection,
    dest: sqlite3.Connection,
    mapa: MapaLegado,
    registro: RegistroMigracao,
) -> ResultadoVerificacao:
    """Executa todas as verificações críticas e informativas entre legado e destino."""
    del registro  # reservado para extensões futuras
    res = ResultadoVerificacao()

    # 1. Contagens exatas e >=
    for tab in ("produtos", "clientes", "vendedores", "vendas", "venda_itens", "despesas"):
        c_orig = int(orig.execute(f"SELECT COUNT(*) FROM {tab}").fetchone()[0])
        c_dest = int(dest.execute(f"SELECT COUNT(*) FROM {tab}").fetchone()[0])
        ok = c_orig == c_dest
        res.contagens.append({"tabela": tab, "legado": c_orig, "novo": c_dest, "regra": "=", "ok": ok})
        if not ok:
            res.falhas_criticas.append(f"Contagem divergente em {tab}: legado={c_orig}, novo={c_dest}")

    f_orig = int(orig.execute("SELECT COUNT(*) FROM fornecedores").fetchone()[0])
    f_dest = int(dest.execute("SELECT COUNT(*) FROM fornecedores").fetchone()[0])
    ok_forn = f_dest >= f_orig
    res.contagens.append({"tabela": "fornecedores", "legado": f_orig, "novo": f_dest, "regra": ">=", "ok": ok_forn})
    if not ok_forn:
        res.falhas_criticas.append(f"Fornecedores menor que legado: legado={f_orig}, novo={f_dest}")

    cats_raw = [
        r[0]
        for r in orig.execute(
            "SELECT categoria FROM despesas WHERE categoria IS NOT NULL AND TRIM(categoria) <> '' "
            "UNION SELECT categoria FROM custos_fixos WHERE categoria IS NOT NULL AND TRIM(categoria) <> ''"
        )
    ]
    cats_unif = {normalizar(mapa.unificar_categoria(c)) for c in cats_raw}
    cat_dest = int(dest.execute("SELECT COUNT(*) FROM categorias_despesa").fetchone()[0])
    ok_cat = cat_dest >= len(cats_unif)
    res.contagens.append(
        {"tabela": "categorias_despesa", "legado": len(cats_unif), "novo": cat_dest, "regra": ">=", "ok": ok_cat}
    )
    if not ok_cat:
        res.falhas_criticas.append(
            f"Categorias menor que legado unificado: legado={len(cats_unif)}, novo={cat_dest}"
        )

    # 2. Totais de vendas por ano e geral
    legado_por_ano: dict[str, tuple[Decimal, int]] = {}
    legado_total = Decimal("0")
    legado_qtd = 0
    for r in orig.execute("SELECT substr(data_venda, 1, 4) AS ano, valor_total FROM vendas"):
        ano = r["ano"] or "????"
        val = Decimal(str(r["valor_total"] or 0))
        soma_ant, qtd_ant = legado_por_ano.get(ano, (Decimal("0"), 0))
        legado_por_ano[ano] = (soma_ant + val, qtd_ant + 1)
        legado_total += val
        legado_qtd += 1

    novo_por_ano: dict[str, tuple[int, int]] = {}
    for r in dest.execute(
        "SELECT substr(data_venda, 1, 4) AS ano, COALESCE(SUM(total_cent), 0) AS s, COUNT(*) AS q "
        "FROM vendas GROUP BY ano"
    ):
        novo_por_ano[r["ano"] or "????"] = (int(r["s"]), int(r["q"]))

    novo_total_cent = int(dest.execute("SELECT COALESCE(SUM(total_cent), 0) FROM vendas").fetchone()[0])
    for ano in sorted(set(legado_por_ano) | set(novo_por_ano)):
        l_dec, l_q = legado_por_ano.get(ano, (Decimal("0"), 0))
        n_cent, n_q = novo_por_ano.get(ano, (0, 0))
        n_dec = Decimal(n_cent) / Decimal("100")
        diff = n_dec - l_dec
        tol = Decimal("0.005") * max(1, l_q)
        ok_ano = abs(diff) <= tol
        res.totais_vendas_ano.append(
            {"ano": ano, "qtd": n_q, "legado": l_dec, "novo_cent": n_cent, "diferenca": diff, "ok": ok_ano}
        )
        if not ok_ano:
            res.falhas_criticas.append(
                f"Soma vendas {ano} fora da tolerância: legado={l_dec}, novo={n_dec}, diff={diff}"
            )

    diff_geral = (Decimal(novo_total_cent) / Decimal("100")) - legado_total
    ok_geral = abs(diff_geral) <= Decimal("0.005") * max(1, legado_qtd)
    res.total_vendas_geral = {
        "qtd": legado_qtd,
        "legado": legado_total,
        "novo_cent": novo_total_cent,
        "diferenca": diff_geral,
        "ok": ok_geral,
    }
    if not ok_geral:
        res.falhas_criticas.append(
            f"Soma geral de vendas fora da tolerância: legado={legado_total}, diff={diff_geral}"
        )

    # 3. Soma das parcelas = total da venda / valor da despesa (e >= 1 parcela)
    v_parc_err = dest.execute(
        "SELECT v.id FROM vendas v LEFT JOIN parcelas p ON p.venda_id = v.id "
        "GROUP BY v.id HAVING COUNT(p.id) < 1 OR COALESCE(SUM(p.valor_cent), 0) <> v.total_cent"
    ).fetchall()
    if v_parc_err:
        res.falhas_criticas.append(
            f"{len(v_parc_err)} venda(s) com soma de parcelas diferente do total ou sem parcela (ex.: id={v_parc_err[0]['id']})"
        )

    d_parc_err = dest.execute(
        "SELECT d.id FROM despesas d LEFT JOIN parcelas p ON p.despesa_id = d.id "
        "GROUP BY d.id HAVING COUNT(p.id) < 1 OR COALESCE(SUM(p.valor_cent), 0) <> d.valor_cent"
    ).fetchall()
    if d_parc_err:
        res.falhas_criticas.append(
            f"{len(d_parc_err)} despesa(s) com soma de parcelas diferente do valor ou sem parcela (ex.: id={d_parc_err[0]['id']})"
        )

    # 4. Estoque de cada produto = legado e = soma dos movimentos
    est_legado = {
        int(r["id"]): int(r["quantidade_estoque"] or 0)
        for r in orig.execute("SELECT id, quantidade_estoque FROM produtos")
    }
    est_err: list[str] = []
    for r in dest.execute(
        "SELECT p.id, p.codigo, p.estoque, COALESCE(SUM(m.quantidade), 0) AS soma_mov "
        "FROM produtos p LEFT JOIN movimentos_estoque m ON m.produto_id = p.id GROUP BY p.id"
    ):
        pid = int(r["id"])
        esperado = est_legado.get(pid)
        if int(r["estoque"]) != esperado or int(r["estoque"]) != int(r["soma_mov"]):
            est_err.append(f"id={pid} ({r['codigo']}): legado={esperado}, novo={r['estoque']}, mov={r['soma_mov']}")
    if est_err:
        res.falhas_criticas.append(f"Divergência de estoque em {len(est_err)} produto(s): {est_err[:3]}")

    # 5. PRAGMAs de integridade
    fk_erros = dest.execute("PRAGMA foreign_key_check").fetchall()
    if fk_erros:
        res.falhas_criticas.append(f"PRAGMA foreign_key_check encontrou {len(fk_erros)} violação(ões).")

    integridade = [r[0] for r in dest.execute("PRAGMA integrity_check").fetchall()]
    if integridade != ["ok"]:
        res.falhas_criticas.append(f"PRAGMA integrity_check falhou: {integridade}")

    res.criticas_ok = len(res.falhas_criticas) == 0

    # --- INFORMATIVAS ---
    status_v_leg = {
        int(r["id"]): (r["numero_pedido"], _norm_status_legado(r["status_pagamento"]))
        for r in orig.execute("SELECT id, numero_pedido, status_pagamento FROM vendas")
    }
    for r in dest.execute("SELECT venda_id, status_pagamento FROM vw_situacao_venda"):
        vid = int(r["venda_id"])
        num_leg, st_leg = status_v_leg[vid]
        if r["status_pagamento"] != st_leg:
            res.divergencias_status_vendas.append(
                {"venda_id": vid, "pedido_legado": num_leg, "legado": st_leg, "derivado": r["status_pagamento"]}
            )

    status_d_leg = {
        int(r["id"]): (r["fornecedor"], _norm_status_legado(r["status_pagamento"]))
        for r in orig.execute("SELECT id, fornecedor, status_pagamento FROM despesas")
    }
    for r in dest.execute("SELECT despesa_id, status_pagamento FROM vw_situacao_despesa"):
        did = int(r["despesa_id"])
        forn_leg, st_leg = status_d_leg[did]
        if r["status_pagamento"] != st_leg:
            res.divergencias_status_despesas.append(
                {"despesa_id": did, "fornecedor": forn_leg, "legado": st_leg, "derivado": r["status_pagamento"]}
            )

    rec_leg = sum(
        (Decimal(str(r[0] or 0)) for r in orig.execute(
            "SELECT valor FROM lancamentos_financeiros WHERE tipo = 'Receita' AND LOWER(status) NOT IN ('pago','cancelado')"
        )),
        Decimal("0"),
    )
    pag_leg_lanc = sum(
        (Decimal(str(r[0] or 0)) for r in orig.execute(
            "SELECT valor FROM lancamentos_financeiros WHERE tipo = 'Despesa' AND LOWER(status) NOT IN ('pago','cancelado')"
        )),
        Decimal("0"),
    )
    pag_leg_sem_lanc = sum(
        (Decimal(str(r[0] or 0)) for r in orig.execute(
            "SELECT d.valor FROM despesas d LEFT JOIN lancamentos_financeiros l ON l.referencia_despesa_id = d.id "
            "WHERE l.id IS NULL AND LOWER(COALESCE(d.status_pagamento, 'pendente')) <> 'pago'"
        )),
        Decimal("0"),
    )
    rec_novo = int(
        dest.execute(
            "SELECT COALESCE(SUM(valor_cent), 0) FROM parcelas WHERE venda_id IS NOT NULL AND status = 'PENDENTE'"
        ).fetchone()[0]
    )
    pag_novo = int(
        dest.execute(
            "SELECT COALESCE(SUM(valor_cent), 0) FROM parcelas WHERE despesa_id IS NOT NULL AND status = 'PENDENTE'"
        ).fetchone()[0]
    )
    res.pendentes = {
        "a_receber_legado": rec_leg,
        "a_receber_novo_cent": rec_novo,
        "a_pagar_legado": pag_leg_lanc + pag_leg_sem_lanc,
        "a_pagar_novo_cent": pag_novo,
    }

    todos_forn = [r[0] for r in dest.execute("SELECT nome FROM fornecedores ORDER BY nome")]
    res.fornecedores_similares, res.fornecedores_mojibake = _detectar_fornecedores_suspeitos(todos_forn)
    return res
