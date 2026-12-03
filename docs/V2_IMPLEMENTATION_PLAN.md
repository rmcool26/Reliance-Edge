# RELIANCE Edge V2 — Implementation Plan

| Phase | Work | Completion evidence |
|---|---|---|
| 0 | Freeze V1; isolated branch, config and DB | V1 unchanged; separate research DB |
| 1 | Download 5m/15m/daily history in valid API chunks | Coverage and gaps report per symbol/timeframe |
| 2 | Candlestick and next-bar engine | Six pattern tests + no-lookahead tests |
| 3 | Models A/B/C/D backtester | Reproducible logs, metrics, chronological OOS reports |
| 4 | Option archive and Greeks analysis | Actual timestamped quotes and ask/bid fills |
| 5 | V2 shadow then paper | Session audit, EOD reconciliation and risk limits |
| 6 | Staging dashboard | Local five-stock decision overview now added; live feed, backtest lab, options and risk analytics remain in progress |

## This branch's initial delivery
Implemented foundations: pattern detector, next-bar status, feature calculations, strict completed 15m/daily as-of alignment, A/B/C/D underlying proxy backtest, research SQLite schema, historical Upstox downloader, history-validation report, session-aware option quote collector, forward quote quality fields, daily compressed CSV/SQLite backup, Windows Task Scheduler installer, malformed-session research preparation, CLI backtest runner, option quote replay and automated tests.

Not yet complete: historical verified-news event ingestion, automated walk-forward orchestration, full market/sector historical pipeline, live V2 engine integration, continuous option quote collector, full option-paper replay/report, risk-model comparison, staging dashboard and 60–90 session paper operation.

## Run locally
Use an isolated checkout of v2-research and the existing Windows V1 virtual environment. The V2 research DB is separate.

    .venv\Scripts\python.exe -m unittest discover -s tests -p "test_v2_*.py" -v
    .venv\Scripts\python.exe scripts\download_history_v2.py --start 2022-01-01 --end 2026-11-30 --intervals 5 15 1d
    .venv\Scripts\python.exe scripts\backtest_v2.py --symbol RELIANCE --csv data\v2\historical\RELIANCE_5m.csv --model ALL

Models C/D need matching 15m and daily files. Model D also needs a timestamped news CSV with published_at, score and verified columns. The downloader uses the existing local .env Upstox Analytics Token. Never commit tokens, .env, DB files or downloaded data.


## Decision-desk update
- Added a five-stock overview table with contract, quote, pattern, context, news provenance, entry trigger, spot invalidation and risk/exit fields.
- Added per-stock detailed evidence and failed-gate explanations.
- Always displays all five symbols; absent scans are labelled NO CURRENT SCAN.
- V2 uses the labels NO TRADE and SETUP WATCH — NOT APPROVED. It does not issue a BUY instruction.
- Numeric option premium stop/target, quantity and rupee loss remain NOT VALIDATED until option quote walk-forward testing and risk approval.
- News-domain provenance is not called fact verification.
- Immediate execution alerts require Upstox Market Data Feed V3 full-mode integration with live bid/ask depth, feed timestamps and stale-feed suppression. The current scanner still uses REST polling for discovery and is not an instant execution alert service.
