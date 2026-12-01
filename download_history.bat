@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\download_history.py --days 365
pause
