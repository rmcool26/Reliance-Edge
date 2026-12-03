# RELIANCE Edge V2 Research

This branch is an isolated V2 development workspace. Production V1 remains on branch `live` and is not imported or modified.

Frozen choices: five-stock universe; intraday long options; 5-minute entry; 15-minute trend and daily context; next completed 5-minute candle confirmation; verified-news hybrid; historical underlying research plus prospective options quote archive; paper only; no overnight positions.

## Implemented foundation
- Six mathematically defined directional candle patterns; Doji and inside bar are context only.
- Next-bar confirmation, pending and expired states; confirmations do not cross session boundaries.
- EMA 9/21/20/50, RSI, ATR, VWAP, relative volume and completed 5m/15m/daily alignment.
- Models A/B/C/D underlying-direction research backtester, using next-bar open fills and per-side cost assumptions.
- Model C/D require completed 15m and daily history. Model D also requires timestamped verified news.
- Option quote archive schema and ask-entry/bid-exit forward replay. Missing exit bids remain unresolved.
- Upstox V3 historical download script and isolated research SQLite store.
- Separate forward option-chain collector (`scripts/collect_option_quotes_v2.py`) stores observed bid/ask, sizes, Greeks and IV in the V2 DB.
- Historical OHLCV validation report (`scripts/validate_history_v2.py`) flags data-quality anomalies for manual exchange-calendar review.
- Unit tests for patterns, session confirmation, indicators, model prerequisites and option fills.

All backtest results are explicitly underlying-direction proxies until forward option quotes are collected. This branch does not connect to the V1 production engine, does not change production settings and cannot place broker orders.

## Run
Use a separate checkout of this branch and the existing virtual environment/dependencies:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p "test_v2_*.py" -v
.venv\Scripts\python.exe scripts\download_history_v2.py --start 2022-01-01 --end 2026-11-30 --intervals 5 15 1d
.venv\Scripts\python.exe scripts\validate_history_v2.py
.venv\Scripts\python.exe scripts\collect_option_quotes_v2.py --once
.venv\Scripts\python.exe scripts\collect_option_quotes_v2.py --interval 30
.venv\Scripts\python.exe scripts\backtest_v2.py --symbol RELIANCE --csv data\v2\historical\RELIANCE_5m.csv --model ALL
```

Models C/D require corresponding 15m and daily CSVs. Model D also requires `--news-csv` with `published_at`, `score` and `verified` fields. The downloader uses the existing local Upstox read-only client and `.env`; never commit `.env` or `data/v2`.

Read `docs/V2_SPECIFICATION.md` and `docs/V2_IMPLEMENTATION_PLAN.md` for acceptance gates and remaining phases.