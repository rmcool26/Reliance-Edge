@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup_windows.bat first.
  pause
  exit /b 1
)

REM Avoid accidentally launching duplicate data collectors.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match 'scripts[\\/]run_engine\.py' }; if ($p) { exit 0 } else { exit 1 }" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
  echo RELIANCE Edge engine is already running; not starting a duplicate collector.
) else (
  start "RELIANCE Edge Multi-Stock Engine" cmd /k "cd /d %~dp0 && .venv\Scripts\python.exe scripts\run_engine.py"
)

timeout /t 2 /nobreak >nul

REM If port 8501 is already listening, reuse the existing dashboard.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$listener=Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue; if ($listener) { exit 0 } else { exit 1 }" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
  echo Dashboard is already listening on port 8501.
) else (
  start "RELIANCE Edge Multi-Stock Dashboard" cmd /k "cd /d %~dp0 && set STREAMLIT_SERVER_HEADLESS=true && set STREAMLIT_BROWSER_GATHER_USAGE_STATS=false && .venv\Scripts\python.exe -m streamlit run app\dashboard.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false"
)

echo.
echo Engine and dashboard check completed.
echo Dashboard: http://127.0.0.1:8501
echo The dashboard remains available outside market hours; it shows the latest saved snapshot.
echo Keep the engine and dashboard windows running during the paper session.
echo.
