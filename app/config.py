"""Configurações da aplicação carregadas via variáveis de ambiente (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    """Configurações imutáveis da aplicação."""

    modo: str
    data_dir: Path
    legado_db: Path
    porta: int
    janela: str
    db_path: Path
    pasta_local: Path
    pasta_logs: Path
    gerar_custos_fixos_inicio: bool = True


def carregar_settings() -> Settings:
    """Lê o arquivo .env (se existir) e monta a instância de Settings."""
    load_dotenv(RAIZ_PROJETO / ".env", override=False)

    modo = os.getenv("MODO", "dev").strip().lower()
    data_dir = Path(os.getenv("DATA_DIR", "./dados_dev"))
    legado_db = Path(os.getenv("LEGADO_DB", r"G:\Meu Drive\SISTEMA LAVIE\sistema.db"))
    porta = int(os.getenv("PORTA", "8765"))
    janela = os.getenv("JANELA", "tela_cheia").strip()
    gerar_fixos_env = os.getenv("GERAR_CUSTOS_FIXOS_INICIO", "1").strip().lower()
    gerar_custos_fixos_inicio = gerar_fixos_env not in ("0", "false", "nao", "não", "no")

    db_env = os.getenv("LAVIE_DB_PATH", "").strip()
    db_path = Path(db_env) if db_env else data_dir / "lavie.db"

    if modo == "prod":
        local_app_data = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        pasta_local = Path(local_app_data) / "LaVie"
    else:
        pasta_local = Path(".")

    pasta_logs = pasta_local / "logs"

    return Settings(
        modo=modo,
        data_dir=data_dir,
        legado_db=legado_db,
        porta=porta,
        janela=janela,
        db_path=db_path,
        pasta_local=pasta_local,
        pasta_logs=pasta_logs,
        gerar_custos_fixos_inicio=gerar_custos_fixos_inicio,
    )


settings = carregar_settings()
