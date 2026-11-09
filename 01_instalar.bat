@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python -m venv .venv
) else (
    py -3 -m venv .venv
)
if errorlevel 1 goto error
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
if not exist .env copy .env.example .env >nul
echo Instalacion terminada. Completa .env siguiendo README.md.
pause
exit /b 0
:error
echo No se pudo completar la instalacion. Instala Python 3.11 o posterior y revisa la conexion.
pause
exit /b 1
