# V2 Decision Desk — Summary Table and Release Rules

## User outcome
A trader must be able to scan all five stocks in one overview and understand: state, direction, catalyst, technical confirmation, exact option contract, entry conditions, invalidation, option SL/target, quantity, rupee risk and why the signal is blocked.

## One-row overview
Required columns (horizontal scrolling is acceptable):
1. Symbol and spot; quote age.
2. Decision state: NO TRADE, SETUP WATCH, PAPER PLAN READY. Never say BUY CE/PE while release gates are blocked.
3. 15m directional analysis and latest 15m pattern; 5m entry pattern and next-bar confirmation time.
4. Previous completed daily trend and 5m VWAP/EMA/relative-volume context.
5. Identified finding column summarising 15m/5m pattern, news event/headline and other detected context; full source detail is in the expander.
6. NIFTY/VIX state and status.
7. Exact option symbol, CE/PE, strike, expiry, instrument key and lot size.
8. Live bid/ask, bid/ask quantity, spread, quote time/age, volume, OI, IV and delta.
9. Entry trigger and entry limit. Use the ask as the conservative paper entry reference; a live entry requires a fresh WebSocket quote and sufficient ask quantity.
10. Underlying technical invalidation level.
11. Option premium stop and target, quantity, max rupee loss, max premium outlay and R:R.
12. Signal expiry and failed gates.

Detailed expander for each symbol contains all underlying and option evidence and reason codes.

## Decision state contract
- NO TRADE: no confirmed fresh directional pattern, missing/stale source data, contradictory trend/context, or any critical feed/gate unavailable.
- SETUP WATCH: 15m analysis is directional and an aligned 5m pattern is confirmed by the immediately following completed 5m candle, but one or more other research or market gates is not approved. This is observation only, not an instruction to buy.
- PAPER PLAN READY: reserved for a later release after every hard gate passes and a separate risk-approved paper executor is enabled. It remains disabled in this branch.
- No live order state exists in V2. The app cannot place orders.

## Entry and contract gates
- Intraday, 5m entry, completed 15m and prior completed daily context; no overnight positions.
- Opening filter begins 09:30 IST; no new entries at/after 14:45 IST; plan exit before derivatives session close.
- Fresh completed 5m candle and fresh underlying/index quotes.
- Exact contract instrument key/expiry from Upstox. CE for bullish, PE for bearish.
- Candidate delta band, spread %, volume, OI; also validate best ask and bid quantities against the intended lot count. Missing or stale quote means no plan.
- For rapid alerts use Upstox Market Data Feed V3 full mode for selected underlying, index and candidate options. The feed delivers exchange feed time/LTT and best bid/ask depth/Greeks. REST option chain is discovery, not the entry-price authority.

## Stop, target and sizing — not approved yet
The dashboard must not invent a stop or target from the underlying candle or copy an untested V1 setting.
Research alternatives:
A. Premium-based stop/target grid (e.g. 15/20/25% stops crossed with 20/30/40% targets) using observed option bid/ask sequences.
B. Underlying structural invalidation from the pattern extreme plus ATR buffer, mapped to option premium using observed option quotes at the first subsequent timestamp.
C. Volatility/ATR regime-aware premium exits, time stop and session-end exit.
Use bid for option exits and ask for entries. Include exchange/broker charges, taxes, slippage and gaps. Test for missing quotes and unfilled exits; do not mark at LTP when bid is unavailable.
Choose an exit model on train/validation only, then freeze it before the locked test. Only the selected, out-of-sample validated rules may populate numeric SL/target fields. Until then show “NOT VALIDATED — NO EXECUTABLE PLAN”.

## Live feed architecture
1. REST contracts and option-chain discovery after a candidate setup.
2. Subscribe selected underlying + index/VIX + candidate CE/PE instrument keys to Upstox Market Data Feed V3 full mode.
3. Persist feed receive time, exchange LTT/currentTs, best five levels, sizes, volume, OI and Greeks.
4. Quote freshness, connection heartbeat, market status and time-sync gates must all pass.
5. A disconnected or stale feed immediately suppresses alerts and turns every row to NO TRADE.

## News gate
A trusted domain is only source provenance; it does not validate the factual accuracy, materiality or directional relevance of the article. Use official company/exchange source, deduplicate, verify publication time and instrument mapping, classify the event type and magnitude, and persist headline/link/review status. Until that pipeline is tested, news must not be represented as verified catalyst evidence.

## Validation before paper/live alerts
- Historical underlying walk-forward: train 2022–2024, validation 2025, locked test 2026-01-01 to 2026-11-30; no tuning on locked test.
- Resolve TMPV demerger/corporate actions and historical symbol continuity first.
- Pattern sample counts and trade count floors; performance after costs and by stock/pattern/regime.
- Option-premium replay with observed quote snapshots, realistic fills and expiry mapping. Current archive has premarket-only rows for 2026-12-03; it is not a regular-session option test sample.
- Prospective paper/shadow 60–90 sessions, reconcile every alert and invalidation/exit.
- Release decision separately reviewed. Production V1 stays untouched.

## Current status
The decision table and shadow report are research UX, not trade advice. Paper entry is disabled; risk rupee budgets are zero/unconfigured; no numeric option SL/target can be shown as valid. The project is not released for live trading.


## Compact live dashboard
- Default screen is a V1-like compact five-stock overview. Only essential columns are shown; detailed evidence and research tables are collapsed by default.
- Auto-refresh interval: 10 seconds. Scanner analysis interval: 30 seconds.
- 15m completed trend/pattern is the analysis layer. 5m next-bar pattern confirmation is the entry-timing layer. Direction mismatch means NO TRADE.
- The identified finding column must show the relevant detected pattern/news/context, and the detailed expander contains evidence links, source status, fundamentals, option quote/depth, risk and failed gates.
- LIVE_SIGNAL_ONLY does not imply broker execution. Paper entry and live orders remain disabled until all release gates are separately approved.
