@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\backtest_underlying.py
pause
