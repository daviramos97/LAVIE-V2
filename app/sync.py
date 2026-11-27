"""Fachada do motor de sincronização segura do SQLite com o Google Drive."""

from __future__ import annotations

from app._sync_core import (
    MAX_BACKUPS_DIARIOS,
    NOME_BANCO_DRIVE,
    EstadoSync,
    InfoBanco,
    ResultadoInicio,
    StatusInicio,
    baixar_do_drive,
    enviar_para_drive,
    gerar_snapshot_consistente,
    ler_metadados_sync,
    ler_sync_seq,
    resolver_conflito,
    rotacionar_backups_diarios,
)
from app._sync_manager import SyncManager
from app._sync_trava import (
    NOME_ARQUIVO_TRAVA,
    TTL_TRAVA_SEGUNDOS,
    StatusTrava,
    adquirir_trava,
    atualizar_heartbeat,
    ler_trava,
    liberar_trava,
    pid_esta_vivo,
    verificar_trava,
)

__all__ = [
    "EstadoSync",
    "InfoBanco",
    "MAX_BACKUPS_DIARIOS",
    "NOME_ARQUIVO_TRAVA",
    "NOME_BANCO_DRIVE",
    "ResultadoInicio",
    "StatusInicio",
    "StatusTrava",
    "SyncManager",
    "TTL_TRAVA_SEGUNDOS",
    "adquirir_trava",
    "atualizar_heartbeat",
    "baixar_do_drive",
    "enviar_para_drive",
    "gerar_snapshot_consistente",
    "ler_metadados_sync",
    "ler_sync_seq",
    "ler_trava",
    "liberar_trava",
    "pid_esta_vivo",
    "resolver_conflito",
    "rotacionar_backups_diarios",
    "verificar_trava",
]
