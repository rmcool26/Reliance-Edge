@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo V2 virtual environment not found. Create it and install requirements first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m streamlit run app\v2_research_dashboard.py --server.address 127.0.0.1 --server.port 8502
