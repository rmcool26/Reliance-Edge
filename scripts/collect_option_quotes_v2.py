from __future__ import annotations
import argparse, sys, time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
IST=ZoneInfo("Asia/Kolkata")


def resolve_symbol(api,symbol):
    rows=api.search_instrument(symbol,exchanges="NSE",segments="EQ",records=30)
    return next((r for r in rows if str(r.get("trading_symbol","")).upper()==symbol.upper()
                 and str(r.get("segment","")).upper()=="NSE_EQ" and r.get("instrument_key")),None)


def choose_expiry(contracts,today):
    expiries=sorted({str(x.get("expiry")) for x in contracts if x.get("expiry")})
    for value in expiries:
        try:
            if (date.fromisoformat(value)-today).days>1: return value
        except ValueError:
            continue
    return None


def main():
    p=argparse.ArgumentParser(description="Archive live Upstox option-chain quotes into the separate V2 research DB")
    p.add_argument("--symbols",nargs="*",default=None)
    p.add_argument("--interval",type=float,default=30.0)
    p.add_argument("--once",action="store_true")
    args=p.parse_args()
    if args.interval<10: raise SystemExit("Use --interval >= 10 seconds; respect Upstox rate limits.")
    from app.config import load_settings
    from app.upstox import UpstoxClient
    from v2.storage import ResearchStore
    cfg=load_settings(); api=UpstoxClient(cfg["token"])
    universe=cfg.get("universe",[])
    wanted={x.upper() for x in args.symbols} if args.symbols else None
    items=[x for x in universe if not wanted or str(x.get("symbol","")).upper() in wanted]
    today=datetime.now(IST).date()
    resolved=[]
    for item in items:
        symbol=str(item.get("symbol","")).upper()
        try:
            equity=resolve_symbol(api,symbol)
            if not equity: raise RuntimeError("Exact NSE_EQ instrument mapping not found")
            contracts=api.option_contracts(equity["instrument_key"])
            expiry=choose_expiry(contracts,today)
            if not expiry: raise RuntimeError("No option expiry beyond one-day avoidance window")
            resolved.append((symbol,equity["instrument_key"],expiry))
            print(f"[option-archive] {symbol}: {equity['instrument_key']} expiry={expiry} contracts={len(contracts)}")
        except Exception as exc:
            print(f"[option-archive] {symbol}: unavailable: {type(exc).__name__}: {exc}")
    if not resolved: raise SystemExit("No symbols resolved; check Upstox token and V1 universe config.")
    store=ResearchStore(str(ROOT/"data"/"v2"/"research.db"))
    while True:
        cycle_start=time.time()
        for symbol,underlying,expiry in resolved:
            try:
                chain=api.option_chain(underlying,expiry)
                # Store expiry at row level when the chain omits it on the nested option records.
                for row in chain:
                    row.setdefault("expiry",expiry)
                spot=api.quote(underlying).get("last_price")
                saved=store.save_option_quotes(symbol,datetime.now(IST).isoformat(timespec="seconds"),chain,spot)
                print(f"[option-archive] {symbol}: archived {saved} observed contracts")
            except Exception as exc:
                print(f"[option-archive] {symbol}: cycle error: {type(exc).__name__}: {exc}")
        if args.once: break
        elapsed=time.time()-cycle_start
        time.sleep(max(1.0,args.interval-elapsed))


if __name__=="__main__": main()
