@echo off
REM ============================================================================
REM Proposito: Abre o ERP La Vie en Parfum em modo de desenvolvimento (dev)
REM            e abre automaticamente o navegador na pagina inicial de teste.
REM Uso:       De duplo clique neste arquivo (scripts\abrir_dev.bat).
REM            Para encerrar o sistema, feche a janela preta que abrir.
REM ============================================================================
setlocal
chcp 65001 >nul

cd /d "%~dp0.."

echo ========================================================
echo   La Vie en Parfum - Abrindo sistema para teste
echo ========================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo Ambiente ainda nao configurado. Executando setup.bat...
    echo.
    call setup.bat
    if errorlevel 1 (
        echo [ERRO] Nao foi possivel configurar o ambiente.
        pause
        exit /b 1
    )
)

set "URL_DESTINO=http://127.0.0.1:8765/saude"

echo O sistema esta iniciando em: %URL_DESTINO%
echo O navegador vai abrir automaticamente em alguns segundos.
echo.
echo IMPORTANTE: Deixe esta janela aberta enquanto estiver usando.
echo             Para fechar o sistema, basta fechar esta janela.
echo ========================================================
echo.

REM Abre o navegador em segundo plano apos aguardar o servidor subir
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start "" "%URL_DESTINO%""

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload
if errorlevel 1 (
    echo.
    echo [ERRO] O servidor foi encerrado com erro.
    pause
    exit /b 1
)
