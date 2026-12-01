@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing project virtual environment. Run setup_windows.bat first.
  pause
  exit /b 1
)

REM Avoid starting a second Streamlit server on the same port.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$listener=Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue; if ($listener) { exit 0 } else { exit 1 }" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
  echo Dashboard is already listening on port 8501.
  start "" "http://127.0.0.1:8501"
  exit /b 0
)

REM Headless mode suppresses Streamlit's first-run email prompt.
set "STREAMLIT_SERVER_HEADLESS=true"
set "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"

echo Starting RELIANCE Edge Dashboard on http://127.0.0.1:8501
".venv\Scripts\python.exe" -m streamlit run "app\dashboard.py" --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
set "EXIT_CODE=%ERRORLEVEL%"
echo.
echo Streamlit exited with code %EXIT_CODE%.
echo Check the error shown above. Keep this window open when reporting the error.
pause
exit /b %EXIT_CODE%
