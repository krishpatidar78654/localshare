@echo off
setlocal

set "REPO_DIR=%~dp0"
set "VENV_PYTHON=%REPO_DIR%.venv\Scripts\python.exe"

if exist "%VENV_PYTHON%" (
    "%VENV_PYTHON%" "%REPO_DIR%publicshare.py" %*
) else (
    python "%REPO_DIR%publicshare.py" %*
)

exit /b %ERRORLEVEL%
