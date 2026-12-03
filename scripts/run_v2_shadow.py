from __future__ import annotations
import argparse, json, sys, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
IST=ZoneInfo("Asia/Kolkata")


def main():
    p=argparse.ArgumentParser(description="V2 live-signal scanner; 15m analysis plus 5m entry confirmation; paper only, no broker orders")
    p.add_argument("--once",action="store_true",help="Run one scan")
    p.add_argument("--interval",type=int,default=30,help="Loop interval seconds, minimum 30")
    args=p.parse_args()
    if args.interval<30:
        raise SystemExit("Use --interval >= 30 seconds.")
    from v2.live_shadow import run_shadow_scan
    while True:
        now=datetime.now(IST)
        report=run_shadow_scan(now=now)
        print(json.dumps(report,indent=2,default=str))
        if args.once or report["market_state"] not in ("OPEN", "OPENING_WAIT", "FEED_NOT_READY"):
            break
        time.sleep(args.interval)

if __name__=="__main__": main()
