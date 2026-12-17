@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYTHONUNBUFFERED=1"
set "PYTHONIOENCODING=utf-8"
if not defined PORT set "PORT=5151"
set "GHOST_PORT=%PORT%"
set "PORT_MANAGER_MODE=1"
if not exist "config_local.py" if not defined GHOST_PASSWORD (
  echo [ERROR] Set GHOST_PASSWORD and GHOST_MEDIA_DIR before running. 1>&2
  exit /b 1
)
echo [gHost] http://127.0.0.1:%PORT%/
if exist ".venv-portmanager\Scripts\python.exe" (
  ".venv-portmanager\Scripts\python.exe" -c "import flask, flask_login, imageio_ffmpeg" >nul 2>&1
  if not errorlevel 1 goto :pmvenv
)
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import flask, flask_login, imageio_ffmpeg" >nul 2>&1
  if not errorlevel 1 goto :venv
)
where python.exe >nul 2>&1
if not errorlevel 1 goto :python
where py.exe >nul 2>&1
if not errorlevel 1 goto :py
echo [ERROR] Python 3 not found. 1>&2
exit /b 1

:pmvenv
".venv-portmanager\Scripts\python.exe" -u app.py
exit /b %errorlevel%

:venv
".venv\Scripts\python.exe" -u app.py
exit /b %errorlevel%

:python
python.exe -u app.py
exit /b %errorlevel%

:py
py.exe -3 -u app.py
exit /b %errorlevel%
