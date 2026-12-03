@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONUNBUFFERED=1"
set "PYTHONIOENCODING=utf-8"

set "PORT=5000"
set "GHOST_PORT=%PORT%"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import flask, flask_login, imageio_ffmpeg" >nul 2>&1
  if not errorlevel 1 goto :venv
)
where python >nul 2>&1
if not errorlevel 1 goto :python
where py >nul 2>&1
if not errorlevel 1 goto :py
echo [ERROR] Python 3 not found. Install requirements.txt in a local virtual environment. 1>&2
exit /b 1

:venv
".venv\Scripts\python.exe" -u app.py
exit /b %errorlevel%

:python
python -u app.py
exit /b %errorlevel%

:py
py -3 -u app.py
exit /b %errorlevel%
