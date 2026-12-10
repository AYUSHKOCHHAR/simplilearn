@echo off
title SimpliLearn AI
cd /d "%~dp0backend"
if not exist .venv ( python -m venv .venv )
call .venv\Scripts\activate.bat
".venv\Scripts\python.exe" -m pip install --default-timeout=100 -q -r requirements.txt
echo.
echo ===== Starting SimpliLearn AI at http://localhost:8000 =====
start "" http://localhost:8000
".venv\Scripts\python.exe" -m uvicorn app.main:app --port 8000
pause
