@echo off
setlocal

cd /d "%~dp0"

set "ROOT=%~dp0"
for %%I in ("%ROOT%.") do set "ROOT=%%~fI"

set "VENV_DIR=.venv"
set "PYTHON_EXE=%VENV_DIR%\\Scripts\\python.exe"

if not exist "%PYTHON_EXE%" (
  echo [1/4] Create venv
  python -m venv "%VENV_DIR%"
  if errorlevel 1 (
    echo Failed to create venv. Ensure Python is installed.
    pause
    exit /b 1
  )
)

set "NEED_DEPS=1"
"%PYTHON_EXE%" -c "import flask" >nul 2>&1
if %errorlevel%==0 set "NEED_DEPS=0"

if "%NEED_DEPS%"=="1" (
  echo [2/4] Install Python deps
  "%PYTHON_EXE%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Failed to install requirements.
    pause
    exit /b 1
  )
) else (
  echo [2/4] Python deps already installed
)

set "FFMPEG_BIN=%ROOT%\\tools\\ffmpeg\\bin"
if exist "%FFMPEG_BIN%\\ffmpeg.exe" (
  echo [3/4] ffmpeg already installed
) else (
  echo [3/4] Setup ffmpeg
  powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\\scripts\\setup_ffmpeg.ps1" -Root "%ROOT%"
  if errorlevel 1 (
    echo Failed to setup ffmpeg.
    pause
    exit /b 1
  )
)
set "PATH=%FFMPEG_BIN%;%PATH%"

echo [4/4] Start app
"%PYTHON_EXE%" app.py
pause
