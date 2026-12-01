# RELIANCE Edge Intelligence — V1 Multi-Stock Paper Desk

A free-first, Windows-first Indian stock-options research and paper-trading desk. It uses Upstox read-only market data, free issuer/exchange/RSS news, deterministic Python analysis modules, a local Streamlit dashboard and one SQLite archive. Hermes and all AI/LLM models are optional and not required.

**Mode:** long option buying only (BUY CE / BUY PE, then EXIT) · **Execution:** paper-only · **Broker orders:** no order-placement methods are included.

## V1 stock universe

V1 deliberately starts with five underlyings, including the original RELIANCE setup:

| Symbol | Company | Why included in V1 |
|---|---|---|
| RELIANCE | Reliance Industries | Existing baseline; active option contracts and deep displayed OI |
| HDFCBANK | HDFC Bank | Strong displayed option activity and OI |
| INFY | Infosys | Strong displayed option activity and OI |
| TMPV | Tata Motors Passenger Vehicles | Highest displayed contract volume among the selected V1 candidates in the research snapshot |
| DIVISLAB | Divi's Laboratories | Balanced displayed contract volume and OI |

The research shortlist uses the NDTV Profit “Most Active Stock Options” table accessed on 1 December 2026. Representative 29-Dec-2026 contract rows showed: TMPV 270 CE 10,329 volume / 5,390 OI (with several other TMPV strikes also active); HDFCBANK 900 CE 5,275 / 18,827; INFY 1200 CE 4,563 / 17,765; DIVISLAB 12000 CE 4,592 / 6,085; RELIANCE 1400 CE 3,231 / 23,242. These are individual contract-row observations, not totals aggregated over every strike or expiry. The selected basket also retains RELIANCE as the original reference symbol. DIXON and ICICIBANK showed active contracts too, but their displayed representative rows had lower OI than the selected rows; TATASTEEL showed stronger OI but lower volume in the observed row. This is a controlled V1 shortlist, not a permanent “top five” ranking. The engine rechecks every candidate using live Upstox bid/ask, displayed size, spread, volume, OI, delta and lot-size filters. It will produce NO TRADE when an individual contract does not qualify.

Sources used for the shortlist and implementation: [NDTV Profit — Most Active Stock Options](https://www.ndtvprofit.com/markets/option-chain/most-active-stock-options), [Upstox Instrument Search](https://upstox.com/developer/api-documentation/instrument-search/), [Upstox Option Chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/).

## What it does

- Produces the same consolidated report for all five stocks: News, Fundamentals, Market Context, Technical, Options, Strategy, Risk and Data Quality.
- Resolves each NSE equity instrument dynamically through Upstox Instrument Search and verifies that stock-option contracts exist. F&O instrument tokens are never hardcoded.
- Uses one shared NIFTY 50 / India VIX / NFO exchange-status snapshot for the whole scan cycle.
- Refreshes underlying quotes every 10 seconds; candles and option chains use a 30-second interval per stock. This is a near-live research desk, not tick-by-tick execution or HFT.
- Collects company-specific headlines from NSE announcements RSS, free publisher RSS, Google News RSS discovery and Upstox's instrument-linked news API. News aliases and search terms are configured per stock.
- Retrieves quarterly fundamentals and key ratios separately for each resolved company ISIN.
- Applies the same EMA 9/21, RSI 14, ATR, session VWAP and opening-range analysis to each stock.
- Selects long CE/PE candidates from each symbol's option chain using current bid/ask, volume, OI, spread and delta filters.
- Uses a portfolio-wide limit of one open paper position and two entries per day by default, not one trade per stock. This prevents five simultaneous positions from being opened simply because five symbols are scanned.
- Simulates buys at the option ASK and exits at the BID. Missing bid means no simulated exit is invented.
- Archives per-symbol snapshots, news, fundamentals cache, signals, option quotes, bars and paper trades in one SQLite database. Existing RELIANCE records are retained through an in-place schema migration.

## Free resources and known limits

- Upstox Analytics Token / Standard API: free, read-only data access as documented by Upstox. The project has no order-placement methods.
- Upstox Standard includes standard quotes, option chain / Greeks and underlying historical candles. Expired option contract history is not part of Standard; exact historical option premium backtests require paid Plus or the prospective option-quote archive collected by this project.
- News does not require a paid API. Free RSS/issuer/exchange/broker sources can be delayed, incomplete or unavailable; links and timestamps are shown and important stories should be verified.
- The initial stock list is based on a point-in-time active-contract liquidity screen. It is not a guarantee of future liquidity. Live spread/volume/OI checks remain mandatory.

See [docs/UNIVERSE_RESEARCH.md](docs/UNIVERSE_RESEARCH.md) for the liquidity shortlist rationale and [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) for the operating model and limitations.

## Update an existing `C:\Reliance-Edge` installation

1. Keep both the existing engine and dashboard windows open only long enough to save work, then stop them with `Ctrl+C`.
2. Make a backup of the full project folder: `Copy-Item C:\Reliance-Edge C:\Reliance-Edge_Backup_V1Multi -Recurse`.
3. Extract the update ZIP into `C:\Reliance-Edge` and choose **Replace existing files**. The package intentionally excludes `.env`, `.venv`, `data` and your Upstox token.
4. Do not rerun `setup_windows.bat` or `connect_upstox.bat`; the existing Python environment and token are retained.
5. Run `.venv\Scripts\python.exe scripts\run_tests.py`. Expected: `Ran 23 tests` followed by `OK`.
6. Run `check_connection.bat`. Confirm each symbol resolves, returns stock-option contracts and a current/future expiry chain.
7. Run `run_once.bat` for one consolidated five-stock report.
8. Run `start_all.bat`. Dashboard: `http://127.0.0.1:8501`.

## Windows commands

- `check_connection.bat` — checks all five symbols, option contracts/chains, fundamentals and instrument news.
- `run_once.bat` — one cycle for all enabled symbols, printed in a single report.
- `start_engine.bat` — multi-stock engine only.
- `start_dashboard.bat` — dashboard only.
- `start_all.bat` — multi-stock engine and dashboard.
- `.venv\Scripts\python.exe scripts\run_tests.py` — offline/mocked unit and integration tests.

Keep the engine and dashboard terminals running during the session. Dashboard availability is independent of market hours; when NFO is closed it shows the latest saved reports and blocks paper entries.

## Important configuration

Edit `config/settings.yaml`:

- `universe`: the V1 watchlist, company aliases and news search query per symbol.
- `polling`: quote, candle, option-chain and news refresh intervals. Do not make intervals more aggressive without checking Upstox rate limits.
- `strategy.weights` and `signal_threshold`: starter research parameters, not fitted/proven edges.
- `paper.max_open_positions`: portfolio-wide open paper position cap (default 1).
- `paper.max_entries_per_day`: portfolio-wide daily entry cap (default 2).
- `paper.stop_loss_pct` / `paper.target_pct`: unvalidated starter settings.
- `paper.max_premium_per_trade_inr`: leave at 0 only if you intentionally accept no configured premium-budget cap; set a cash amount before using the journal as a realistic risk-budget simulator.
- `paper.transaction_cost_per_side_inr`: currently zero. Until configured, journal P&L is gross and excludes brokerage, taxes and slippage beyond bid/ask spread.

Do not lower liquidity or data-quality filters to force trades. A quiet symbol or market should remain NO TRADE.

## Disclaimer

This is experimental decision-support software, not a promise of profitable options trading or personalized financial advice. Signal scores are not probabilities. Keep it paper-only until there are enough forward observations across symbols and market regimes to estimate expectancy after realistic costs.


## Streamlit Community Cloud remote dashboard

A separate read-only remote dashboard is available on the `deploy/cloud-dashboard` branch. It reads published snapshots from Supabase; the Windows machine continues to run the Upstox engine. Follow [STREAMLIT_CLOUD_DEPLOY.md](STREAMLIT_CLOUD_DEPLOY.md). Do not deploy the local `app/dashboard.py` entry point to Community Cloud.
