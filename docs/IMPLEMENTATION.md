# RELIANCE Edge — V1 Multi-Stock Implementation Notes

## Architecture

The system no longer depends on Hermes or any LLM. One Python process schedules deterministic analysis modules for every configured symbol. Each symbol gets its own Upstox equity instrument, candles, option chain, company news, fundamentals and snapshot. NIFTY 50, India VIX and NFO market status are fetched once per portfolio scan and shared across symbols.

The V1 universe is configured in `config/settings.yaml` and currently contains RELIANCE, HDFCBANK, INFY, TMPV and DIVISLAB. Each underlying is resolved at startup through Upstox Instrument Search using an exact NSE equity symbol match. The engine then checks that Upstox returns stock-option contracts for that equity. No option contract token is hardcoded; current contract keys, lot size and expiry metadata are loaded from the broker instrument master.

The same report schema is produced for every stock:

1. News & Catalyst Agent
2. Fundamentals Agent
3. Market Context Agent
4. Technical Analysis Agent
5. Options Selection Agent
6. Strategy & Signal Validator
7. Risk Manager
8. Data Quality Monitor

These are lightweight Python analysis modules, not separate LLM bots. This avoids local model downloads, quota exhaustion and slow prompt/tool loops.

## Stock universe research

The V1 basket was selected from the NDTV Profit “Most Active Stock Options” table accessed on 1 December 2026. Representative 29-Dec-2026 contracts included TMPV 270 CE (10,329 volume / 5,390 OI; several other TMPV strikes also appeared near the top), HDFCBANK 900 CE (5,275 / 18,827), INFY 1200 CE (4,563 / 17,765), DIVISLAB 12000 CE (4,592 / 6,085) and RELIANCE 1400 CE (3,231 / 23,242). The screen also showed active DIXON and ICICIBANK contracts, and TATASTEEL showed a higher OI but lower volume in the observed row. These are individual contract-row observations, not underlying-wide consolidated totals. RELIANCE remains in the five-symbol basket as the original anchor; the other four were selected to broaden sector and option-chain coverage without adding too many symbols in the first live trial. This is a point-in-time shortlist, not a permanent ranking. Every live entry candidate is independently checked for positive bid/ask and displayed sizes, spread, volume, OI, delta and valid lot size.

The research observations and alternatives considered are recorded in [UNIVERSE_RESEARCH.md](UNIVERSE_RESEARCH.md).

## Data and rate-limit design

- Upstox's Instrument Search API resolves NSE equity instrument keys and ISINs dynamically.
- Upstox's option-contract endpoint confirms listed stock options and provides current contracts; its option-chain endpoint supplies bid/ask, volume, OI, Greeks and IV.
- One NIFTY 50 quote, one India VIX quote and one NFO market-status request are shared across all symbols each cycle.
- The engine then fetches one underlying quote per stock. Per-symbol option chains and candle refreshes are staggered by their configured interval.
- Upstox documents the Standard API at up to 50 requests/sec and 500/min; the current five-symbol polling design is much lower than those ceilings. Keep backoff and avoid shortening intervals simply to produce more console output.
- Each symbol's NewsCollector uses its own aliases/search query and Upstox instrument-news key. Reliance Investor Relations is only attached to RELIANCE; it is not mixed into other companies' feeds.
- Fundamentals are fetched by the resolved ISIN and cached independently per symbol.

## Portfolio paper controls

- Option buying only: BUY CE / BUY PE, followed by EXIT/HOLD.
- One open paper position across the entire universe by default.
- Two entries per day across the entire universe by default.
- One lot maximum by default, with premium exposure reported from actual lot size and ask price.
- A symbol cannot create a second position while another symbol already holds the portfolio slot.
- Simulated entry price uses the current option ASK. Simulated exit uses the current BID. A missing/zero bid never fabricates an exit.
- No broker order-placement method is implemented.

## Strategy gates

1. NFO exchange status must be `NORMAL_OPEN` for an executable paper entry.
2. Symbol-specific spot timestamp, candles and option chain must pass data quality checks.
3. No entry before 09:30 IST; no fresh entry after the configured cutoff.
4. Technical confirmation is mandatory.
5. A fresh directional company-news catalyst is required by default.
6. Market context must not materially contradict the setup.
7. The selected option must have a valid two-sided quote, non-zero bid and ask sizes, acceptable spread, minimum current volume/OI and delta in the configured range.
8. Risk Manager must approve the selected one-lot exposure.
9. Portfolio-wide position and daily-entry caps apply across all five symbols.

## Scoring

Starter weights: news 25%, technical 40%, broad market 20%, fundamentals 15%. Module scores range from -1 to +1; absent modules are excluded and weights renormalised. The starter signal threshold is ±0.58. These settings are research hypotheses, not proven profitable parameters. Scores are not probabilities of profit. The keyword headline scanner can miss context; source links must be checked manually.

## Archive and backtesting limits

The SQLite database stores snapshots and signals by symbol, news by symbol, company-specific fundamentals cache, underlying candles, option quotes and paper trades. Existing single-symbol databases are migrated in place; old RELIANCE rows default to symbol `RELIANCE`.

Upstox Standard historical candles can test underlying directional rules. Expired option-contract candles are a paid Plus capability, so the application collects current option quotes prospectively for forward replay. Historical underlying backtests must not be presented as an options premium backtest. News archives start only when the engine is running and cannot reconstruct all historical stories.

## Safety / interpretation

This remains experimental paper-trading research. Keep the system paper-only. No live orders are sent. A liquid shortlist is not a guarantee of tight spreads at every strike; the live contract filters can reject a symbol. The engine can skip an unavailable ticker without stopping the other symbols. Monitor each symbol's data-health row and treat missing/stale data as NO TRADE.
