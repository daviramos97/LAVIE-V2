@echo off
setlocal
chcp 65001 >nul

cd /d "%~dp0"

echo ========================================================
echo   La Vie en Parfum - Configuracao do Ambiente (v2)
echo ========================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERRO] Python nao encontrado no PATH.
    echo Instale o Python 3.12+ marcando "Add Python to PATH" e tente novamente.
    goto :fim_erro
)

for /f "tokens=*" %%v in ('python --version 2^>^&1') do set "PY_VER=%%v"
echo [OK] Encontrado: %PY_VER%

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo [1/3] Criando ambiente virtual em .venv...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERRO] Falha ao criar o ambiente virtual .venv.
        goto :fim_erro
    )
) else (
    echo.
    echo [1/3] Ambiente virtual .venv ja existe. Reutilizando...
)

echo.
echo [2/3] Atualizando pip e instalando dependencias...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo [AVISO] Nao foi possivel atualizar o pip, continuando com a versao atual...
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRO] Falha ao instalar dependencias de requirements.txt.
    goto :fim_erro
)

echo.
echo [3/3] Verificando arquivo .env...
if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo [OK] Arquivo .env criado a partir de .env.example.
    ) else (
        echo [AVISO] .env.example nao encontrado.
    )
) else (
    echo [OK] Arquivo .env ja existe - mantido sem alteracoes.
)

echo.
echo ========================================================
echo   Setup concluido com sucesso!
echo ========================================================
echo.
echo Proximos passos:
echo   Rodar testes:   .venv\Scripts\python -m pytest
echo   Iniciar app:    .venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
echo   Testar saude:   http://127.0.0.1:8765/saude
echo.
echo %cmdcmdline% | findstr /i /c:"/c \"\"" >nul && pause
exit /b 0

:fim_erro
echo.
echo Setup interrompido com erro.
echo %cmdcmdline% | findstr /i /c:"/c \"\"" >nul && pause
exit /b 1
