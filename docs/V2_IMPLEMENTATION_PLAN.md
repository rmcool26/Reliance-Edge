# RELIANCE Edge V2 — Implementation Plan

| Phase | Work | Completion evidence |
|---|---|---|
| 0 | Freeze V1; isolated branch, config and DB | V1 unchanged; separate research DB |
| 1 | Download 5m/15m/daily history in valid API chunks | Coverage and gaps report per symbol/timeframe |
| 2 | Candlestick and next-bar engine | Six pattern tests + no-lookahead tests |
| 3 | Models A/B/C/D backtester | Reproducible logs, metrics, chronological OOS reports |
| 4 | Option archive and Greeks analysis | REST discovery separated from V3 timestamped option ticks; V3 ticks populate replay archive |
| 5 | V2 shadow then paper | Five-stock shadow scanner connected to fresh V3 feed; paper release remains blocked |
| 6 | Staging dashboard | Local five-stock decision desk includes V3 health, walk-forward and option-premium grid panels |

## Current branch delivery

- Isolated V2 config loader and V2-only research SQLite store; production V1 `live` is untouched.
- Six directional candlestick patterns with next completed 5m-bar confirmation and session-boundary protections.
- EMA/RSI/ATR/VWAP/relative volume; completed 5m/15m/daily context alignment.
- Models A/B/C/D underlying-direction backtester and chronological train/validation/locked-test reporting.
- Session-aware REST option discovery archive, clearly labelled REST capture rather than exchange-timestamped evidence.
- Upstox Market Data Feed V3 full-mode collector for five stocks, NIFTY, India VIX and nearby CE/PE contracts. It records feed event timestamp, LTT, best bid/ask and quantities, volume, OI and Greeks; strike subscriptions are re-centred every five minutes.
- V3 instrument metadata maps option ticks to underlying, expiry, strike, option type and lot size. V3 option ticks populate the premium replay table with `UPSTOX_V3_CURRENTTS` provenance.
- Option premium stop/target grid backtester uses ask-side entries, bid-side exits, one-lot depth validation and unresolved missing exits.
- Four Windows tasks: REST collector, V3 feed, shadow scanner and daily backup.
- Local V2 dashboard at `127.0.0.1:8502`: five-stock decision table, feed-health panel, archive quality, walk-forward summary, premium grid and failed-gate explanations.

## Still required before paper or live release

- Reliable instrument/strike recenter and feed reconnect tests on the user's Windows/Upstox account.
- Historical verified-news event ingestion and event classification. A publisher or official domain is provenance, not factual verification; hybrid news gate remains blocked.
- Fundamental snapshots and corporate-action reconciliation, especially TMPV demerger continuity.
- Real out-of-sample performance review across all five stocks, multiple regimes and patterns, including transaction costs.
- A complete statutory fee/tax model and robust option exit optimisation. Premium grid is research only.
- Paper position ledger, risk enforcement, daily loss lock and forced session exit.
- 60–90 prospective sessions of shadow/paper reconciliation before release.

No paper entries or live broker orders are enabled. V2 currently reports shadow decisions only; it must not be used as a live instruction until the release gates are approved.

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
