"""Migração de custos fixos, despesas, parcelas de despesas e fechamentos de comissão."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.enums import TipoDespesa
from app.util.datas import competencia, hoje
from app.util.dinheiro import aplicar_percentual
from app.util.texto import normalizar
from scripts._migrar_conversoes import (
    MapaLegado,
    RegistroMigracao,
    extrair_competencia_comissao,
    extrair_competencia_fixa,
    extrair_fornecedor_comissao,
    extrair_primeiro_nome_comissao,
    float_para_centavos,
    mapear_forma_despesa,
    mapear_tipo_despesa,
    normalizar_data,
    normalizar_data_hora,
    trim_ou_none,
)
from scripts._migrar_vendas import ajustar_soma_parcelas


def migrar_despesas_e_comissoes(
    orig: sqlite3.Connection,
    dest: sqlite3.Connection,
    mapa: MapaLegado,
    reg: RegistroMigracao,
    ctx: dict[str, Any],
    vendas_comissao: list[dict[str, Any]],
) -> None:
    """Migra custos_fixos, despesas, parcelas de pagamento e fechamentos_comissao."""
    forn_por_norm = ctx["forn_por_norm"]
    cat_por_norm = ctx["cat_por_norm"]
    vend_por_norm = ctx["vend_por_norm"]
    vend_por_primeiro = ctx["vend_por_primeiro"]
    vend_nomes = ctx["vend_nomes"]

    despesas_rows = orig.execute("SELECT * FROM despesas ORDER BY id").fetchall()
    lanc_por_desp: dict[int, list[sqlite3.Row]] = {}
    for lanc in orig.execute(
        "SELECT * FROM lancamentos_financeiros WHERE referencia_despesa_id IS NOT NULL "
        "ORDER BY data_vencimento, id"
    ):
        lanc_por_desp.setdefault(int(lanc["referencia_despesa_id"]), []).append(lanc)

    # Competência mais antiga já gerada para cada custo fixo
    cf_menor_comp: dict[str, str] = {}
    cf_forma: dict[str, str] = {}
    for d in despesas_rows:
        desc = d["descricao"] or ""
        if "[Custo Fixo]" in desc or "fixa" in normalizar(d["tipo_despesa"]):
            chave_f = normalizar(mapa.unificar_fornecedor(d["fornecedor"] or ""))
            comp = extrair_competencia_fixa(desc, normalizar_data(d["data_compra"]))
            if comp and (chave_f not in cf_menor_comp or comp < cf_menor_comp[chave_f]):
                cf_menor_comp[chave_f] = comp
            if chave_f not in cf_forma and d["forma_pagamento"]:
                cf_forma[chave_f] = mapear_forma_despesa(d["forma_pagamento"])

    # 1. custos_fixos
    cf_por_norm: dict[str, int] = {}
    comp_atual = competencia(hoje())
    for r in orig.execute("SELECT * FROM custos_fixos ORDER BY id"):
        nome_cf = (r["nome"] or "").strip()
        chave_f = normalizar(mapa.unificar_fornecedor(nome_cf))
        fornecedor_id = forn_por_norm[chave_f]
        cat_nome = mapa.unificar_categoria(r["categoria"] or "")
        categoria_id = cat_por_norm.get(normalizar(cat_nome)) if cat_nome else None
        valor_cent = float_para_centavos(r["valor"], registro=reg, origem=f"custo_fixo #{r['id']}")
        inicio = cf_menor_comp.get(chave_f, comp_atual)
        forma = cf_forma.get(chave_f, "PIX")
        dest.execute(
            "INSERT INTO custos_fixos "
            "(id, fornecedor_id, categoria_id, descricao, valor_cent, dia_vencimento, "
            "forma_pagamento, conta_id, cartao_id, inicio, fim, ativo) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL, ?)",
            (
                int(r["id"]), fornecedor_id, categoria_id, nome_cf, valor_cent,
                int(r["dia_vencimento"]), forma, inicio, 1 if r["ativo"] else 0,
            ),
        )
        cf_por_norm[chave_f] = int(r["id"])

    # 2. despesas + parcelas
    desp_comissao_map: dict[tuple[int, str], dict[str, Any]] = {}
    usados_cf_comp: set[tuple[int, str]] = set()

    for d in despesas_rows:
        did = int(d["id"])
        lancs = lanc_por_desp.get(did, [])
        cat_unif = mapa.unificar_categoria(d["categoria"] or "")
        categoria_id = cat_por_norm.get(normalizar(cat_unif)) if cat_unif else None
        data_compra = normalizar_data(d["data_compra"]) or hoje().isoformat()
        criado_em = normalizar_data_hora(d["data_compra"])
        valor_cent = float_para_centavos(d["valor"], registro=reg, origem=f"despesa #{did} ({d['fornecedor']})")
        forma = mapear_forma_despesa(d["forma_pagamento"])
        desc = trim_ou_none(d["descricao"])

        eh_comissao = normalizar(cat_unif) == "comissoes" or bool(extrair_fornecedor_comissao(d["fornecedor"]))
        fornecedor_id: int | None = None
        vendedor_id: int | None = None
        custo_fixo_id: int | None = None
        comp: str | None = None

        if eh_comissao:
            tipo = TipoDespesa.COMISSAO.value
            primeiro = extrair_primeiro_nome_comissao(d["fornecedor"], desc)
            if primeiro:
                vendedor_id = vend_por_primeiro.get(normalizar(primeiro)) or vend_por_norm.get(normalizar(primeiro))
            if vendedor_id is None:
                cand = extrair_fornecedor_comissao(d["fornecedor"]) or ""
                vendedor_id = vend_por_norm.get(normalizar(cand))
            if vendedor_id is None:
                raise ValueError(f"Vendedor de comissão não identificado na despesa #{did}: {d['fornecedor']!r}")
            comp = extrair_competencia_comissao(desc, data_compra)
        else:
            tipo = mapear_tipo_despesa(d["tipo_despesa"], len(lancs))
            chave_f = normalizar(mapa.unificar_fornecedor(d["fornecedor"] or ""))
            fornecedor_id = forn_por_norm[chave_f]
            if tipo == TipoDespesa.FIXA.value or (desc and "[Custo Fixo]" in desc):
                tipo = TipoDespesa.FIXA.value
                comp = extrair_competencia_fixa(desc, data_compra)
                cf_id = cf_por_norm.get(chave_f)
                if cf_id is not None and comp is not None:
                    if (cf_id, comp) in usados_cf_comp:
                        reg.custos_fixos_duplicados.append(
                            {"despesa_id": did, "fornecedor": d["fornecedor"], "competencia": comp}
                        )
                    else:
                        custo_fixo_id = cf_id
                        usados_cf_comp.add((cf_id, comp))

        dest.execute(
            "INSERT INTO despesas "
            "(id, tipo, data_compra, fornecedor_id, vendedor_id, categoria_id, descricao, "
            "valor_cent, forma_pagamento, conta_id, cartao_id, custo_fixo_id, competencia, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                did, tipo, data_compra, fornecedor_id, vendedor_id, categoria_id, desc,
                valor_cent, forma, d["conta_id"], d["cartao_id"], custo_fixo_id, comp, criado_em,
            ),
        )

        if eh_comissao and vendedor_id is not None and comp is not None:
            desp_comissao_map.setdefault(
                (vendedor_id, comp), {"id": did, "valor_cent": valor_cent, "criado_em": criado_em}
            )

        data_pag_desp = normalizar_data(d["data_pagamento"])
        if lancs:
            vals = [
                float_para_centavos(l["valor"], registro=reg, origem=f"lancamento #{l['id']} despesa #{did}")
                for l in lancs
            ]
            vals = ajustar_soma_parcelas(vals, valor_cent, reg, f"despesa #{did}")
            total_parc = len(lancs)
            for idx, (lanc, v_cent) in enumerate(zip(lancs, vals), start=1):
                venc = normalizar_data(lanc["data_vencimento"]) or data_pag_desp or data_compra
                st_parc = "PAGO" if normalizar(lanc["status"]) == "pago" else "PENDENTE"
                pago_em = (
                    normalizar_data(lanc["data_pagamento"]) or data_pag_desp or venc
                    if st_parc == "PAGO" else None
                )
                dest.execute(
                    "INSERT INTO parcelas (venda_id, despesa_id, numero, total_parcelas, valor_cent, "
                    "vencimento, forma_pagamento, status, pago_em, conta_id) "
                    "VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (did, idx, total_parc, v_cent, venc, forma, st_parc, pago_em, d["conta_id"]),
                )
        else:
            venc = data_pag_desp or data_compra
            st_parc = "PAGO" if normalizar(d["status_pagamento"]) == "pago" else "PENDENTE"
            pago_em = (data_pag_desp or venc) if st_parc == "PAGO" else None
            dest.execute(
                "INSERT INTO parcelas (venda_id, despesa_id, numero, total_parcelas, valor_cent, "
                "vencimento, forma_pagamento, status, pago_em, conta_id) "
                "VALUES (NULL, ?, 1, 1, ?, ?, ?, ?, ?, ?)",
                (did, valor_cent, venc, forma, st_parc, pago_em, d["conta_id"]),
            )

    # 3. fechamentos_comissao
    grupos: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for v in vendas_comissao:
        if v["vendedor_id"] is None:
            reg.vendas_comissao_sem_vendedor.append({"venda_id": v["id"], "pedido": v["pedido"]})
            continue
        grupos.setdefault((int(v["vendedor_id"]), v["competencia"]), []).append(v)

    for (vid, comp), lista in sorted(grupos.items(), key=lambda x: (x[0][1], x[0][0])):
        desp_info = desp_comissao_map.get((vid, comp))
        if desp_info is not None:
            despesa_id = desp_info["id"]
            valor_cent = desp_info["valor_cent"]
            observacao = None
            criado_em = desp_info["criado_em"]
        else:
            despesa_id = None
            valor_cent = sum(
                aplicar_percentual(v["base_cent"], v["percentual_comissao"]) for v in lista
            )
            observacao = "Legado — sem despesa vinculada"
            criado_em = max(v["data_venda"] for v in lista)
            reg.fechamentos_sem_despesa.append(
                {
                    "vendedor": vend_nomes.get(vid, f"#{vid}"),
                    "competencia": comp,
                    "valor_cent": valor_cent,
                    "qtd_vendas": len(lista),
                }
            )

        cur = dest.execute(
            "INSERT INTO fechamentos_comissao (vendedor_id, competencia, valor_cent, despesa_id, observacao, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (vid, comp, valor_cent, despesa_id, observacao, criado_em),
        )
        fechamento_id = int(cur.lastrowid)
        dest.executemany(
            "UPDATE vendas SET fechamento_comissao_id = ? WHERE id = ?",
            [(fechamento_id, v["id"]) for v in lista],
        )
