@echo off
REM ============================================================================
REM Proposito: Executa toda a suite de testes automaticos (pytest) e exibe
REM            o resultado de forma amigavel sem fechar a janela.
REM Uso:       De duplo clique neste arquivo (scripts\rodar_testes.bat).
REM            Opcional: passe --sem-pausa via terminal para nao pausar.
REM ============================================================================
setlocal
chcp 65001 >nul

cd /d "%~dp0.."

echo ========================================================
echo   La Vie en Parfum - Verificacao Automatica (Testes)
echo ========================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente .venv nao encontrado.
    echo De duplo clique em setup.bat na pasta principal primeiro.
    echo.
    if /i not "%~1"=="--sem-pausa" pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pytest -v
set "CODIGO=%errorlevel%"

echo.
if "%CODIGO%"=="0" (
    echo ========================================================
    echo   TUDO CERTO! Todos os testes passaram.
    echo ========================================================
) else (
    echo ========================================================
    echo   ATENCAO! Alguns testes falharam. Veja detalhes acima.
    echo ========================================================
)
echo.

if /i not "%~1"=="--sem-pausa" pause
exit /b %CODIGO%
