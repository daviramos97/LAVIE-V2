"""Migração de vendas, venda_itens e parcelas de recebimento."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.enums import StatusVenda
from app.util.datas import competencia
from app.util.texto import normalizar
from scripts._migrar_conversoes import (
    MapaLegado,
    RegistroMigracao,
    extrair_numero_pedido,
    float_para_centavos,
    mapear_forma_venda,
    mapear_status_entrega,
    mapear_status_parcela,
    normalizar_data,
    normalizar_data_hora,
    trim_ou_none,
)


def ajustar_soma_parcelas(
    valores: list[int], alvo_cent: int, reg: RegistroMigracao, origem: str
) -> list[int]:
    """Garante que a soma das parcelas bate exatamente com o total (ajusta a última se necessário)."""
    diff = alvo_cent - sum(valores)
    if diff != 0 and valores:
        valores[-1] += diff
        reg.parcelas_ajustadas.append({"origem": origem, "ajuste_cent": diff})
    return valores


def migrar_vendas(
    orig: sqlite3.Connection,
    dest: sqlite3.Connection,
    mapa: MapaLegado,
    reg: RegistroMigracao,
    ctx: dict[str, Any],
) -> tuple[int, list[dict[str, Any]]]:
    """Migra vendas, venda_itens e parcelas de vendas. Retorna (max_numero, vendas_com_comissao)."""
    vendas_rows = orig.execute("SELECT * FROM vendas ORDER BY id").fetchall()

    usados: set[int] = set()
    parsed: dict[int, int | None] = {}
    for r in vendas_rows:
        n = extrair_numero_pedido(r["numero_pedido"])
        if n is not None and n not in usados:
            parsed[int(r["id"])] = n
            usados.add(n)
        else:
            parsed[int(r["id"])] = None
    max_num = max(usados, default=0)

    itens_por_venda: dict[int, list[sqlite3.Row]] = {}
    for item in orig.execute("SELECT * FROM venda_itens ORDER BY id"):
        itens_por_venda.setdefault(int(item["venda_id"]), []).append(item)

    lanc_por_venda: dict[int, list[sqlite3.Row]] = {}
    for lanc in orig.execute(
        "SELECT * FROM lancamentos_financeiros WHERE referencia_venda_id IS NOT NULL "
        "ORDER BY data_vencimento, id"
    ):
        lanc_por_venda.setdefault(int(lanc["referencia_venda_id"]), []).append(lanc)

    vendas_comissao: list[dict[str, Any]] = []
    produtos_info = ctx["produtos_info"]
    vend_por_norm = ctx["vend_por_norm"]

    for r in vendas_rows:
        vid = int(r["id"])
        numero = parsed[vid]
        if numero is None:
            max_num += 1
            numero = max_num
            reg.pedidos_renumerados.append(
                {"venda_id": vid, "original": r["numero_pedido"] or "", "novo": numero}
            )

        data_venda = normalizar_data_hora(r["data_venda"])
        vendedor_bruto = trim_ou_none(r["vendedor"])
        vendedor_id: int | None = None
        if vendedor_bruto:
            mapeado, nome_map = mapa.mapear_vendedor(vendedor_bruto)
            if mapeado and nome_map is None:
                reg.vendedores_nao_encontrados.append(
                    {
                        "venda_id": vid, "pedido": r["numero_pedido"],
                        "vendedor": vendedor_bruto, "motivo": "mapeado para NULL (mapa_legado.json)",
                    }
                )
            elif nome_map:
                vendedor_id = vend_por_norm.get(normalizar(nome_map))
                if vendedor_id is None:
                    reg.vendedores_nao_encontrados.append(
                        {
                            "venda_id": vid, "pedido": r["numero_pedido"],
                            "vendedor": vendedor_bruto, "motivo": "não encontrado na tabela vendedores",
                        }
                    )

        itens_convertidos: list[dict[str, Any]] = []
        for it in itens_por_venda.get(vid, []):
            pid = int(it["produto_id"])
            pinfo = produtos_info[pid]
            qtd = int(it["quantidade"])
            preco_u = float_para_centavos(it["preco_unitario"], registro=reg, origem=f"venda #{vid} item #{it['id']} preco")
            sub = float_para_centavos(it["subtotal"], registro=reg, origem=f"venda #{vid} item #{it['id']} subtotal")
            desc = qtd * preco_u - sub
            if desc < 0:
                preco_u = (sub + qtd - 1) // qtd
                desc = qtd * preco_u - sub
            itens_convertidos.append(
                {
                    "id": int(it["id"]), "produto_id": pid, "produto_nome": pinfo["nome"],
                    "quantidade": qtd, "preco_unit_cent": preco_u, "custo_unit_cent": pinfo["custo_cent"],
                    "desconto_cent": desc, "subtotal_cent": sub,
                }
            )

        subtotal_cent = sum(i["subtotal_cent"] for i in itens_convertidos)
        frete_cent = float_para_centavos(r["valor_frete"], registro=reg, origem=f"venda #{vid} frete")
        total_cent = float_para_centavos(r["valor_total"], registro=reg, origem=f"venda #{vid} total")
        desconto_cent = subtotal_cent + frete_cent - total_cent
        if desconto_cent < 0:
            ajuste = -desconto_cent
            frete_cent += ajuste
            desconto_cent = 0
            reg.fretes_ajustados.append({"venda_id": vid, "pedido": r["numero_pedido"], "ajuste_cent": ajuste})
        elif desconto_cent > subtotal_cent:
            excesso = desconto_cent - subtotal_cent
            frete_cent = max(0, frete_cent - excesso)
            desconto_cent = subtotal_cent

        cancelada = normalizar(r["status_pagamento"]) == "cancelado"
        status_venda = StatusVenda.CANCELADA.value if cancelada else StatusVenda.ATIVA.value
        cancelada_em = data_venda if cancelada else None
        status_entrega = mapear_status_entrega(r["status_entrega"])
        entregue_em = data_venda if status_entrega == "ENTREGUE" else None
        forma = mapear_forma_venda(r["forma_pagamento"])
        pct_com = float(r["percentual_comissao"] or 0.0)

        dest.execute(
            "INSERT INTO vendas "
            "(id, numero, data_venda, cliente_id, cliente_nome_avulso, vendedor_id, "
            "percentual_comissao, subtotal_cent, desconto_cent, frete_cent, total_cent, "
            "forma_pagamento, status, cancelada_em, status_entrega, entregue_em, "
            "observacoes, fechamento_comissao_id, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)",
            (
                vid, numero, data_venda, r["cliente_id"], trim_ou_none(r["cliente_nome_avulso"]),
                vendedor_id, pct_com, subtotal_cent, desconto_cent, frete_cent, total_cent,
                forma, status_venda, cancelada_em, status_entrega, entregue_em,
                trim_ou_none(r["observacoes"]), data_venda,
            ),
        )

        for it in itens_convertidos:
            dest.execute(
                "INSERT INTO venda_itens "
                "(id, venda_id, produto_id, produto_nome, quantidade, preco_unit_cent, custo_unit_cent, desconto_cent, subtotal_cent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    it["id"], vid, it["produto_id"], it["produto_nome"], it["quantidade"],
                    it["preco_unit_cent"], it["custo_unit_cent"], it["desconto_cent"], it["subtotal_cent"],
                ),
            )

        lancs = lanc_por_venda.get(vid, [])
        data_pag_real = normalizar_data(r["data_pagamento_real"])
        if lancs:
            vals = [
                float_para_centavos(l["valor"], registro=reg, origem=f"lancamento #{l['id']} venda #{vid}")
                for l in lancs
            ]
            vals = ajustar_soma_parcelas(vals, total_cent, reg, f"venda #{vid}")
            total_parc = len(lancs)
            for idx, (lanc, v_cent) in enumerate(zip(lancs, vals), start=1):
                venc = normalizar_data(lanc["data_vencimento"]) or data_venda[:10]
                if cancelada:
                    st_parc, pago_em = "CANCELADO", None
                else:
                    st_parc = mapear_status_parcela(lanc["status"])
                    if st_parc == "CANCELADO":
                        st_parc = "PENDENTE"
                    pago_em = (
                        normalizar_data(lanc["data_pagamento"]) or data_pag_real or venc
                        if st_parc == "PAGO" else None
                    )
                dest.execute(
                    "INSERT INTO parcelas (venda_id, despesa_id, numero, total_parcelas, valor_cent, "
                    "vencimento, forma_pagamento, status, pago_em, conta_id) "
                    "VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, NULL)",
                    (vid, idx, total_parc, v_cent, venc, forma, st_parc, pago_em),
                )
        else:
            venc = data_venda[:10]
            if cancelada:
                st_parc, pago_em = "CANCELADO", None
            else:
                st_parc = "PAGO" if normalizar(r["status_pagamento"]) == "pago" else "PENDENTE"
                pago_em = (data_pag_real or venc) if st_parc == "PAGO" else None
            dest.execute(
                "INSERT INTO parcelas (venda_id, despesa_id, numero, total_parcelas, valor_cent, "
                "vencimento, forma_pagamento, status, pago_em, conta_id) "
                "VALUES (?, NULL, 1, 1, ?, ?, ?, ?, ?, NULL)",
                (vid, total_cent, venc, forma, st_parc, pago_em),
            )

        if r["comissao_processada"]:
            vendas_comissao.append(
                {
                    "id": vid, "pedido": r["numero_pedido"], "vendedor_id": vendedor_id,
                    "competencia": competencia(data_venda), "data_venda": data_venda,
                    "base_cent": subtotal_cent - desconto_cent, "percentual_comissao": pct_com,
                }
            )

    return max_num, vendas_comissao
