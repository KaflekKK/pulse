@echo off
REM Buduje instalator Pulse na Windowsie: dist\PulseSetup-1.0.0.exe
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
if not exist .build-venv %PY% -m venv .build-venv
.build-venv\Scripts\python -m pip install -U pip
.build-venv\Scripts\pip install -r requirements.txt pyinstaller
where iscc >nul 2>nul || if not exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" if not exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" winget install -e --id JRSoftware.InnoSetup --accept-source-agreements --accept-package-agreements
.build-venv\Scripts\python build.py
pause
