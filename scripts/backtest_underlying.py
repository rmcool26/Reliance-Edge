from __future__ import annotations
from pathlib import Path
import sys
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.config import load_settings
from app.storage import Store

cfg=load_settings(); store=Store(cfg["db_path_abs"])
rows=store.load_bars(cfg["app"]["underlying_key"])
if len(rows)<100:
    raise SystemExit("Need at least 100 archived 5-minute candles. Run download_history.py first.")
df=pd.DataFrame(rows)
df["ts"]=pd.to_datetime(df.ts,utc=True).dt.tz_convert("Asia/Kolkata")
for c in ("open","high","low","close","volume"): df[c]=pd.to_numeric(df[c],errors="coerce")
df=df.dropna(subset=["open","high","low","close"]).sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
df["ema9"]=df.close.ewm(span=9,adjust=False).mean()
df["ema21"]=df.close.ewm(span=21,adjust=False).mean()
typ=(df.high+df.low+df.close)/3
pv=typ*df.volume.fillna(0)
day=df.ts.dt.date
df["vwap"]=pv.groupby(day).cumsum()/df.volume.fillna(0).groupby(day).cumsum().replace(0,float("nan"))
# Signal on bar close; fill proxy at the next bar open to prevent same-bar lookahead.
trades=[]; pos=0; entry=None; entry_ts=None; held=0; max_hold=8
for i in range(25,len(df)-1):
    r=df.iloc[i]
    bull=bool(r.close>r.ema9>r.ema21 and pd.notna(r.vwap) and r.close>r.vwap)
    bear=bool(r.close<r.ema9<r.ema21 and pd.notna(r.vwap) and r.close<r.vwap)
    desired=1 if bull else -1 if bear else 0
    next_open=float(df.iloc[i+1].open)
    next_ts=str(df.iloc[i+1].ts)
    if pos==0 and desired!=0:
        pos=desired; entry=next_open; entry_ts=next_ts; held=0
    elif pos!=0:
        held+=1
        if desired!=pos or held>=max_hold:
            pnl=(next_open-entry)*pos
            trades.append({"entry_at":entry_ts,"exit_at":next_ts,"side":"LONG" if pos==1 else "SHORT",
                           "entry_underlying":entry,"exit_underlying":next_open,"points":pnl,"bars_held":held})
            pos=0; entry=None; entry_ts=None; held=0
if pos and len(df)>0:
    exitp=float(df.iloc[-1].close); pnl=(exitp-entry)*pos
    trades.append({"entry_at":entry_ts,"exit_at":str(df.iloc[-1].ts),"side":"LONG" if pos==1 else "SHORT",
                   "entry_underlying":entry,"exit_underlying":exitp,"points":pnl,"bars_held":held})
if not trades:
    raise SystemExit("No trades generated. Try downloading a longer period.")
out=pd.DataFrame(trades); outpath=ROOT/"data"/"underlying_directional_backtest.csv"; out.to_csv(outpath,index=False)
wins=out[out.points>0]; losses=out[out.points<0]
profit_factor=(wins.points.sum()/abs(losses.points.sum())) if len(losses) and losses.points.sum()!=0 else None
print("UNDERLYING DIRECTIONAL PROXY — NOT AN OPTIONS BACKTEST")
print(f"Bars: {len(df)} | Trades: {len(out)} | Win rate: {len(wins)/len(out)*100:.1f}%")
print(f"Net underlying points: {out.points.sum():.2f} | Avg points/trade: {out.points.mean():.2f} | Profit factor: {profit_factor}")
print(f"Trade log: {outpath}")
print("No brokerage, taxes, slippage, options premium, IV or theta is included.")
