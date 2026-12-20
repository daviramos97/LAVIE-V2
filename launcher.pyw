"""Launcher desktop do ERP La Vie en Parfum (sem janela de terminal).

Fluxo em MODO=prod:
1. Valida acesso à pasta do Google Drive (DATA_DIR).
2. Verifica trava lavie.lock (alerta gráfico se outro PC estiver usando).
3. Sincroniza banco inicial via baixar_do_drive() (resolve conflito com diálogo).
4. Adquire trava, sobe Uvicorn sem janela (CREATE_NO_WINDOW) usando cópia local.
5. Aguarda GET /saude (timeout 15s) e abre Chrome/Edge em modo --app.
6. Ao fechar a janela, chama POST /sistema/encerrar com X-Launcher-Token para
   sincronizar alterações ao Drive, remover a trava e finalizar sem processos fantasmas.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent
if str(RAIZ_PROJETO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROJETO))

from app._launcher_dialogos import mostrar_alerta, perguntar_conflito, perguntar_trava_ativa
from app.config import Settings, carregar_settings
from app.services.atualizacao import consumir_flag_reinicio
from app.sync import (
    StatusInicio,
    adquirir_trava,
    baixar_do_drive,
    liberar_trava,
    resolver_conflito,
    verificar_trava,
)

TIMEOUT_SAUDE_SEG = 15.0
TIMEOUT_ENCERRAMENTO_SEG = 10.0
ICONE_APP = RAIZ_PROJETO / "app" / "static" / "img" / "icone.ico"

logger = logging.getLogger("lavie.launcher")


def _configurar_log_launcher(caminho_log: Path) -> None:
    caminho_log.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(caminho_log),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        encoding="utf-8",
    )


def _obter_caminhos_locais(cfg: Settings) -> tuple[Path, Path, Path]:
    """Retorna (local_db, perfil_navegador, log_app) sempre 100% locais."""
    local_app_data = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    base_local = local_app_data / "LaVie"
    if cfg.modo == "prod":
        local_db = base_local / "trabalho" / "lavie.db"
        perfil_nav = base_local / "navegador"
        log_app = base_local / "logs" / "lavie.log"
    else:
        local_db = (RAIZ_PROJETO / cfg.db_path).resolve() if not cfg.db_path.is_absolute() else cfg.db_path
        perfil_nav = base_local / "navegador_dev"
        log_app = (RAIZ_PROJETO / "logs" / "lavie.log").resolve()
    return local_db, perfil_nav, log_app


def localizar_navegador() -> Path | None:
    """Procura Google Chrome (preferencial) ou Microsoft Edge (fallback) no Windows."""
    pf = os.getenv("ProgramFiles", r"C:\Program Files")
    pf86 = os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app = os.getenv("LOCALAPPDATA", "")

    candidatos = [
        Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe" if local_app else None,
        Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for caminho in candidatos:
        if caminho is not None and caminho.is_file():
            return caminho

    for comando in ("chrome.exe", "chrome", "msedge.exe", "msedge"):
        encontrado = shutil.which(comando)
        if encontrado:
            return Path(encontrado)
    return None


def _atualizar_json_perfil(caminho: Path, aplicar) -> None:
    """Carrega, atualiza e salva um JSON de preferências do perfil Chromium sem perder chaves."""
    dados: dict[str, object] = {}
    if caminho.is_file():
        try:
            lido = json.loads(caminho.read_text(encoding="utf-8"))
            if isinstance(lido, dict):
                dados = lido
        except (OSError, json.JSONDecodeError):
            dados = {}
    aplicar(dados)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


def configurar_perfil_navegador(perfil_dir: Path) -> None:
    """Força pt-BR (datas dd/mm/aaaa) e desativa pop-ups de tradução e salvar senha."""
    try:
        def _ajustar_local_state(dados: dict[str, object]) -> None:
            intl = dados.get("intl")
            if not isinstance(intl, dict):
                intl = {}
                dados["intl"] = intl
            intl["app_locale"] = "pt-BR"

        def _ajustar_prefs(dados: dict[str, object]) -> None:
            intl = dados.get("intl")
            if not isinstance(intl, dict):
                intl = {}
                dados["intl"] = intl
            intl["accept_languages"] = "pt-BR,pt"
            intl["selected_languages"] = "pt-BR,pt"

            translate = dados.get("translate")
            if not isinstance(translate, dict):
                translate = {}
                dados["translate"] = translate
            translate["enabled"] = False

            dados["credentials_enable_service"] = False
            dados["credentials_enable_autosignin"] = False

            profile = dados.get("profile")
            if not isinstance(profile, dict):
                profile = {}
                dados["profile"] = profile
            profile["password_manager_enabled"] = False

            autofill = dados.get("autofill")
            if not isinstance(autofill, dict):
                autofill = {}
                dados["autofill"] = autofill
            autofill["profile_enabled"] = False
            autofill["credit_card_enabled"] = False

        _atualizar_json_perfil(perfil_dir / "Local State", _ajustar_local_state)
        _atualizar_json_perfil(perfil_dir / "Default" / "Preferences", _ajustar_prefs)
    except OSError as exc:
        logger.warning("Não foi possível ajustar preferências do perfil do navegador: %s", exc)


def montar_comando_navegador(
    executavel: Path,
    porta: int,
    perfil_dir: Path,
    janela: str = "tela_cheia",
) -> list[str]:
    """Monta linha de comando do Chrome/Edge em modo aplicativo (--app)."""
    cmd = [
        str(executavel),
        f"--app=http://127.0.0.1:{porta}",
        f"--user-data-dir={perfil_dir}",
        "--lang=pt-BR",
        "--disable-translate",
        "--disable-features=Translate,AutofillServerCommunication,PasswordManagerOnboarding",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    modo_janela = janela.strip().lower()
    if modo_janela in ("tela_cheia", "fullscreen"):
        cmd.append("--start-fullscreen")
    elif modo_janela in ("maximizada", "maximized"):
        cmd.append("--start-maximized")
    return cmd


def _localizar_python_servidor() -> Path:
    venv_python = RAIZ_PROJETO / ".venv" / "Scripts" / "python.exe"
    if venv_python.is_file():
        return venv_python
    atual = Path(sys.executable)
    if atual.name.lower() == "pythonw.exe":
        alternativo = atual.with_name("python.exe")
        if alternativo.is_file():
            return alternativo
    return atual


def aguardar_saude(
    porta: int,
    proc: subprocess.Popen[bytes] | None = None,
    timeout: float = TIMEOUT_SAUDE_SEG,
) -> bool:
    """Aguarda GET http://127.0.0.1:PORTA/saude responder HTTP 200."""
    url = f"http://127.0.0.1:{porta}/saude"
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.25)
    return False


def solicitar_encerramento(porta: int, token: str, timeout: float = TIMEOUT_ENCERRAMENTO_SEG) -> bool:
    """Envia POST /sistema/encerrar com X-Launcher-Token para saída limpa do Uvicorn."""
    url = f"http://127.0.0.1:{porta}/sistema/encerrar"
    req = urllib.request.Request(
        url,
        data=b"",
        method="POST",
        headers={"X-Launcher-Token": token},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("Falha ao chamar /sistema/encerrar: %s", exc)
        return False


def _finalizar_servidor(proc: subprocess.Popen[bytes], porta: int, token: str) -> None:
    if proc.poll() is not None:
        return
    solicitar_encerramento(porta, token, timeout=TIMEOUT_ENCERRAMENTO_SEG)
    try:
        proc.wait(timeout=TIMEOUT_ENCERRAMENTO_SEG)
        return
    except subprocess.TimeoutExpired:
        logger.warning("Uvicorn não encerrou em %ss; usando terminate().", TIMEOUT_ENCERRAMENTO_SEG)
    proc.terminate()
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()


def _preparar_prod(cfg: Settings, local_db: Path) -> bool:
    """Executa verificações do Drive, trava e download inicial em MODO=prod."""
    drive_dir = cfg.data_dir
    if not drive_dir.exists() or not drive_dir.is_dir():
        mostrar_alerta(
            "La Vie en Parfum — Google Drive indisponível",
            f"A pasta de dados configurada não foi encontrada:\n{drive_dir}\n\n"
            "Verifique se o Google Drive Desktop está aberto e sincronizado "
            "antes de iniciar o sistema.",
        )
        return False

    trava = verificar_trava(drive_dir)
    if trava.ativa and not perguntar_trava_ativa(trava, icone=ICONE_APP):
        return False

    resultado = baixar_do_drive(drive_dir, local_db)
    if resultado.status == StatusInicio.CONFLITO_LOCAL_MAIS_NOVO:
        escolha = perguntar_conflito(resultado, icone=ICONE_APP)
        if escolha == "local":
            resolver_conflito(drive_dir, local_db, manter="local")
        elif escolha == "drive":
            resolver_conflito(drive_dir, local_db, manter="drive")
        else:
            return False

    adquirir_trava(drive_dir)
    return True


def main() -> int:
    os.chdir(RAIZ_PROJETO)
    cfg = carregar_settings()
    local_db, perfil_nav, log_app = _obter_caminhos_locais(cfg)
    _configurar_log_launcher(log_app.parent / "launcher.log")
    logger.info("Iniciando launcher (modo=%s, porta=%d)", cfg.modo, cfg.porta)

    trava_adquirida = False
    proc_servidor: subprocess.Popen[bytes] | None = None
    token = secrets.token_urlsafe(32)

    try:
        if cfg.modo == "prod":
            if not _preparar_prod(cfg, local_db):
                return 0
            trava_adquirida = True

        navegador = localizar_navegador()
        if navegador is None:
            mostrar_alerta(
                "La Vie en Parfum — Navegador não encontrado",
                "Não foi possível localizar o Google Chrome nem o Microsoft Edge.\n"
                "Instale um deles para abrir o sistema.",
            )
            return 1

        local_db.parent.mkdir(parents=True, exist_ok=True)
        perfil_nav.mkdir(parents=True, exist_ok=True)
        log_app.parent.mkdir(parents=True, exist_ok=True)

        env = os.environ.copy()
        env["LAVIE_DB_PATH"] = str(local_db)
        env["LAUNCHER_TOKEN"] = token
        env["PYTHONUTF8"] = "1"

        python_exe = _localizar_python_servidor()
        cmd_srv = [
            str(python_exe),
            "-c",
            f"from app.main import executar_servidor; executar_servidor({cfg.porta})",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        stderr_path = log_app.parent / "servidor_stderr.log"
        with stderr_path.open("ab") as stderr_arq:
            proc_servidor = subprocess.Popen(
                cmd_srv,
                cwd=str(RAIZ_PROJETO),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr_arq,
                creationflags=creationflags,
            )

        if not aguardar_saude(cfg.porta, proc_servidor, timeout=TIMEOUT_SAUDE_SEG):
            mostrar_alerta(
                "La Vie en Parfum — Falha ao iniciar",
                "O servidor local não respondeu dentro de 15 segundos.\n\n"
                f"Verifique o log em:\n{log_app}\n{stderr_path}",
            )
            return 1

        configurar_perfil_navegador(perfil_nav)
        cmd_nav = montar_comando_navegador(navegador, cfg.porta, perfil_nav, cfg.janela)
        logger.info("Abrindo navegador: %s", navegador)
        proc_nav = subprocess.Popen(cmd_nav)
        while proc_nav.poll() is None and proc_servidor.poll() is None:
            time.sleep(0.25)
        if proc_nav.poll() is None:
            logger.info("Servidor encerrado pelo usuário; fechando janela do navegador.")
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(proc_nav.pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                    check=False,
                )
            else:
                proc_nav.terminate()
            try:
                proc_nav.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                proc_nav.terminate()
                try:
                    proc_nav.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc_nav.kill()
        return 0
    except Exception:
        logger.exception("Erro inesperado no launcher.")
        mostrar_alerta(
            "La Vie en Parfum — Erro inesperado",
            f"Ocorreu um erro ao abrir o sistema.\nConsulte o log em:\n{log_app.parent / 'launcher.log'}",
        )
        return 1
    finally:
        if proc_servidor is not None:
            _finalizar_servidor(proc_servidor, cfg.porta, token)
        if trava_adquirida and cfg.modo == "prod":
            try:
                liberar_trava(cfg.data_dir)
            except OSError:
                logger.warning("Não foi possível liberar lavie.lock no encerramento do launcher.")
        if consumir_flag_reinicio(cfg):
            logger.info("Reiniciando launcher após atualização automática.")
            subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve())],
                cwd=str(RAIZ_PROJETO),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )


if __name__ == "__main__":
    raise SystemExit(main())
