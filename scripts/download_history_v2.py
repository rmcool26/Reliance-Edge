from __future__ import annotations
import argparse, calendar, hashlib, sys, time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def month_chunks(start:date,end:date):
    cursor=start
    while cursor<=end:
        last=calendar.monthrange(cursor.year,cursor.month)[1]
        chunk_end=min(end,date(cursor.year,cursor.month,last))
        yield cursor,chunk_end
        cursor=chunk_end+timedelta(days=1)

def main():
    p=argparse.ArgumentParser(description="Download V2 OHLCV via existing Upstox read-only client")
    p.add_argument("--start",default="2022-01-01"); p.add_argument("--end",default=date.today().isoformat())
    p.add_argument("--symbols",nargs="*",default=None); p.add_argument("--intervals",nargs="*",default=["5","15","1d"])
    p.add_argument("--pause",type=float,default=.25); args=p.parse_args()
    start,end=date.fromisoformat(args.start),date.fromisoformat(args.end)
    if start>end: raise SystemExit("--start must be <= --end")
    from app.config import load_settings
    from app.upstox import UpstoxClient
    cfg=load_settings(); api=UpstoxClient(cfg["token"])
    wanted={x.upper() for x in args.symbols} if args.symbols else None
    out_dir=ROOT/"data"/"v2"/"historical"; out_dir.mkdir(parents=True,exist_ok=True)
    for item in cfg.get("universe",[]):
        symbol=str(item.get("symbol","")).upper()
        if wanted and symbol not in wanted: continue
        found=api.search_instrument(symbol,exchanges="NSE",segments="EQ",records=30)
        equity=next((r for r in found if str(r.get("trading_symbol","")).upper()==symbol and str(r.get("segment","")).upper()=="NSE_EQ"),None)
        if not equity:
            print(f"[skip] {symbol}: exact NSE equity mapping unavailable"); continue
        for interval in args.intervals:
            parts=[]
            if interval=="1d":
                key=quote(equity["instrument_key"],safe="")
                try:
                    payload=api.get(f"/v3/historical-candle/{key}/days/1/{end.isoformat()}/{start.isoformat()}")
                    parts.extend((payload.get("data") or {}).get("candles") or [])
                    print(f"[{symbol} 1d] {start}..{end}: {len(parts)} bars")
                except Exception as exc: print(f"[warning] {symbol} 1d: {type(exc).__name__}: {exc}")
                time.sleep(max(0,args.pause))
            else:
                minutes=int(interval)
                for a,b in month_chunks(start,end):
                    try:
                        rows=api.candles_range(equity["instrument_key"],a,b,interval=minutes)
                        parts.extend(rows); print(f"[{symbol} {interval}m] {a}..{b}: {len(rows)} bars")
                    except Exception as exc: print(f"[warning] {symbol} {interval}m {a}..{b}: {type(exc).__name__}: {exc}")
                    time.sleep(max(0,args.pause))
            if not parts: continue
            frame=pd.DataFrame(parts,columns=["ts","open","high","low","close","volume","oi"][:len(parts[0])])
            frame["ts"]=pd.to_datetime(frame.ts,utc=True,errors="coerce")
            frame=frame.dropna(subset=["ts"]).drop_duplicates("ts").sort_values("ts")
            path=out_dir/(f"{symbol}_1d.csv" if interval=="1d" else f"{symbol}_{interval}m.csv")
            frame.to_csv(path,index=False)
            print(f"[saved] {path} | bars={len(frame)} | sha256={hashlib.sha256(path.read_bytes()).hexdigest()}")

if __name__=="__main__": main()
