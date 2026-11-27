"""Migração dos cadastros base (categorias, vendedores, fornecedores, clientes, contas, cartões, produtos e estoque)."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.util.datas import agora
from app.util.texto import normalizar
from scripts._migrar_conversoes import (
    MapaLegado,
    RegistroMigracao,
    extrair_fornecedor_comissao,
    float_para_centavos,
    mapear_genero,
    normalizar_data_hora,
    parse_data_nascimento,
    so_digitos_ou_none,
    trim_ou_none,
)


def migrar_cadastros(
    orig: sqlite3.Connection,
    dest: sqlite3.Connection,
    mapa: MapaLegado,
    reg: RegistroMigracao,
) -> dict[str, Any]:
    """Migra todos os cadastros e reconstrói estoque via movimentos_estoque."""
    agora_str = agora()

    # 1. categorias_despesa
    cat_por_norm: dict[str, int] = {
        normalizar(r["nome"]): int(r["id"])
        for r in dest.execute("SELECT id, nome FROM categorias_despesa")
    }
    cats_legado = orig.execute(
        "SELECT DISTINCT categoria FROM despesas WHERE categoria IS NOT NULL AND TRIM(categoria) <> '' "
        "UNION SELECT DISTINCT categoria FROM custos_fixos WHERE categoria IS NOT NULL AND TRIM(categoria) <> ''"
    ).fetchall()
    for row in cats_legado:
        nome = mapa.unificar_categoria(row[0])
        chave = normalizar(nome)
        if chave and chave not in cat_por_norm:
            dest.execute("INSERT OR IGNORE INTO categorias_despesa (nome) VALUES (?)", (nome,))
            novo_id = dest.execute(
                "SELECT id FROM categorias_despesa WHERE nome = ? COLLATE NOCASE", (nome,)
            ).fetchone()[0]
            cat_por_norm[chave] = int(novo_id)

    # 2. vendedores
    vend_por_norm: dict[str, int] = {}
    vend_por_primeiro: dict[str, int] = {}
    vend_nomes: dict[int, str] = {}
    for r in orig.execute("SELECT * FROM vendedores ORDER BY id"):
        nome = (r["nome"] or "").strip()
        nasc_iso, nasc_err = parse_data_nascimento(r["data_nascimento"])
        if nasc_err:
            reg.datas_nao_reconhecidas.append(
                {"entidade": "vendedor", "id": r["id"], "nome": nome, "valor": nasc_err}
            )
        dest.execute(
            "INSERT INTO vendedores "
            "(id, nome, percentual_comissao, telefone, cpf, data_nascimento, "
            "cep, endereco, bairro, cidade, estado, ativo, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(r["id"]), nome, float(r["percentual_comissao"] or 0.0),
                so_digitos_ou_none(r["telefone"]), so_digitos_ou_none(r["cpf"]), nasc_iso,
                trim_ou_none(r["cep"]), trim_ou_none(r["endereco"]), trim_ou_none(r["bairro"]),
                trim_ou_none(r["cidade"]), trim_ou_none(r["estado"]),
                1 if r["ativo"] else 0, agora_str,
            ),
        )
        vid = int(r["id"])
        vend_por_norm[normalizar(nome)] = vid
        vend_nomes[vid] = nome
        primeiro = normalizar(nome.split()[0]) if nome else ""
        if primeiro and primeiro not in vend_por_primeiro:
            vend_por_primeiro[primeiro] = vid

    # 3. fornecedores
    forn_por_norm: dict[str, int] = {}
    for r in orig.execute("SELECT * FROM fornecedores ORDER BY id"):
        nome = mapa.unificar_fornecedor(r["nome"] or "")
        chave = normalizar(nome)
        if chave in forn_por_norm:
            continue
        dest.execute(
            "INSERT INTO fornecedores (id, nome, telefone, endereco, tipo_contato, observacoes, ativo, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (
                int(r["id"]), nome, trim_ou_none(r["telefone"]), trim_ou_none(r["endereco"]),
                trim_ou_none(r["tipo_contato"]), trim_ou_none(r["observacoes"]), agora_str,
            ),
        )
        forn_por_norm[chave] = int(r["id"])

    def garantir_fornecedor(nome_bruto: str) -> int:
        nome = mapa.unificar_fornecedor(nome_bruto)
        chave = normalizar(nome)
        if chave in forn_por_norm:
            return forn_por_norm[chave]
        cur = dest.execute(
            "INSERT INTO fornecedores (nome, ativo, criado_em) VALUES (?, 1, ?)",
            (nome, agora_str),
        )
        novo_id = int(cur.lastrowid)
        forn_por_norm[chave] = novo_id
        reg.fornecedores_criados.append(nome)
        return novo_id

    for r in orig.execute(
        "SELECT DISTINCT fornecedor, categoria FROM despesas "
        "WHERE fornecedor IS NOT NULL AND TRIM(fornecedor) <> '' ORDER BY fornecedor"
    ):
        cat_unif = normalizar(mapa.unificar_categoria(r["categoria"] or ""))
        if cat_unif == "comissoes" or extrair_fornecedor_comissao(r["fornecedor"]):
            continue
        garantir_fornecedor(r["fornecedor"])

    for r in orig.execute("SELECT DISTINCT nome FROM custos_fixos WHERE nome IS NOT NULL AND TRIM(nome) <> ''"):
        garantir_fornecedor(r["nome"])

    # 4. clientes
    for r in orig.execute("SELECT * FROM clientes ORDER BY id"):
        nome = (r["nome"] or "").strip()
        nasc_iso, nasc_err = parse_data_nascimento(r["data_nascimento"])
        obs = None
        if nasc_err:
            obs = f"Nascimento (legado): {nasc_err}"
            reg.datas_nao_reconhecidas.append(
                {"entidade": "cliente", "id": r["id"], "nome": nome, "valor": nasc_err}
            )
        dest.execute(
            "INSERT INTO clientes "
            "(id, nome, telefone, cpf, data_nascimento, cep, endereco, bairro, cidade, estado, observacoes, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
            (
                int(r["id"]), nome, so_digitos_ou_none(r["telefone"]), so_digitos_ou_none(r["cpf"]),
                nasc_iso, trim_ou_none(r["cep"]), trim_ou_none(r["endereco"]),
                trim_ou_none(r["bairro"]), trim_ou_none(r["estado"]), obs,
                normalizar_data_hora(r["data_cadastro"], agora_str),
            ),
        )

    # 5. contas_bancarias e 6. cartoes_credito
    for r in orig.execute("SELECT * FROM contas_bancarias ORDER BY id"):
        banco = (r["banco"] or "").strip()
        titular = (r["titular"] or "").strip()
        dest.execute(
            "INSERT INTO contas_bancarias (id, nome, banco, titular, chave_pix, saldo_inicial_cent, saldo_inicial_em, ativo) "
            "VALUES (?, ?, ?, ?, ?, 0, NULL, 1)",
            (int(r["id"]), f"{banco} - {titular}", banco, titular, trim_ou_none(r["chave_pix"])),
        )

    for r in orig.execute("SELECT * FROM cartoes_credito ORDER BY id"):
        banco = (r["banco"] or "").strip()
        titular = (r["titular"] or "").strip()
        dest.execute(
            "INSERT INTO cartoes_credito (id, nome, banco, titular, dia_fechamento, dia_vencimento, conta_pagamento_id, ativo) "
            "VALUES (?, ?, ?, ?, NULL, NULL, NULL, 1)",
            (int(r["id"]), f"{banco} - {titular}", banco, titular),
        )

    # 7. produtos + 8. movimentos_estoque
    codigos_usados: set[str] = set()
    produtos_info: dict[int, dict[str, Any]] = {}
    for r in orig.execute("SELECT * FROM produtos ORDER BY id"):
        pid = int(r["id"])
        nome = (r["nome_fragrancia"] or "").strip()
        cod_orig = (r["codigo"] or f"PROD-{pid}").strip()
        cod_base = mapa.codigo_produto(pid, cod_orig, nome) or cod_orig
        cod_final = cod_base
        sufixo = 2
        while cod_final.upper() in codigos_usados:
            cod_final = f"{cod_base}-{sufixo}"
            sufixo += 1
        codigos_usados.add(cod_final.upper())
        if cod_final != cod_orig:
            reg.codigos_renomeados.append({"id": pid, "nome": nome, "original": cod_orig, "novo": cod_final})

        custo_cent = float_para_centavos(r["custo_producao"], registro=reg, origem=f"produto #{pid} custo")
        preco_cent = float_para_centavos(r["preco_venda"], registro=reg, origem=f"produto #{pid} preco")
        dest.execute(
            "INSERT INTO produtos "
            "(id, codigo, nome, genero, inspiracao, custo_cent, preco_cent, estoque, "
            "estoque_minimo, ativo, ncm, cest, origem, csosn, pis_cofins_cst, "
            "cfop_interno, cfop_externo, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, 5, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pid, cod_final, nome, mapear_genero(r["genero"]), trim_ou_none(r["inspiracao"]),
                custo_cent, preco_cent, trim_ou_none(r["ncm"]), trim_ou_none(r["cest"]),
                trim_ou_none(r["origem"]), trim_ou_none(r["csosn"]), trim_ou_none(r["pis_cofins_cst"]),
                trim_ou_none(r["cfop_padrao_interno"]), trim_ou_none(r["cfop_padrao_externo"]), agora_str,
            ),
        )
        produtos_info[pid] = {
            "nome": nome,
            "custo_cent": custo_cent,
            "estoque_legado": int(r["quantidade_estoque"] or 0),
        }

    estoque_acumulado: dict[int, int] = {pid: 0 for pid in produtos_info}
    for r in orig.execute("SELECT * FROM historico_estoque ORDER BY data_hora, id"):
        qtd = int(r["quantidade_adicionada"] or 0)
        if qtd == 0:
            continue
        pid = int(r["produto_id"])
        motivo = "ENTRADA" if qtd > 0 else "VENDA"
        dest.execute(
            "INSERT INTO movimentos_estoque (produto_id, quantidade, motivo, venda_id, observacao, criado_em) "
            "VALUES (?, ?, ?, NULL, 'Histórico legado', ?)",
            (pid, qtd, motivo, normalizar_data_hora(r["data_hora"], agora_str)),
        )
        estoque_acumulado[pid] = estoque_acumulado.get(pid, 0) + qtd

    for pid, info in produtos_info.items():
        diff = info["estoque_legado"] - estoque_acumulado.get(pid, 0)
        if diff != 0:
            dest.execute(
                "INSERT INTO movimentos_estoque (produto_id, quantidade, motivo, venda_id, observacao, criado_em) "
                "VALUES (?, ?, 'AJUSTE', NULL, 'Ajuste de migração', ?)",
                (pid, diff, agora_str),
            )

    return {
        "cat_por_norm": cat_por_norm,
        "vend_por_norm": vend_por_norm,
        "vend_por_primeiro": vend_por_primeiro,
        "vend_nomes": vend_nomes,
        "forn_por_norm": forn_por_norm,
        "produtos_info": produtos_info,
    }
