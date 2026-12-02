from __future__ import annotations
import argparse, hashlib, json, sys, uuid
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from v2.backtest import run_backtest
from v2.storage import ResearchStore

def main():
    p=argparse.ArgumentParser(description="Run V2 underlying research; this is not options P&L")
    p.add_argument("--symbol",required=True); p.add_argument("--csv",required=True)
    p.add_argument("--model",choices=["A","B","C","D","ALL"],default="ALL")
    p.add_argument("--bars-15m",default=None); p.add_argument("--bars-daily",default=None)
    p.add_argument("--news-csv",default=None)
    p.add_argument("--cost-bps-per-side",type=float,default=5.0); args=p.parse_args()
    bars_path=Path(args.csv); bars=pd.read_csv(bars_path)
    p15=Path(args.bars_15m) if args.bars_15m else ROOT/"data"/"v2"/"historical"/f"{args.symbol.upper()}_15m.csv"
    pd1=Path(args.bars_daily) if args.bars_daily else ROOT/"data"/"v2"/"historical"/f"{args.symbol.upper()}_1d.csv"
    bars15=pd.read_csv(p15) if p15.exists() else None
    daily=pd.read_csv(pd1) if pd1.exists() else None
    news=pd.read_csv(args.news_csv) if args.news_csv else None
    cfg=ROOT/"config"/"v2_research.yaml"; cfg_hash=hashlib.sha256(cfg.read_bytes()).hexdigest()
    dataset=bars_path.read_bytes()+(p15.read_bytes() if p15.exists() else b"")+(pd1.read_bytes() if pd1.exists() else b"")+(Path(args.news_csv).read_bytes() if args.news_csv else b"")
    data_hash=hashlib.sha256(dataset).hexdigest()
    store=ResearchStore(str(ROOT/"data"/"v2"/"research.db"))
    models=list("ABCD") if args.model=="ALL" else [args.model]
    for model in models:
        if model in ("C","D") and (bars15 is None or daily is None):
            print(f"[skip] Model {model}: requires matching 15m and daily CSV files"); continue
        if model=="D" and news is None:
            print("[skip] Model D requires --news-csv with published_at, score, verified"); continue
        trades,metrics=run_backtest(bars,model,bars_15m=bars15,bars_daily=daily,news_events=news,cost_bps_per_side=args.cost_bps_per_side)
        run_id=str(uuid.uuid4())
        store.save_backtest(run_id,args.symbol,model,metrics,trades.to_dict("records"),cfg_hash,data_hash,
            str(bars.ts.iloc[0]) if "ts" in bars else None,str(bars.ts.iloc[-1]) if "ts" in bars else None)
        out=ROOT/"data"/"v2"/"research"; out.mkdir(parents=True,exist_ok=True)
        trades.to_csv(out/f"{args.symbol.upper()}_model_{model}_{run_id[:8]}_trades.csv",index=False)
        print(json.dumps({"run_id":run_id,"symbol":args.symbol.upper(),**metrics},indent=2))
if __name__=="__main__": main()
