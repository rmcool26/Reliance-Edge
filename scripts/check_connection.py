from pathlib import Path
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import load_settings
from app.upstox import UpstoxClient

cfg = load_settings()
api = UpstoxClient(cfg["token"])

for label, key in (("NIFTY 50", cfg["app"]["nifty_key"]), ("INDIA VIX", cfg["app"]["india_vix_key"])):
    q = api.quote(key)
    print(f"{label}: LTP={q.get('last_price')} | fields={','.join(sorted(q.keys()))}")

status = api.get("/v2/market/status/NFO").get("data", {})
print(f"NFO market status: {status.get('status', 'UNKNOWN')}")

all_ok = True
for item in cfg.get("universe") or [{"symbol": cfg["app"].get("symbol", "RELIANCE"), "name": "Reliance Industries"}]:
    symbol = str(item.get("symbol", "")).upper()
    print(f"\n--- {symbol} / {item.get('name', symbol)} ---")
    try:
        matches = api.search_instrument(symbol, exchanges="NSE", segments="EQ", records=30)
        equity = next((row for row in matches if str(row.get("segment", "")).upper() == "NSE_EQ"
                       and str(row.get("trading_symbol", "")).upper() == symbol), None)
        if not equity:
            raise RuntimeError("Exact NSE equity instrument was not returned by instrument search.")
        key = equity["instrument_key"]
        isin = equity.get("isin")
        quote = api.quote(key)
        print(f"Equity: {key} | ISIN={isin} | LTP={quote.get('last_price')}")
        contracts = api.option_contracts(key)
        print(f"Stock-option contracts returned: {len(contracts)}")
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
        expiries = sorted({str(x.get("expiry")) for x in contracts
                           if x.get("expiry") and str(x.get("expiry")) > today})
        if not expiries:
            raise RuntimeError("No future stock-option expiry found.")
        expiry = expiries[0]
        chain = api.option_chain(key, expiry)
        print(f"Option chain: expiry={expiry} | strikes returned={len(chain)}")
        if not chain:
            raise RuntimeError("Option chain endpoint returned no strikes.")
        try:
            income = api.income_statement(isin)
            ratios = api.key_ratios(isin)
            news = api.market_news(key)
            print(f"Fundamentals: OK | key ratios: {len(ratios)} | instrument news: {len(news)}")
        except Exception as exc:
            print(f"WARNING — company research endpoints: {type(exc).__name__}: {exc}")
        print(f"{symbol}: CORE MARKET + OPTIONS CHECK PASSED")
    except Exception as exc:
        all_ok = False
        print(f"{symbol}: FAILED — {type(exc).__name__}: {exc}")

print("\nRead-only multi-stock connection check complete.")
print("This project has no broker order-placement method; execution remains PAPER ONLY.")
if not all_ok:
    raise SystemExit(1)
