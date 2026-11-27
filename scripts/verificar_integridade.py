"""Verifica todas as invariantes de integridade (PROJETO §7) de um banco SQLite do ERP.

Propósito:
    Executar em modo somente leitura todas as verificações de integridade do banco
    (PRAGMA integrity_check, foreign_key_check, reconciliação de estoque, soma de
    parcelas de vendas e despesas, consistência de cancelamentos e sequência de pedidos).

Uso:
    .venv\\Scripts\\python scripts\\verificar_integridade.py
    .venv\\Scripts\\python scripts\\verificar_integridade.py --banco "G:\\Meu Drive\\LaVie_Dados\\lavie.db"

Códigos de saída:
    0 — Todas as verificações passaram.
    1 — Uma ou mais verificações falharam (ou banco inexistente/ilegível).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
if str(RAIZ_PROJETO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROJETO))

from app.config import settings
from app.services.integridade import RelatorioIntegridade, verificar_integridade


def _imprimir_relatorio(rel: RelatorioIntegridade) -> None:
    print("=" * 72)
    print("  VERIFICAÇÃO DE INTEGRIDADE — ERP La Vie en Parfum (v2)")
    print("=" * 72)
    print(f"Banco:         {rel.caminho_banco}")
    bytes_fmt = f"{rel.tamanho_bytes:,}".replace(",", ".")
    print(f"Tamanho:       {rel.tamanho_fmt} ({bytes_fmt} bytes)")
    print(f"Schema:        v{rel.versao_schema} | SQLite {rel.versao_sqlite} ({rel.journal_mode}) | Python {rel.versao_python}")
    print(f"Verificado em: {rel.verificado_em}")
    print("-" * 72)

    for item in rel.verificacoes:
        marcador = "[ OK  ]" if item.ok else "[FALHA]"
        print(f"{marcador} {item.titulo}")
        print(f"        {item.resumo}")
        for detalhe in item.detalhes:
            print(f"          - {detalhe}")

    print("-" * 72)
    print("Contagens gerais:")
    for c in rel.contagens:
        print(f"  {c['rotulo']:<26} {c['quantidade']:>7}")

    print("=" * 72)
    if rel.ok:
        print(f"RESULTADO: TUDO OK ({rel.total_ok}/{len(rel.verificacoes)} verificações verdes)")
    else:
        print(f"RESULTADO: FALHA ({rel.total_falhas} de {len(rel.verificacoes)} verificações falharam)")
    print("=" * 72)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Executa a verificação completa de integridade (somente leitura) do banco La Vie v2.",
    )
    parser.add_argument(
        "--banco",
        default=str(settings.db_path),
        help="Caminho do arquivo .db a verificar (padrão: banco configurado no .env).",
    )
    args = parser.parse_args(argv)

    caminho = Path(args.banco)
    try:
        relatorio = verificar_integridade(caminho)
    except Exception as exc:
        print(f"[ERRO] Não foi possível verificar o banco '{caminho}': {exc}", file=sys.stderr)
        return 1

    _imprimir_relatorio(relatorio)
    return 0 if relatorio.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
