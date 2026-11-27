@echo off
REM ============================================================================
REM Proposito: Atualiza o codigo do ERP La Vie en Parfum a partir do GitHub
REM            (git pull --ff-only) e reinstala dependencias se requirements.txt mudou.
REM Uso:       De duplo clique em atualizar.bat na pasta do projeto.
REM ============================================================================
setlocal
chcp 65001 >nul

cd /d "%~dp0"

echo ========================================================
echo   La Vie en Parfum - Atualizacao do Sistema (v2)
echo ========================================================
echo.

where git >nul 2>nul
if errorlevel 1 (
    echo [ERRO] Git nao encontrado no PATH.
    echo Instale o Git para Windows e tente novamente.
    goto :fim_erro
)

for /f "delims=" %%h in ('git rev-parse HEAD 2^>nul') do set "HEAD_ANTES=%%h"

echo [1/2] Buscando atualizacoes no GitHub...
git pull --ff-only
if errorlevel 1 (
    echo.
    echo [ERRO] Nao foi possivel atualizar via git pull --ff-only.
    echo Verifique sua conexao com a internet ou se ha alteracoes locais pendentes.
    goto :fim_erro
)

for /f "delims=" %%h in ('git rev-parse HEAD 2^>nul') do set "HEAD_DEPOIS=%%h"

echo.
if "%HEAD_ANTES%"=="%HEAD_DEPOIS%" (
    echo [OK] O sistema ja estava na versao mais recente.
    goto :fim_ok
)

echo Novas alteracoes aplicadas:
git log --oneline %HEAD_ANTES%..%HEAD_DEPOIS%
echo.

git diff --name-only %HEAD_ANTES% %HEAD_DEPOIS% | findstr /i /x "requirements.txt" >nul
if not errorlevel 1 (
    echo [2/2] requirements.txt foi alterado. Atualizando dependencias...
    if not exist ".venv\Scripts\python.exe" (
        echo Ambiente virtual .venv nao encontrado. Executando setup.bat...
        call setup.bat
        if errorlevel 1 goto :fim_erro
    ) else (
        ".venv\Scripts\python.exe" -m pip install -r requirements.txt
        if errorlevel 1 (
            echo [ERRO] Falha ao instalar dependencias atualizadas.
            goto :fim_erro
        )
    )
    echo [OK] Dependencias atualizadas com sucesso.
) else (
    echo [2/2] requirements.txt nao mudou. Nenhuma dependencia nova necessaria.
)

:fim_ok
echo.
echo ========================================================
echo   Atualizacao concluida com sucesso!
echo ========================================================
echo.
pause
exit /b 0

:fim_erro
echo.
echo Atualizacao interrompida com erro.
echo.
pause
exit /b 1
