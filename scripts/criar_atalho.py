"""Cria o atalho 'La Vie en Parfum' na Área de Trabalho do Windows.

Propósito:
    Gera um atalho (.lnk) apontando para `.venv\\Scripts\\pythonw.exe launcher.pyw`,
    com ícone `app\\static\\img\\icone.ico` e pasta inicial igual à raiz do repositório
    (detectada automaticamente a partir de `__file__`), usando PowerShell + WScript.Shell
    sem dependências extras.

Uso:
    .venv\\Scripts\\python scripts\\criar_atalho.py
    .venv\\Scripts\\python scripts\\criar_atalho.py --destino "C:\\caminho\\opcional"
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

NOME_ATALHO = "La Vie en Parfum.lnk"


def _escapar_ps(texto: str) -> str:
    return texto.replace("'", "''")


def detectar_desktop() -> Path:
    """Resolve a Área de Trabalho real do Windows (incluindo redirecionamento OneDrive)."""
    proc = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "[Environment]::GetFolderPath('Desktop')",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    caminho = proc.stdout.strip()
    if caminho:
        return Path(caminho)
    return Path.home() / "Desktop"


def criar_atalho(
    destino_dir: Path | None = None,
    raiz_projeto: Path | None = None,
) -> Path:
    """Cria o arquivo .lnk na pasta informada (ou Área de Trabalho padrão)."""
    raiz = (raiz_projeto or Path(__file__).resolve().parent.parent).resolve()
    pythonw = raiz / ".venv" / "Scripts" / "pythonw.exe"
    launcher = raiz / "launcher.pyw"
    icone = raiz / "app" / "static" / "img" / "icone.ico"

    if not launcher.is_file():
        raise FileNotFoundError(f"Arquivo launcher.pyw não encontrado em: {launcher}")
    if not pythonw.is_file():
        raise FileNotFoundError(
            f"Executável pythonw.exe não encontrado em: {pythonw}. Execute setup.bat primeiro."
        )

    pasta_destino = (destino_dir or detectar_desktop()).resolve()
    pasta_destino.mkdir(parents=True, exist_ok=True)
    caminho_atalho = pasta_destino / NOME_ATALHO

    linhas_ps = [
        "$shell = New-Object -ComObject WScript.Shell",
        f"$atalho = $shell.CreateShortcut('{_escapar_ps(str(caminho_atalho))}')",
        f"$atalho.TargetPath = '{_escapar_ps(str(pythonw))}'",
        f"$atalho.Arguments = '\"{_escapar_ps(str(launcher))}\"'",
        f"$atalho.WorkingDirectory = '{_escapar_ps(str(raiz))}'",
        "$atalho.Description = 'ERP La Vie en Parfum'",
    ]
    if icone.is_file():
        linhas_ps.append(f"$atalho.IconLocation = '{_escapar_ps(str(icone))},0'")
    linhas_ps.append("$atalho.Save()")

    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "; ".join(linhas_ps),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return caminho_atalho


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cria o atalho 'La Vie en Parfum' na Área de Trabalho do Windows."
    )
    parser.add_argument(
        "--destino",
        type=Path,
        default=None,
        help="Pasta onde o atalho será criado (padrão: Área de Trabalho do usuário).",
    )
    args = parser.parse_args(argv)

    try:
        atalho = criar_atalho(destino_dir=args.destino)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        print(f"[ERRO] Não foi possível criar o atalho: {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Atalho criado com sucesso: {atalho}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
