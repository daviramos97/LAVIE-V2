"""Migração em bulk do catálogo oficial de 84 fragrâncias da La Vie en Parfum.

Regras de segurança:
- Nunca apaga vendas, pedidos, movimentações de estoque ou registros de produtos.
- Usa apenas inativação (ativo = 0) para volumes/fragrâncias descontinuadas.
- Mantém HIDRATANTE (HID60, HID110) completamente intacto.
- Faz backup consistente do banco antes de alterar qualquer coisa.
- Executa todas as alterações em uma única transação SQLite com verificações estritas
  antes do commit; em qualquer discrepância faz ROLLBACK completo.
- Atualiza sync_seq e grava no Drive via snapshot atômico (journal_mode=DELETE + quick_check).

Uso:
    .venv\\Scripts\\python scripts\\migrar_catalogo_84.py --dry-run
    .venv\\Scripts\\python scripts\\migrar_catalogo_84.py --aplicar
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
if str(RAIZ_PROJETO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROJETO))

from app._sync_core import (  # noqa: E402
    NOME_BANCO_DRIVE,
    _registrar_metadados_envio,
    gerar_snapshot_consistente,
)
from app.config import settings  # noqa: E402
from app.migrar import aplicar_migracoes  # noqa: E402
from app.services.produtos import DADOS_FISCAIS_PADRAO  # noqa: E402
from app.util.datas import FUSO_BRASILIA, agora  # noqa: E402
from scripts._catalogo_84_dados import (  # noqa: E402
    CATALOGO_84,
    CODIGOS_INTACTOS,
    CUSTO_15ML_CENT,
    CUSTO_50ML_CENT,
    PRECO_15ML_CENT,
    PRECO_50ML_CENT,
)


def _validar_definicao_catalogo() -> None:
    assert len(CATALOGO_84) == 84, f"Esperado 84 fragrâncias, obtido {len(CATALOGO_84)}"
    masc = sum(1 for f in CATALOGO_84 if f.genero == "MASCULINO")
    fem = sum(1 for f in CATALOGO_84 if f.genero == "FEMININO")
    assert masc == 40 and fem == 44, f"Contagem inválida: M={masc}, F={fem}"
    nomes = [f.nome for f in CATALOGO_84]
    assert len(nomes) == len(set(nomes)), "Há nomes duplicados em CATALOGO_84"


def executar_migracao_no_banco(db_path: Path) -> dict[str, object]:
    """Aplica schema migration 0003 e executa a migração do catálogo em transação única."""
    _validar_definicao_catalogo()

    # 1. Garante que schema migration 0003 (colecao, familia_olfativa) esteja aplicada
    versao = aplicar_migracoes(db_path)

    momento = agora()
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")

        # Snapshots de integridade pré-migração
        vendas_antes = conn.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
        venda_itens_antes = conn.execute("SELECT COUNT(*) FROM venda_itens").fetchone()[0]
        mov_antes = conn.execute("SELECT COUNT(*) FROM movimentos_estoque").fetchone()[0]
        produtos_antes = conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0]
        hid_antes = {
            r["codigo"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM produtos WHERE UPPER(codigo) IN ('HID60', 'HID110')"
            ).fetchall()
        }
        assert len(hid_antes) == 2, f"HID60/HID110 não encontrados: {list(hid_antes)}"

        todos_existentes = conn.execute("SELECT * FROM produtos").fetchall()
        por_codigo_upper = {r["codigo"].upper(): dict(r) for r in todos_existentes}

        # Identifica todos os códigos que permanecerão ativos (168 perfumes + 2 hidratantes)
        codigos_mantidos_ativos: set[str] = set(CODIGOS_INTACTOS)
        atualizados: list[tuple[str, str]] = []
        renomeados: list[tuple[str, str, str]] = []
        criados: list[tuple[str, str]] = []
        inativados: list[tuple[str, str]] = []

        conn.execute("BEGIN IMMEDIATE")
        try:
            # A. Atualizar / renomear existentes e criar volumes faltantes / novas fragrâncias
            for frag in CATALOGO_84:
                for volume, codigo_existente, custo_cent, preco_cent in (
                    ("15ML", frag.codigo_15_existente, CUSTO_15ML_CENT, PRECO_15ML_CENT),
                    ("50ML", frag.codigo_50_existente, CUSTO_50ML_CENT, PRECO_50ML_CENT),
                ):
                    nome_novo = f"{frag.nome} {volume}"
                    if codigo_existente is not None:
                        chave = codigo_existente.upper()
                        assert chave in por_codigo_upper, (
                            f"SKU existente esperado não encontrado: {codigo_existente} ({nome_novo})"
                        )
                        atual = por_codigo_upper[chave]
                        codigos_mantidos_ativos.add(chave)

                        conn.execute(
                            """
                            UPDATE produtos
                               SET nome = ?,
                                   genero = ?,
                                   inspiracao = ?,
                                   custo_cent = ?,
                                   preco_cent = ?,
                                   ativo = 1,
                                   colecao = ?,
                                   familia_olfativa = ?,
                                   atualizado_em = ?
                             WHERE id = ?
                            """,
                            (
                                nome_novo,
                                frag.genero,
                                frag.inspiracao,
                                custo_cent,
                                preco_cent,
                                frag.colecao,
                                frag.familia_olfativa,
                                momento,
                                atual["id"],
                            ),
                        )
                        if atual["nome"].strip().upper() != nome_novo.upper():
                            renomeados.append((atual["codigo"], atual["nome"], nome_novo))
                        else:
                            atualizados.append((atual["codigo"], nome_novo))
                    else:
                        novo_codigo = f"{frag.prefixo_sku}{volume[:-2]}"
                        assert novo_codigo.upper() not in por_codigo_upper, (
                            f"Colisão de código SKU: {novo_codigo} já existe no banco!"
                        )
                        assert novo_codigo.upper() not in codigos_mantidos_ativos, (
                            f"Colisão de código SKU interno: {novo_codigo}"
                        )
                        conn.execute(
                            """
                            INSERT INTO produtos (
                                codigo, nome, genero, inspiracao,
                                custo_cent, preco_cent, estoque, estoque_minimo, ativo,
                                ncm, cest, origem, csosn, pis_cofins_cst,
                                cfop_interno, cfop_externo,
                                criado_em, atualizado_em, colecao, familia_olfativa
                            ) VALUES (
                                ?, ?, ?, ?,
                                ?, ?, 0, 5, 1,
                                ?, ?, ?, ?, ?,
                                ?, ?,
                                ?, ?, ?, ?
                            )
                            """,
                            (
                                novo_codigo,
                                nome_novo,
                                frag.genero,
                                frag.inspiracao,
                                custo_cent,
                                preco_cent,
                                DADOS_FISCAIS_PADRAO["ncm"],
                                DADOS_FISCAIS_PADRAO["cest"],
                                DADOS_FISCAIS_PADRAO["origem"],
                                DADOS_FISCAIS_PADRAO["csosn"],
                                DADOS_FISCAIS_PADRAO["pis_cofins_cst"],
                                DADOS_FISCAIS_PADRAO["cfop_interno"],
                                DADOS_FISCAIS_PADRAO["cfop_externo"],
                                momento,
                                momento,
                                frag.colecao,
                                frag.familia_olfativa,
                            ),
                        )
                        codigos_mantidos_ativos.add(novo_codigo.upper())
                        criados.append((novo_codigo, nome_novo))

            # B. Inativar todos os demais produtos (volumes 25/35/40/100ml, HIST*, 17 descontinuadas)
            for row in todos_existentes:
                chave = row["codigo"].upper()
                if chave in codigos_mantidos_ativos:
                    continue
                if row["ativo"] != 0:
                    conn.execute(
                        "UPDATE produtos SET ativo = 0, atualizado_em = ? WHERE id = ?",
                        (momento, row["id"]),
                    )
                    inativados.append((row["codigo"], row["nome"]))

            # C. Verificações estritas ANTES do COMMIT
            vendas_depois = conn.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
            venda_itens_depois = conn.execute("SELECT COUNT(*) FROM venda_itens").fetchone()[0]
            mov_depois = conn.execute("SELECT COUNT(*) FROM movimentos_estoque").fetchone()[0]
            produtos_depois = conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0]

            assert vendas_depois == vendas_antes, "Vendas alteradas!"
            assert venda_itens_depois == venda_itens_antes, "Venda_itens alterados!"
            assert mov_depois == mov_antes, "Movimentos de estoque alterados!"
            assert produtos_depois == produtos_antes + len(criados), "DELETE físico detectado!"

            # Verifica HIDRATANTE intacto
            hid_depois = {
                r["codigo"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM produtos WHERE UPPER(codigo) IN ('HID60', 'HID110')"
                ).fetchall()
            }
            assert hid_depois == hid_antes, f"HIDRATANTE foi alterado! antes={hid_antes} depois={hid_depois}"

            # Verifica perfumes ativos
            perfumes_ativos = conn.execute(
                "SELECT * FROM produtos WHERE ativo = 1 AND UPPER(codigo) NOT IN ('HID60', 'HID110')"
            ).fetchall()
            assert len(perfumes_ativos) == 168, f"Esperado 168 SKUs de perfume ativos, obtido {len(perfumes_ativos)}"

            ativos_15 = [p for p in perfumes_ativos if p["nome"].endswith(" 15ML")]
            ativos_50 = [p for p in perfumes_ativos if p["nome"].endswith(" 50ML")]
            assert len(ativos_15) == 84, f"Esperado 84 SKUs 15ML ativos, obtido {len(ativos_15)}"
            assert len(ativos_50) == 84, f"Esperado 84 SKUs 50ML ativos, obtido {len(ativos_50)}"

            for p in ativos_15:
                assert p["custo_cent"] == CUSTO_15ML_CENT and p["preco_cent"] == PRECO_15ML_CENT, (
                    f"Preço/custo 15ML errado em {p['codigo']}: {p['custo_cent']}/{p['preco_cent']}"
                )
            for p in ativos_50:
                assert p["custo_cent"] == CUSTO_50ML_CENT and p["preco_cent"] == PRECO_50ML_CENT, (
                    f"Preço/custo 50ML errado em {p['codigo']}: {p['custo_cent']}/{p['preco_cent']}"
                )

            frags_unicas = {
                (re.sub(r"\s+(?:15|50)ML$", "", p["nome"]), p["genero"])
                for p in perfumes_ativos
            }
            assert len(frags_unicas) == 84, f"Fragrâncias únicas ativas != 84: {len(frags_unicas)}"
            masc_ativas = sum(1 for _, g in frags_unicas if g == "MASCULINO")
            fem_ativas = sum(1 for _, g in frags_unicas if g == "FEMININO")
            assert masc_ativas == 40 and fem_ativas == 44, f"M={masc_ativas}, F={fem_ativas}"

            # Confirma integridade referencial
            fk_erros = conn.execute("PRAGMA foreign_key_check").fetchall()
            assert not fk_erros, f"Erros de FK: {fk_erros}"

            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        return {
            "user_version": versao,
            "produtos_antes": produtos_antes,
            "produtos_depois": produtos_depois,
            "atualizados": atualizados,
            "renomeados": renomeados,
            "criados": criados,
            "inativados": inativados,
            "vendas": vendas_depois,
            "venda_itens": venda_itens_depois,
            "movimentos_estoque": mov_depois,
            "ativos_total": len(perfumes_ativos) + 2,
            "perfumes_ativos": len(perfumes_ativos),
            "perfumes_15ml": len(ativos_15),
            "perfumes_50ml": len(ativos_50),
            "fragrancias_masc": masc_ativas,
            "fragrancias_fem": fem_ativas,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migração em bulk do catálogo de 84 fragrâncias.")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--dry-run", action="store_true", help="Simula em cópia temporária sem tocar no Drive.")
    grupo.add_argument("--aplicar", action="store_true", help="Faz backup e aplica no banco de produção no Drive.")
    parser.add_argument("--drive-dir", type=Path, default=settings.data_dir)
    args = parser.parse_args(argv)

    drive_dir = Path(args.drive_dir)
    drive_db = drive_dir / NOME_BANCO_DRIVE
    if not drive_db.is_file():
        print(f"[ERRO] Banco não encontrado em: {drive_db}", file=sys.stderr)
        return 1

    # Verifica trava ativa no Drive
    trava = drive_dir / "lavie.lock"
    if trava.exists():
        print(f"[ERRO] Trava ativa encontrada ({trava}). Feche o ERP antes de migrar.", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="lavie_mig_84_") as tmp_dir_str:
        staging_db = Path(tmp_dir_str) / "lavie_staging.db"
        gerar_snapshot_consistente(drive_db, staging_db)

        relatorio = executar_migracao_no_banco(staging_db)

        if args.dry_run:
            print("=== DRY-RUN CONCLUÍDO COM SUCESSO (NENHUMA ALTERAÇÃO NO DRIVE) ===")
        else:
            ts = datetime.now(FUSO_BRASILIA).strftime("%Y%m%d_%H%M%S")
            backups_dir = drive_dir / "backups"
            backups_dir.mkdir(parents=True, exist_ok=True)
            backup_path = backups_dir / f"lavie_antes_catalogo_84_{ts}.db"
            gerar_snapshot_consistente(drive_db, backup_path)

            # Atualiza metadados de sync e grava atomicamente no Drive
            maquina = socket.gethostname()
            novo_seq = _registrar_metadados_envio(staging_db, maquina, agora())
            tmp_drive = drive_dir / f"{NOME_BANCO_DRIVE}.mig.tmp"
            gerar_snapshot_consistente(staging_db, tmp_drive)
            os.replace(tmp_drive, drive_db)

            # Se existir cópia local do ERP em %LOCALAPPDATA%\LaVie\lavie.db, atualiza também
            local_db = settings.pasta_local / NOME_BANCO_DRIVE
            if local_db.exists():
                tmp_local = local_db.parent / f"{NOME_BANCO_DRIVE}.mig.tmp"
                gerar_snapshot_consistente(drive_db, tmp_local)
                os.replace(tmp_local, local_db)

            print("=== MIGRAÇÃO APLICADA COM SUCESSO NO DRIVE ===")
            print(f"Backup salvo em: {backup_path}")
            print(f"Novo sync_seq:   {novo_seq} (máquina: {maquina})")

        print(f"Schema version:     v{relatorio['user_version']}")
        print(f"Produtos antes:     {relatorio['produtos_antes']}")
        print(f"Produtos depois:    {relatorio['produtos_depois']}")
        print(f"Atualizados:        {len(relatorio['atualizados'])}")
        print(f"Renomeados:         {len(relatorio['renomeados'])}")
        print(f"Criados:            {len(relatorio['criados'])}")
        print(f"Inativados:         {len(relatorio['inativados'])}")
        print(f"Ativos total:       {relatorio['ativos_total']} ({relatorio['perfumes_ativos']} perfumes + 2 hidratantes)")
        print(f"Perfumes ativos:    {relatorio['fragrancias_masc']}M + {relatorio['fragrancias_fem']}F = 84 fragrâncias ({relatorio['perfumes_15ml']}x 15ML + {relatorio['perfumes_50ml']}x 50ML)")
        print(f"Integridade:        vendas={relatorio['vendas']}, venda_itens={relatorio['venda_itens']}, mov_estoque={relatorio['movimentos_estoque']}")

        print("\n--- RENOMEADOS ---")
        for cod, antes, depois in relatorio["renomeados"]:
            print(f"  {cod}: '{antes}' -> '{depois}'")

        print("\n--- CRIADOS ---")
        for cod, nome in relatorio["criados"]:
            print(f"  {cod}: {nome}")

        print(f"\n--- INATIVADOS ({len(relatorio['inativados'])}) ---")
        for cod, nome in sorted(relatorio["inativados"]):
            print(f"  {cod}: {nome}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
