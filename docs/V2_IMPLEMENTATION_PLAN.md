# RELIANCE Edge V2 — Implementation Plan

| Phase | Work | Completion evidence |
|---|---|---|
| 0 | Freeze V1; isolated branch, config and DB | V1 unchanged; separate research DB |
| 1 | Download 5m/15m/daily history in valid API chunks | Coverage and gaps report per symbol/timeframe |
| 2 | Candlestick and next-bar engine | Six pattern tests + no-lookahead tests |
| 3 | Models A/B/C/D backtester | Reproducible logs, metrics, chronological OOS reports |
| 4 | Option archive and Greeks analysis | REST discovery separated from V3 timestamped option ticks; V3 ticks populate replay archive |
| 5 | V2 live-signal detection then paper validation | Five-stock shadow scanner connected to fresh V3 feed; paper release remains blocked |
| 6 | Staging dashboard | Local five-stock decision desk includes V3 health, walk-forward and option-premium grid panels |

## Current branch delivery

- Isolated V2 config loader and V2-only research SQLite store; production V1 `live` is untouched.
- Six directional candlestick patterns with next completed 5m-bar confirmation and session-boundary protections.
- EMA/RSI/ATR/VWAP/relative volume; completed 5m/15m/daily context alignment.
- Models A/B/C/D underlying-direction backtester and chronological train/validation/locked-test reporting.
- Session-aware REST option discovery archive, clearly labelled REST capture rather than exchange-timestamped evidence.
- Upstox Market Data Feed V3 full-mode collector for five stocks, NIFTY, India VIX and nearby CE/PE contracts. It records feed event timestamp, LTT, best bid/ask and quantities, volume, OI and Greeks; strike subscriptions are re-centred every five minutes.
- V3 instrument metadata maps option ticks to underlying, expiry, strike, option type and lot size. V3 option ticks populate the premium replay table with `UPSTOX_V3_CURRENTTS` provenance.
- Option premium stop/target grid backtester uses ask-side entries, bid-side exits, one-lot depth validation and unresolved missing or stale exits.
- Four Windows tasks: REST collector, V3 feed, shadow scanner and daily backup.
- Local V2 dashboard at `127.0.0.1:8502`: five-stock decision table, feed-health panel with per-instrument ages, archive provenance, walk-forward summary, premium grid and failed-gate explanations. It auto-refreshes every 10 seconds like V1.
- Technical context (5m VWAP/EMA/relative volume, 15m trend and prior completed daily trend) is computed for all five stocks even when there is no fresh pattern; no-pattern rows remain NO TRADE.

## Still required before paper or live release

- Supervised Windows/Upstox validation of V3 connect, reconnect, market_info, all five underlying feeds, index/VIX freshness, option feed timestamps, strike recentering and scheduled-task restarts.
- Historical news ingestion, source verification and event materiality review. The live rule classifier handles only a narrow set of explicit primary-source headline phrases; it is not semantic fact verification.
- Fundamentals are cached from quarterly income statements and key ratios for context; validated fundamental scoring remains future work.
- TMPV demerger/corporate-action and historical symbol continuity reconciliation.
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
- V2 runs LIVE_SIGNAL_ONLY and uses NO TRADE and SETUP WATCH. It does not place broker orders or issue a real-money BUY instruction.
- Numeric option premium stop/target, quantity and rupee loss remain NOT VALIDATED until option quote walk-forward testing and risk approval.
- News-domain provenance is not called fact verification.
- V2 now has an Upstox Market Data Feed V3 full-mode collector, stale-quote gates, a live feed health panel and a five-stock live-signal scanner that requires V3 spot/index/option evidence. REST is used for instrument/contract discovery only. The scanner polls its decision cycle every 30 seconds and is not a millisecond or guaranteed immediate alert service.


## V2 decision-release status (current)
- Branch contains V3 live-feed collection and a V3-to-option-replay archive bridge. The user has started the feed on Windows with the configured Upstox account; the 2026-12-03 log shows continuous saved message batches and the four scheduled task states are as expected. Per-instrument freshness still needs confirmation from the corrected dashboard.
- A 30-second live-signal scan records SETUP WATCH or NO TRADE; 15m analysis determines direction and 5m next-bar confirmation determines entry timing. The user screenshot shows all five watchlist rows present and NO TRADE decisions at that capture time. It cannot place orders and must not be treated as an instruction to enter.
- News phrase classification is displayed as an unverified research clue only. The live hybrid-news hard gate now requires verified=true; the phrase classifier by itself cannot pass it. No independent factual verification pipeline or historical news dataset is complete yet.
- Fundamentals are cached context only, not an intraday signal.
- The prepared historical data is visible in the dashboard, but walk_forward_v2.py has not yet been run (the dashboard showed no report). The option exit grid also has no report yet. Both outputs must be generated and reviewed; the option grid remains unapproved until sufficient independent trades, out-of-sample selection, full statutory charges and prospective validation are completed.
- Risk values are zero and release switches are false. No numeric stop, target, lot quantity or rupee loss is approved. A paper-position ledger, portfolio exposure enforcement, daily loss lock and EOD reconciliation are not implemented.
- Production V1 branch `live` remains unchanged.


## Dashboard operation update — 2026-12-03
- V2 dashboard now uses @st.fragment(run_every=10), matching V1's automatic 10-second refresh; no manual refresh click is required.
- Feed-health reads SQLite rows using sqlite3.Row (fix for the tuple-to-dict ValueError), shows index/underlying/active-option feed coverage, and groups quote archive records by timestamp basis and source.
- Latest V3 feed log is visible in the dashboard.


## Live-signal UI / timeframe release update
- The default dashboard is now a compact V1-style five-stock overview with essential columns only: Decision, direction, spot, 15m analysis, 5m entry trigger, identified finding, option, bid/ask, feed age and primary blocker.
- Detailed news, fundamentals, contract Greeks, risk fields and per-stock failed gates are inside the stock-by-stock expander; archive/backtest/log content is inside a collapsed Research & data health expander.
- The live-signal engine uses 15m completed trend/pattern as analysis and a direction-matched confirmed 5m next-bar pattern as the entry trigger. It polls every 30 seconds.
- Live broker execution is not enabled. Paper entry remains disabled until verified catalyst, historical OOS, option-premium exit, rupee risk and paper-ledger gates are satisfied.


## Latest data-pipeline correction
- The scanner now uses Upstox V3 Historical Candle Data for completed history through the previous trading day and Upstox V3 Intraday Candle Data for the current session. The intraday endpoint is required because the historical endpoint is not the intended current-session candle source.
- The scanner merges, sorts and removes duplicate timestamps, then excludes incomplete 5m/15m candles. Daily context is drawn only from previous completed daily candles.
- If a timeframe is short, the per-symbol report now includes actual row counts and the number of current-session completed 5m candles.
- Quote freshness is based on local receipt time plus a bounded (5-second) source-clock skew check. The dashboard displays receipt age and source clock skew separately; material skew fails closed.
- GitHub Actions verified the new logic and dashboard compile with 59 automated tests. Live Upstox endpoint responses still require confirmation on the user's Windows PC.
