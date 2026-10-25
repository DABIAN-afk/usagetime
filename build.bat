@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "USAGETIME_DATA_DIR=%CD%\.build-data"
set "PYINSTALLER_CONFIG_DIR=%CD%\.build-cache"
set "TEMP=%CD%\.build-temp"
set "TMP=%TEMP%"
if not exist "%TEMP%" mkdir "%TEMP%"
if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -B -m pip install -r requirements-build.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -B generate_icon.py
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -B -m unittest discover -v
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -B -m PyInstaller app.spec --clean --noconfirm
if errorlevel 1 exit /b 1
echo Build complete: dist\UsageTracker\UsageTracker.exe
