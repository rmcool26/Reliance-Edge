from __future__ import annotations
import argparse, calendar, time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.config import load_settings
from app.upstox import UpstoxClient
from app.storage import Store

p=argparse.ArgumentParser(description="Download RELIANCE underlying 5-minute candles to local archive (not option premiums).")
p.add_argument("--days",type=int,default=365,help="Number of calendar days to request; default 365")
args=p.parse_args()
cfg=load_settings(); api=UpstoxClient(cfg["token"]); store=Store(cfg["db_path_abs"])
end=datetime.now(ZoneInfo("Asia/Kolkata")).date(); start=end-timedelta(days=max(7,args.days))
month_start=date(start.year,start.month,1)
windows=[]
while month_start<=end:
    last_day=calendar.monthrange(month_start.year,month_start.month)[1]
    month_end=date(month_start.year,month_start.month,last_day)
    a=max(start,month_start); b=min(end,month_end)
    if a<=b: windows.append((a,b))
    if month_start.month==12: month_start=date(month_start.year+1,1,1)
    else: month_start=date(month_start.year,month_start.month+1,1)
key=cfg["app"]["underlying_key"]
count=0
for a,b in windows:
    rows=api.candles_range(key,a,b,5)
    store.save_market_bars(key,rows)
    count+=len(rows)
    print(f"{a} to {b}: saved {len(rows)} candles")
    time.sleep(0.15)
print(f"Done. {count} rows downloaded; stored in {cfg['app']['db_path']}.")
print("This is underlying data only. It does not reproduce historical CE/PE premiums or option fills.")
