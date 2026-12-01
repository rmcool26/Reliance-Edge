# RELIANCE Edge dashboard startup and market-hours behaviour

## Why Chrome showed `ERR_CONNECTION_REFUSED`

The Streamlit window in the supplied screenshot was still displaying its first-run `Email:` prompt. Streamlit had not yet started listening on port 8501, so Chrome had no server to connect to. This is not a market-hours restriction.

The launchers now run Streamlit in headless mode, which suppresses the first-run email prompt, and bind the dashboard to `127.0.0.1:8501`.

## Start the dashboard

From PowerShell:

```powershell
cd C:\Reliance-Edge
.\.venv\Scripts\python.exe -m streamlit run app\dashboard.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

Keep that terminal open. Wait until Streamlit reports that the app is available at `http://127.0.0.1:8501`, then open that exact URL in Chrome.

Or double-click `start_dashboard.bat`. To run both the data engine and dashboard, double-click `start_all.bat`.

## Verify the listener

In a second PowerShell window:

```powershell
Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue
```

A listener should appear after Streamlit starts. You can also check the health endpoint:

```powershell
Invoke-WebRequest http://127.0.0.1:8501/_stcore/health -UseBasicParsing
```

Expected response body: `ok`.

If there is no listener, the Streamlit terminal contains the startup error. Keep it open and share the full error text. If the port is already in use, close the other process or select a different port consistently in the launcher and browser URL.

## Market-hours behaviour

The dashboard is **not** restricted to market hours. It is a local web server and should be visible whenever the dashboard process is running. During market hours it shows the latest live engine snapshot. Outside market hours it remains available and shows the latest saved snapshot with a `MARKET CLOSED / PRE-MARKET` notice; it does not create an executable entry. The engine and dashboard are separate processes: the dashboard can display the latest archived snapshot even when the engine is stopped, but the snapshot will be marked stale once it is older than 90 seconds.
