"""Geração do relatório Markdown e do resumo de console da migração."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from app.util.dinheiro import brl
from scripts._migrar_conversoes import RegistroMigracao
from scripts._migrar_verificacao import ResultadoVerificacao


def gerar_relatorio_md(
    origem: Path,
    destino: Path,
    verif: ResultadoVerificacao,
    registro: RegistroMigracao,
    data_execucao: str,
) -> str:
    """Gera o relatório completo de reconciliação em Markdown."""
    linhas: list[str] = [
        "# Relatório de Migração — La Vie en Parfum (Legado → v2)",
        "",
        f"- **Executado em:** {data_execucao}",
        f"- **Origem (somente leitura):** `{origem}`",
        f"- **Destino:** `{destino}`",
        f"- **Status das verificações críticas:** {'✅ TODAS APROVADAS' if verif.criticas_ok else '❌ FALHOU'}",
        "",
    ]

    if verif.falhas_criticas:
        linhas += ["## ❌ Falhas Críticas", ""]
        linhas += [f"- {f}" for f in verif.falhas_criticas]
        linhas.append("")

    linhas += [
        "## 1. Contagem de Registros",
        "",
        "| Tabela | Legado | Novo (v2) | Regra | Status |",
        "|---|---:|---:|:---:|:---:|",
    ]
    for c in verif.contagens:
        linhas.append(
            f"| `{c['tabela']}` | {c['legado']} | {c['novo']} | `{c['regra']}` | {'✅' if c['ok'] else '❌'} |"
        )

    linhas += [
        "",
        "## 2. Reconciliação de Vendas (por ano e geral)",
        "",
        "| Ano | Qtd. | Legado (R$) | Novo v2 | Diferença (R$) | Status |",
        "|---|---:|---:|---:|---:|:---:|",
    ]
    for a in verif.totais_vendas_ano:
        linhas.append(
            f"| {a['ano']} | {a['qtd']} | R$ {a['legado']:,.2f} | {brl(a['novo_cent'])} | {a['diferenca']:+.4f} | {'✅' if a['ok'] else '❌'} |"
        )
    g = verif.total_vendas_geral
    linhas.append(
        f"| **TOTAL** | **{g['qtd']}** | **R$ {g['legado']:,.2f}** | **{brl(g['novo_cent'])}** | **{g['diferenca']:+.4f}** | **{'✅' if g['ok'] else '❌'}** |"
    )

    p = verif.pendentes
    diff_rec = Decimal(p["a_receber_novo_cent"]) / Decimal("100") - p["a_receber_legado"]
    diff_pag = Decimal(p["a_pagar_novo_cent"]) / Decimal("100") - p["a_pagar_legado"]
    linhas += [
        "",
        "## 3. Pendentes (A Receber / A Pagar)",
        "",
        "| Carteira | Legado (R$) | Novo v2 | Diferença (R$) |",
        "|---|---:|---:|---:|",
        f"| A Receber (vendas) | R$ {p['a_receber_legado']:,.2f} | {brl(p['a_receber_novo_cent'])} | {diff_rec:+.4f} |",
        f"| A Pagar (despesas) | R$ {p['a_pagar_legado']:,.2f} | {brl(p['a_pagar_novo_cent'])} | {diff_pag:+.4f} |",
        "",
        "## 4. Notas e Aproximações",
        "",
        "- `venda_itens.custo_unit_cent`: preenchido com o custo de produção atual do produto no legado (aproximação histórica, pois o legado não gravava snapshot de custo por item).",
        "- `cartoes_credito`: `dia_fechamento` e `dia_vencimento` migrados como `NULL` (configurar depois).",
        "- `config.senha_hash`: inicializada para `lavie123` (`hashlib.scrypt` com salt aleatório).",
        "",
        "## 5. Divergências de Status Derivado × Legado",
        "",
        f"- **Vendas divergentes:** {len(verif.divergencias_status_vendas)}",
        f"- **Despesas divergentes:** {len(verif.divergencias_status_despesas)}",
    ]
    for d in verif.divergencias_status_vendas:
        linhas.append(f"  - Venda #{d['venda_id']} ({d['pedido_legado']}): legado={d['legado']} × derivado={d['derivado']}")
    for d in verif.divergencias_status_despesas:
        linhas.append(f"  - Despesa #{d['despesa_id']} ({d['fornecedor']}): legado={d['legado']} × derivado={d['derivado']}")

    linhas += ["", f"## 6. Códigos de Produto Renomeados ({len(registro.codigos_renomeados)})", ""]
    if registro.codigos_renomeados:
        linhas += ["| ID | Produto | Código Original | Novo Código |", "|---:|---|---|---|"]
        for item in registro.codigos_renomeados:
            linhas.append(f"| {item['id']} | {item['nome']} | `{item['original']}` | `{item['novo']}` |")
    else:
        linhas.append("Nenhum.")

    linhas += ["", f"## 7. Pedidos Renumerados ({len(registro.pedidos_renumerados)})", ""]
    if registro.pedidos_renumerados:
        linhas += ["| Venda ID | Pedido Legado | Novo Número |", "|---:|---|---:|"]
        for item in registro.pedidos_renumerados[:20]:
            linhas.append(f"| {item['venda_id']} | `{item['original']}` | `PED-{item['novo']:04d}` |")
        if len(registro.pedidos_renumerados) > 20:
            ult = registro.pedidos_renumerados[-1]
            linhas.append(
                f"\n*(+ {len(registro.pedidos_renumerados) - 20} pedidos omitidos; último: `{ult['original']}` → `PED-{ult['novo']:04d}`)*"
            )
    else:
        linhas.append("Nenhum.")

    linhas += ["", f"## 8. Vendedores Não Encontrados / Ignorados ({len(registro.vendedores_nao_encontrados)})", ""]
    for v in registro.vendedores_nao_encontrados:
        linhas.append(f"- Venda #{v['venda_id']} ({v['pedido']}): `{v['vendedor']}` ({v['motivo']})")
    if not registro.vendedores_nao_encontrados:
        linhas.append("Nenhum.")

    linhas += ["", f"## 9. Fornecedores Criados Automaticamente ({len(registro.fornecedores_criados)})", ""]
    for nome in sorted(registro.fornecedores_criados):
        linhas.append(f"- {nome}")
    if not registro.fornecedores_criados:
        linhas.append("Nenhum.")

    linhas += ["", "## 10. Possíveis Fornecedores Duplicados / Encoding Suspeito", ""]
    if verif.fornecedores_mojibake:
        linhas.append("**Nomes com possível erro de acentuação (mojibake):**")
        linhas += [f"- `{n}`" for n in verif.fornecedores_mojibake]
        linhas.append("")
    if verif.fornecedores_similares:
        linhas.append("**Pares de nomes parecidos (avaliar unificação em `scripts/mapa_legado.json`):**")
        linhas += [f"- `{par['a']}` ↔ `{par['b']}` (similaridade {par['similaridade']})" for par in verif.fornecedores_similares]
    if not verif.fornecedores_mojibake and not verif.fornecedores_similares:
        linhas.append("Nenhum par suspeito identificado.")

    linhas += ["", f"## 11. Datas de Nascimento Não Reconhecidas ({len(registro.datas_nao_reconhecidas)})", ""]
    for item in registro.datas_nao_reconhecidas:
        linhas.append(f"- {item['entidade']} #{item['id']} ({item['nome']}): `{item['valor']}`")
    if not registro.datas_nao_reconhecidas:
        linhas.append("Nenhuma.")

    linhas += ["", f"## 12. Diferenças de Arredondamento ({len(registro.diferencas_arredondamento)})", ""]
    for item in registro.diferencas_arredondamento:
        linhas.append(
            f"- {item['origem']}: legado `{item['valor_legado']}` → `{brl(item['valor_cent'])}` (dif. {item['diferenca_reais']})"
        )
    if not registro.diferencas_arredondamento:
        linhas.append("Nenhuma.")

    linhas += ["", f"## 13. Fretes Ajustados ({len(registro.fretes_ajustados)})", ""]
    for item in registro.fretes_ajustados:
        linhas.append(
            f"- Venda #{item['venda_id']} ({item['pedido']}): acrescido {brl(item['ajuste_cent'])} ao frete."
        )
    if not registro.fretes_ajustados:
        linhas.append("Nenhum.")

    linhas += ["", f"## 14. Fechamentos de Comissão sem Despesa Vinculada ({len(registro.fechamentos_sem_despesa)})", ""]
    com_valor = [f for f in registro.fechamentos_sem_despesa if f["valor_cent"] > 0]
    zerados = [f for f in registro.fechamentos_sem_despesa if f["valor_cent"] == 0]
    linhas.append(f"- Com valor > R$ 0,00: **{len(com_valor)}**")
    linhas.append(f"- Com valor R$ 0,00 (vendedores sem comissão): **{len(zerados)}**")
    for f in com_valor:
        linhas.append(f"  - {f['vendedor']} ({f['competencia']}): {brl(f['valor_cent'])} ({f['qtd_vendas']} vendas)")
    if registro.vendas_comissao_sem_vendedor:
        linhas.append(f"- Vendas com `comissao_processada=1` mas sem vendedor: {len(registro.vendas_comissao_sem_vendedor)}")
        for item in registro.vendas_comissao_sem_vendedor:
            linhas.append(f"  - Venda #{item['venda_id']} ({item['pedido']})")

    if registro.custos_fixos_duplicados:
        linhas += ["", f"## 15. Custos Fixos Duplicados na Mesma Competência ({len(registro.custos_fixos_duplicados)})", ""]
        for item in registro.custos_fixos_duplicados:
            linhas.append(
                f"- Despesa #{item['despesa_id']} ({item['fornecedor']}, comp. {item['competencia']}): `custo_fixo_id` deixado como `NULL`."
            )

    if registro.parcelas_ajustadas:
        linhas += ["", f"## 16. Parcelas Ajustadas por Arredondamento ({len(registro.parcelas_ajustadas)})", ""]
        for item in registro.parcelas_ajustadas:
            linhas.append(f"- {item['origem']}: ajuste de {brl(item['ajuste_cent'])} na última parcela.")

    linhas.append("")
    return "\n".join(linhas)


def gerar_resumo_console(verif: ResultadoVerificacao, registro: RegistroMigracao, relatorio_path: Path) -> str:
    """Resumo conciso para o terminal."""
    status = "SUCESSO" if verif.criticas_ok else "FALHA CRITICA"
    partes = [f"=== Migracao Legado -> v2: {status} ==="]
    for c in verif.contagens:
        marca = "OK" if c["ok"] else "ERRO"
        partes.append(f"  [{marca}] {c['tabela']:<20} legado={c['legado']:<5} novo={c['novo']}")
    g = verif.total_vendas_geral
    partes.append(
        f"  Vendas total: legado=R$ {g['legado']:,.2f} | novo={brl(g['novo_cent'])} | diff={g['diferenca']:+.4f}"
    )
    p = verif.pendentes
    partes.append(
        f"  Pendentes: receber={brl(p['a_receber_novo_cent'])} | pagar={brl(p['a_pagar_novo_cent'])}"
    )
    partes.append(
        f"  Informativos: codigos_renomeados={len(registro.codigos_renomeados)}, "
        f"pedidos_renumerados={len(registro.pedidos_renumerados)}, "
        f"fornecedores_criados={len(registro.fornecedores_criados)}, "
        f"fretes_ajustados={len(registro.fretes_ajustados)}, "
        f"arredondamentos={len(registro.diferencas_arredondamento)}"
    )
    if verif.falhas_criticas:
        partes.append("  FALHAS CRITICAS:")
        partes += [f"    - {f}" for f in verif.falhas_criticas]
    partes.append(f"  Relatorio salvo em: {relatorio_path}")
    return "\n".join(partes)
