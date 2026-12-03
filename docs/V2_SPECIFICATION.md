# RELIANCE Edge V2 — Research Specification

## Frozen baseline
- Five-stock universe: RELIANCE, HDFCBANK, TMPV, INFY, DIVISLAB.
- Intraday long options only; paper execution only; no overnight positions.
- Analysis: completed 15-minute trend and 15-minute candle pattern, with previous completed daily context. Entry: completed 5-minute candle pattern and next-bar confirmation.
- 5m entry confirmation: the immediately following completed 5-minute candle must close beyond the 5m pattern candle extreme. The 15m analysis bias must agree with the 5m trigger.
- Hybrid news: verified, relevant and timestamp-eligible catalyst plus price action.
- Research: historical underlying testing plus prospective archive of actual option premiums.
- Production live branch, V1 settings, database and runtime remain untouched.

## Pattern library
Directional patterns: bullish/bearish engulfing, hammer, shooting star, morning star and evening star. Doji and inside bar are context-only. Mathematical definitions are versioned. A directional pattern waits for the next completed bar; bullish confirmation requires close above the pattern bar high, bearish confirmation requires close below the pattern bar low. No next bar means PENDING; failure means EXPIRED.

## Research models
A: V1-style EMA 9/21 plus session VWAP underlying-direction baseline.
B: confirmed candlestick patterns.
C: confirmed patterns plus completed 15m and daily trend, VWAP location and relative volume.
D: Model C plus verified timestamp-eligible directional news.

The historical backtester reports underlying points and explicitly labels results as an underlying-direction proxy, not options P&L. Prospective option-premium results require actual bid/ask/Greeks observations.

## Proposed research score
Initial weights only: news 15, 15m trend 20, price location 15, pattern 20, VWAP/momentum 10, relative volume 10, market/sector 10. The 70-point threshold is a research candidate, not a probability or production setting. Hard gates cannot be offset by score.

## Backtest controls
- Use only completed candles.
- Confirmation bar is the immediately following 5m bar.
- Underlying proxy fills at the next bar open after confirmation.
- Model D news must be verified and published no later than the 5m confirmation bar close.
- Use configurable per-side costs.
- Archive configuration and dataset hashes.
- Use chronological train/validation/locked-test splits and walk-forward windows before making strategy claims.
- Intraday positions must be closed at each session boundary; no overnight carry.

## Data splits
Proposed: 2022–2024 development; 2025 validation; 2026-01 through 2026-11 locked test. Verify coverage, symbol history, corporate actions and calendar completeness first. Do not optimize on the locked test.

## Option-premium research
Archive symbol, contract, expiry, timestamp, underlying, bid/ask and quantities, LTP, volume, OI, IV, delta, gamma, theta and vega. Entry buys at ask and exit sells at bid. Missing bid remains unresolved; never substitute LTP or a fabricated mark.

## Risk controls before V2 paper activation
Set rupee premium cap, daily loss cap, realistic transaction-cost model, session-end reconciliation and maximum holding time. Do not carry V1's zero premium cap into V2. Unresolved exit quotes must be flagged and block new entries pending reconciliation.

## Acceptance gates
1. Software: exact symbol mapping, complete candle validation, no repainting/lookahead, reproducible runs and pattern tests.
2. Historical: at least 100 aggregate OOS trades as an initial screening floor; target 30 occurrences/pattern where feasible; positive net expectancy after modeled costs; PF above 1.15 as a screening hurdle; persistence across at least two rolling windows. Insufficient sample means inconclusive.
3. Options: actual prospective quotes/Greeks, ask-side entry, bid-side exit, fees/slippage and valid exits.
4. Forward paper: 60–90 sessions or longer if sample inadequate; no overnight positions; portfolio limits and EOD reconciliation.
These are research hurdles, not claims of profitability.


## Forward option archive session
- The V2 REST option-chain collector runs only during the NSE single-stock derivatives regular session, 09:15–15:45 IST, subject to weekends and the configured NSE holiday file. This schedule follows NSE's November 2026 stock-derivatives session notice.
- The 2026 holiday file is versioned under config. If a new calendar year is not represented, collection fails closed until its holiday calendar is added.
- `observed_at` is the local capture timestamp. The Upstox REST option-chain response documents bid/ask and Greeks but not a per-contract exchange quote timestamp; do not describe local capture time as an exchange quote timestamp.
- The underlying last-trade time is stored separately when provided by the underlying quote endpoint.
- Daily exports are compressed CSV plus a JSON checksum/quality manifest; a consistent SQLite online backup is also written. The local SQLite DB remains the source of truth.
- Older captures taken before regular hours are preserved and labelled as legacy premarket/after-hours data during schema migration; they are not regular-session executable quote evidence.


## Live feed / dashboard status update — 2026-12-03
- User reports all four V2 scheduled tasks in expected states: OptionCollector Running, LiveMarketFeed Running, ShadowScanner Running and DailyArchiveBackup Ready.
- User's V3 collector log shows repeated successful batches of feed updates, confirming that the collector is receiving and persisting message batches. This does not yet prove that every required instrument is fresh at every scan.
- A dashboard-only ValueError came from converting default SQLite tuple rows to dictionaries in the feed-health view. The dashboard has been changed to use sqlite3.Row, and the feed-health panel now exposes per-instrument freshness and the latest V3 log.
- The V2 monitor now auto-refreshes every 10 seconds using Streamlit fragments, matching the V1 monitor's refresh cadence.
- Historical walk-forward has not yet been run on the prepared datasets, and the option-premium grid has no output until eligible alerts and V3 option ticks are available. Therefore the research acceptance gates remain open.


## V2 live-signal release (2026-12-03)
- Scanner mode is LIVE_SIGNAL_ONLY; it uses live Upstox V3 data and refreshes analysis every 30 seconds during the entry window.
- 15m EMA trend defines directional bias. A recent confirmed 15m candle pattern is displayed as analysis context; a fresh conflicting 15m pattern suppresses the setup.
- A matching 5m directional pattern confirmed by the next completed 5m candle is required for SETUP WATCH. A 5m pattern against the 15m direction is NO TRADE.
- The compact overview includes the finding column (15m/5m patterns, news event and other observed context); full factor evidence is in the stock expander.
- Paper entry and broker orders remain disabled. The current news classifier is not a fact-verification service, so the verified-news hard gate remains closed until an independent verification pipeline is implemented and tested.


## Current-day candle and feed timestamp correction — 2026-12-03
- Minute history for 5m/15m is requested only through the previous trading date. Current-day 5m/15m candles are fetched from Upstox Historical Candle Data V3 Intraday endpoint and merged with historical candles.
- Daily candles are requested through the previous date, sorted oldest-to-newest and restricted to completed sessions before EMA context is calculated.
- The scanner records per-stock history diagnostics: historical and current-day rows, completed 5m/15m/daily rows and today's completed 5m rows. The detailed stock expander displays these counts.
- V3 quote freshness uses local `received_at` for receipt age and compares `current_ts` as source-clock evidence. Up to 5 seconds of source clock lead is tolerated and shown separately; greater lead, missing timestamps or stale source events block the quote. Displayed feed ages are never negative.
