"""Gerenciador de auto-sincronização em segundo plano (debounce + heartbeat)."""

from __future__ import annotations

import logging
import socket
import threading
import time
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app._sync_core import EstadoSync, enviar_para_drive, ler_metadados_sync
from app._sync_trava import atualizar_heartbeat, liberar_trava
from app.db import registrar_callback_escrita, remover_callback_escrita

logger = logging.getLogger(__name__)


class SyncManager:
    """Auto-sync em segundo plano (debounce + heartbeat + envio final no shutdown)."""

    def __init__(
        self,
        local_db: str | Path,
        drive_dir: str | Path,
        *,
        debounce_segundos: float = 15.0,
        heartbeat_segundos: float = 60.0,
        retry_segundos: float = 30.0,
        maquina: str | None = None,
    ) -> None:
        self.local_db = Path(local_db).resolve()
        self.drive_dir = Path(drive_dir)
        self.debounce_segundos = debounce_segundos
        self.heartbeat_segundos = heartbeat_segundos
        self.retry_segundos = retry_segundos
        self.maquina = (maquina or socket.gethostname()).strip()

        self._estado_lock = threading.Lock()
        self._envio_lock = threading.Lock()
        self._evento = threading.Event()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._encerrado = False

        meta = ler_metadados_sync(self.local_db)
        self._sujo = False
        self._enviando = False
        self._estado = EstadoSync.SINCRONIZADO
        self._sync_seq = meta.sync_seq
        self._ultimo_envio = meta.sync_ultimo_envio or None
        self._ultima_maquina = meta.sync_ultima_maquina or self.maquina
        self._mensagem_erro: str | None = None
        self._ultima_escrita = 0.0
        self._ultimo_heartbeat = time.monotonic()
        self._ultima_tentativa_erro = 0.0

    def _callback_commit(self, session: Session) -> None:
        try:
            bind = session.get_bind()
            banco_sessao = getattr(bind.url, "database", None) if bind is not None else None
            if banco_sessao and Path(banco_sessao).resolve() != self.local_db:
                return
        except Exception:
            pass
        self.marcar_sujo()

    def iniciar(self) -> None:
        """Inicia thread daemon de auto-sync e registra listener after_commit."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._parar.clear()
        self._encerrado = False
        try:
            if self.drive_dir.is_dir():
                atualizar_heartbeat(self.drive_dir, maquina=self.maquina)
                self._ultimo_heartbeat = time.monotonic()
        except OSError:
            pass
        registrar_callback_escrita(self._callback_commit)
        self._thread = threading.Thread(target=self._loop, name="lavie-sync", daemon=True)
        self._thread.start()

    def marcar_sujo(self) -> None:
        """Sinaliza que houve escrita local e agenda envio após o debounce."""
        with self._estado_lock:
            self._sujo = True
            self._ultima_escrita = time.monotonic()
            if self._estado != EstadoSync.PENDENTE_ENVIO:
                self._estado = EstadoSync.SALVANDO
        self._evento.set()

    def sincronizar_agora(self) -> dict[str, Any]:
        """Executa envio síncrono protegido por Lock (nunca dois envios simultâneos)."""
        with self._envio_lock:
            with self._estado_lock:
                marco_escrita = self._ultima_escrita
                self._enviando = True
                self._estado = EstadoSync.SALVANDO

            resultado = enviar_para_drive(self.local_db, self.drive_dir, maquina=self.maquina)

            with self._estado_lock:
                self._enviando = False
                if resultado["ok"]:
                    self._sync_seq = int(resultado["sync_seq"])
                    self._ultimo_envio = str(resultado["ultimo_envio"])
                    self._ultima_maquina = str(resultado["maquina"])
                    self._mensagem_erro = None
                    self._ultimo_heartbeat = time.monotonic()
                    if self._ultima_escrita <= marco_escrita:
                        self._sujo = False
                        self._estado = EstadoSync.SINCRONIZADO
                    else:
                        self._sujo = True
                        self._estado = EstadoSync.SALVANDO
                else:
                    self._sujo = True
                    self._estado = EstadoSync.PENDENTE_ENVIO
                    self._mensagem_erro = str(resultado["mensagem"])
                    self._ultima_tentativa_erro = time.monotonic()
            return resultado

    def _loop(self) -> None:
        while not self._parar.is_set():
            agora_m = time.monotonic()
            with self._estado_lock:
                sujo = self._sujo
                pendente = self._estado == EstadoSync.PENDENTE_ENVIO
                ultima_escrita = self._ultima_escrita
                ultimo_erro = self._ultima_tentativa_erro
                ultimo_hb = self._ultimo_heartbeat

            esperas = [max(0.05, self.heartbeat_segundos - (agora_m - ultimo_hb))]
            if sujo:
                alvo = (
                    ultimo_erro + self.retry_segundos
                    if pendente
                    else ultima_escrita + self.debounce_segundos
                )
                esperas.append(max(0.05, alvo - agora_m))

            self._evento.wait(timeout=min(esperas))
            self._evento.clear()
            if self._parar.is_set():
                break

            agora_m = time.monotonic()
            with self._estado_lock:
                sujo = self._sujo
                pendente = self._estado == EstadoSync.PENDENTE_ENVIO
                ultima_escrita = self._ultima_escrita
                ultimo_erro = self._ultima_tentativa_erro
                ultimo_hb = self._ultimo_heartbeat

            pronto_envio = sujo and (
                (not pendente and agora_m - ultima_escrita >= self.debounce_segundos)
                or (pendente and agora_m - ultimo_erro >= self.retry_segundos)
            )
            if pronto_envio:
                self.sincronizar_agora()
            elif agora_m - ultimo_hb >= self.heartbeat_segundos:
                try:
                    if self.drive_dir.is_dir():
                        atualizar_heartbeat(self.drive_dir, maquina=self.maquina)
                except OSError:
                    logger.warning("Falha no heartbeat da trava no Drive.")
                with self._estado_lock:
                    self._ultimo_heartbeat = time.monotonic()

    def encerrar(self) -> dict[str, Any] | None:
        """Para o loop em segundo plano, envia alterações pendentes e libera a trava."""
        with self._estado_lock:
            if self._encerrado:
                return None
            self._encerrado = True

        remover_callback_escrita(self._callback_commit)
        self._parar.set()
        self._evento.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)

        resultado: dict[str, Any] | None = None
        with self._estado_lock:
            precisa_enviar = self._sujo
        if precisa_enviar:
            resultado = self.sincronizar_agora()

        try:
            liberar_trava(self.drive_dir, maquina=self.maquina)
        except OSError:
            logger.warning("Não foi possível liberar lavie.lock ao encerrar.")
        return resultado

    def obter_status(self) -> dict[str, Any]:
        """Retorna snapshot leve do estado atual para a barra superior."""
        with self._estado_lock:
            ultimo = self._ultimo_envio
            hora = ultimo[11:16] if ultimo and len(ultimo) >= 16 else ""
            return {
                "modo": "prod",
                "estado": self._estado.value,
                "sujo": self._sujo,
                "enviando": self._enviando,
                "sync_seq": self._sync_seq,
                "ultimo_envio": ultimo,
                "hora_ultimo_envio": hora,
                "ultima_maquina": self._ultima_maquina,
                "mensagem_erro": self._mensagem_erro,
                "drive_dir": str(self.drive_dir),
            }
