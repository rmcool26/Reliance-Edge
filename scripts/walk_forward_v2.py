from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
IST=ZoneInfo("Asia/Kolkata")
UNIVERSE=("RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB")


def _date_mask(series,start,end):
    local=pd.to_datetime(series,utc=True,errors="coerce").dt.tz_convert(IST).dt.date
    start_d=pd.Timestamp(start).date()
    end_d=pd.Timestamp(end).date()
    return (local>=start_d)&(local<=end_d)


def _metrics(trades:pd.DataFrame,model:str,symbol:str,period:str,start:str,end:str)->dict:
    if trades.empty:
        return {"symbol":symbol,"model":model,"period":period,"start":start,"end":end,
                "trades":0,"win_rate_pct":0.0,"net_points":0.0,"expectancy_points":None,
                "profit_factor":None,"max_drawdown_points":0.0,
                "status":"NO_TRADES","label":"UNDERLYING_DIRECTION_PROXY_ONLY"}
    pnl=pd.to_numeric(trades["points_after_costs"],errors="coerce").dropna()
    wins=pnl[pnl>0]; losses=pnl[pnl<0]
    equity=pnl.cumsum()
    drawdown=equity-equity.cummax().clip(lower=0)
    pf=float(wins.sum()/abs(losses.sum())) if len(losses) and losses.sum()!=0 else (float("inf") if len(wins) else None)
    return {"symbol":symbol,"model":model,"period":period,"start":start,"end":end,
        "trades":int(len(pnl)),"win_rate_pct":round(float((pnl>0).mean()*100),2),
        "net_points":round(float(pnl.sum()),4),"expectancy_points":round(float(pnl.mean()),4),
        "profit_factor":round(pf,4) if pf is not None and pd.notna(pf) and pf!=float("inf") else ("INF" if pf==float("inf") else None),
        "max_drawdown_points":round(float(drawdown.min()),4),
        "average_bars_held":round(float(pd.to_numeric(trades["bars_held"],errors="coerce").mean()),2),
        "status":"MEASURED_NOT_APPROVED","label":"UNDERLYING_DIRECTION_PROXY_ONLY"}


def main():
    p=argparse.ArgumentParser(description="V2 chronological train/validation/locked-test comparison; underlying proxy only")
    p.add_argument("--symbols",nargs="*",default=list(UNIVERSE))
    p.add_argument("--models",default="ABCD")
    p.add_argument("--data-dir",default=str(ROOT/"data"/"v2"/"prepared"))
    p.add_argument("--news-csv",default=None)
    p.add_argument("--cost-bps-per-side",type=float,default=None)
    args=p.parse_args()

    config_path=ROOT/"config"/"v2_research.yaml"
    cfg=yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    periods=cfg.get("backtest",{})
    cost_bps_per_side=float(args.cost_bps_per_side if args.cost_bps_per_side is not None
                            else periods.get("cost_bps_per_side",5.0))
    windows=[
        ("TRAIN",*periods.get("train_period",["2022-01-01","2024-12-31"])),
        ("VALIDATION",*periods.get("validation_period",["2025-01-01","2025-12-31"])),
        ("LOCKED_TEST",*periods.get("locked_test_period",["2026-01-01","2026-11-30"])),
    ]
    data_dir=Path(args.data_dir)
    news=pd.read_csv(args.news_csv) if args.news_csv else None
    from v2.backtest import run_backtest
    models=list(args.models.upper())
    rows=[]; trade_files=[]; missing=[]
    for symbol in [x.upper() for x in args.symbols]:
        p5=data_dir/f"{symbol}_5m.csv"
        p15=data_dir/f"{symbol}_15m.csv"
        pd1=data_dir/f"{symbol}_1d.csv"
        if not all(x.exists() for x in (p5,p15,pd1)):
            missing.append({"symbol":symbol,"missing":[str(x) for x in (p5,p15,pd1) if not x.exists()]})
            continue
        five=pd.read_csv(p5); fifteen=pd.read_csv(p15); daily=pd.read_csv(pd1)
        full_hash=hashlib.sha256(p5.read_bytes()+p15.read_bytes()+pd1.read_bytes()+(Path(args.news_csv).read_bytes() if args.news_csv else b"")).hexdigest()
        for model in models:
            if model not in "ABCD": raise ValueError(f"Unknown model {model}")
            if model=="D" and news is None:
                for period,start,end in windows:
                    rows.append({"symbol":symbol,"model":model,"period":period,"start":start,"end":end,
                        "trades":0,"status":"SKIPPED_NO_VERIFIED_NEWS_DATA",
                        "label":"UNDERLYING_DIRECTION_PROXY_ONLY"})
                continue
            trades,all_metrics=run_backtest(five,model,bars_15m=fifteen,bars_daily=daily,
                news_events=news,cost_bps_per_side=cost_bps_per_side)
            if trades.empty:
                for period,start,end in windows:
                    rows.append(_metrics(trades,model,symbol,period,start,end))
                continue
            entries=pd.to_datetime(trades["entry_at"],utc=True,errors="coerce")
            for period,start,end in windows:
                mask=_date_mask(entries,start,end)
                part=trades.loc[mask].copy().reset_index(drop=True)
                metrics=_metrics(part,model,symbol,period,start,end)
                metrics["dataset_sha256"]=full_hash
                metrics["config_sha256"]=hashlib.sha256(config_path.read_bytes()).hexdigest()
                rows.append(metrics)
                if not part.empty:
                    part["symbol"]=symbol; part["period"]=period; part["dataset_sha256"]=full_hash
                    trade_files.append(part)
    outdir=ROOT/"data"/"v2"/"research"; outdir.mkdir(parents=True,exist_ok=True)
    report={"generated_at":datetime.now(IST).isoformat(),"mode":"RESEARCH_ONLY",
        "label":"UNDERLYING_DIRECTION_PROXY_ONLY — these results are not options P&L and do not approve trading.",
        "periods":[{"period":p,"start":a,"end":b} for p,a,b in windows],
        "cost_bps_per_side":cost_bps_per_side,
        "minimum_aggregate_oos_trades":int(periods.get("minimum_aggregate_oos_trades",100)),
        "preferred_minimum_pattern_occurrences":int(periods.get("preferred_minimum_pattern_occurrences",30)),
        "missing_datasets":missing,"results":rows}
    path=outdir/"walk_forward_v2.json"
    path.write_text(json.dumps(report,indent=2,default=str),encoding="utf-8")
    pd.DataFrame(rows).to_csv(outdir/"walk_forward_v2_summary.csv",index=False)
    if trade_files:
        pd.concat(trade_files,ignore_index=True).to_csv(outdir/"walk_forward_v2_trades.csv",index=False)
    print(json.dumps({"report":str(path),"summary_csv":str(outdir/"walk_forward_v2_summary.csv"),
        "trade_rows":sum(len(x) for x in trade_files),"missing_datasets":missing,
        "results":rows},indent=2,default=str))
    print("\nRELEASE STATUS: NOT APPROVED. Locked-test metrics are diagnostic and must not be used to tune parameters.")

if __name__=="__main__":
    main()
