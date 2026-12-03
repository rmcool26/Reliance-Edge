from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
IST=ZoneInfo("Asia/Kolkata")


def _dt(value):
    t=pd.to_datetime(value,utc=True,errors="coerce")
    return None if pd.isna(t) else t


def _load_candidates(con):
    rows=con.execute("""SELECT id,signal_at,payload FROM research_signals
        WHERE model='V2_HYBRID_SHADOW' ORDER BY signal_at,id""").fetchall()
    candidates={}
    for row in rows:
        try: payload=json.loads(row["payload"])
        except Exception: continue
        pattern=payload.get("pattern") or {}
        option=payload.get("option") or {}
        if not pattern or not option.get("instrument_key") or not option.get("live_feed_fresh"):
            continue
        if payload.get("decision")!="SETUP WATCH — NOT TRADE READY":
            continue
        key=(payload.get("symbol"),pattern.get("pattern_time"),option.get("instrument_key"))
        # Keep the earliest report for each confirmed pattern/selected contract.
        if key not in candidates:
            candidates[key]={"signal_id":row["id"],"signal_at":row["signal_at"],"payload":payload}
    return list(candidates.values())


def _simulate(candidate,quotes,stop_pct,target_pct,max_hold_minutes,force_exit,all_in_cost_bps,max_spread_pct=0.025,delta_min=0.35,delta_max=0.65,min_volume=100,min_oi=1000,exit_quote_max_age_seconds=5):
    payload=candidate["payload"]; option=payload["option"]; symbol=payload["symbol"]
    key=option["instrument_key"]; lot=int(option.get("lot_size") or 0)
    if lot<=0: return {"status":"UNRESOLVED","reason":"Missing contract lot size."}
    signal_time=_dt(candidate["signal_at"])
    if signal_time is None: return {"status":"UNRESOLVED","reason":"Invalid signal timestamp."}
    q=quotes[quotes.instrument_key.astype(str)==str(key)].copy()
    if q.empty: return {"status":"UNRESOLVED","reason":"No V3 option ticks for selected contract."}
    q["observed_at"]=_pdtime(q["observed_at"])
    for c in ("bid","ask","bid_qty","ask_qty","volume","oi","delta"):
        q[c]=pd.to_numeric(q[c],errors="coerce")
    q=q.dropna(subset=["observed_at"]).sort_values("observed_at")
    # Do not use the tick embedded in the alert itself: require an observed quote after scan time.
    entries=q[(q.observed_at>=signal_time)&(q.observed_at<=signal_time+pd.Timedelta(seconds=10))]
    entries=entries[(entries.bid>0)&(entries.ask>entries.bid)&(entries.ask_qty>=lot)&(entries.bid_qty>=lot)]
    entries=entries[((entries.ask-entries.bid)/entries.ask)<=max_spread_pct]
    entries=entries[(entries.delta.abs()>=delta_min)&(entries.delta.abs()<=delta_max)]
    entries=entries[(entries.volume>=min_volume)&(entries.oi>=min_oi)]
    if entries.empty:
        return {"status":"UNRESOLVED","reason":"No fresh V3 two-sided one-lot ask within 10 seconds after the alert."}
    entry=entries.iloc[0]; entry_time=entry.observed_at
    local_entry=entry_time.tz_convert(IST)
    force_time=pd.Timestamp(datetime.combine(local_entry.date(),force_exit,tzinfo=IST)).tz_convert("UTC")
    time_exit=entry_time+pd.Timedelta(minutes=max_hold_minutes)
    exit_deadline=min(force_time,time_exit)
    exits=q[(q.observed_at>entry_time)&(q.observed_at<=exit_deadline)]
    exits=exits[(exits.bid>0)&(exits.bid_qty>=lot)]
    stop_price=float(entry.ask)*(1-float(stop_pct))
    target_price=float(entry.ask)*(1+float(target_pct))
    chosen=None; reason=None
    for _,tick in exits.iterrows():
        bid=float(tick.bid)
        if bid<=stop_price:
            chosen=tick; reason="STOP"
            break
        if bid>=target_price:
            chosen=tick; reason="TARGET"
            break
    if chosen is None and not exits.empty:
        last_quote=exits.iloc[-1]
        quote_gap_seconds=(exit_deadline-last_quote.observed_at).total_seconds()
        if quote_gap_seconds>exit_quote_max_age_seconds:
            return {"status":"UNRESOLVED","symbol":symbol,"instrument_key":key,
                "entry_at":entry_time.isoformat(),"entry_ask":float(entry.ask),
                "exit_at":None,"exit_bid":None,"quantity":lot,
                "reason":f"Last valid exit bid is stale by {quote_gap_seconds:.1f}s at the time/session exit; P&L not fabricated."}
        chosen=last_quote
        reason="FORCE_EXIT" if force_time<=time_exit else "TIME_STOP"
    if chosen is None:
        return {"status":"UNRESOLVED","symbol":symbol,"instrument_key":key,"entry_at":entry_time.isoformat(),
            "entry_ask":float(entry.ask),"exit_at":None,"exit_bid":None,"quantity":lot,
            "reason":"No valid exit bid with one-lot bid depth before time/session exit; P&L not fabricated."}
    entry_ask=float(entry.ask); exit_bid=float(chosen.bid)
    gross=(exit_bid-entry_ask)*lot
    turnover=(entry_ask+exit_bid)*lot
    costs=turnover*float(all_in_cost_bps)/10000
    net=gross-costs
    return {"status":"CLOSED","symbol":symbol,"instrument_key":key,"trading_symbol":option.get("trading_symbol"),
        "expiry":option.get("expiry"),"strike":option.get("strike"),"option_type":option.get("option_type"),
        "entry_at":entry_time.isoformat(),"exit_at":chosen.observed_at.isoformat(),
        "entry_ask":entry_ask,"exit_bid":exit_bid,"quantity":lot,
        "premium_outlay_inr":round(entry_ask*lot,2),"gross_pnl_inr":round(gross,2),
        "estimated_costs_inr":round(costs,2),"net_pnl_inr":round(net,2),
        "exit_reason":reason,"stop_pct":stop_pct,"target_pct":target_pct,
        "all_in_cost_bps_per_side_assumption":all_in_cost_bps,
        "cost_note":"Estimated turnover-bps friction only; confirm broker, exchange, STT, GST, stamp and other statutory charges separately."}


def _pdtime(series):
    return pd.to_datetime(series,utc=True,errors="coerce")


def _summary(trades,stop,target):
    closed=[x for x in trades if x.get("status")=="CLOSED"]
    unresolved=len(trades)-len(closed)
    pnl=pd.Series([x["net_pnl_inr"] for x in closed],dtype=float)
    wins=pnl[pnl>0]; losses=pnl[pnl<0]
    pf=float(wins.sum()/abs(losses.sum())) if len(losses) and losses.sum()!=0 else None
    return {"stop_pct":stop,"target_pct":target,"signals_considered":len(trades),
        "closed_trades":len(closed),"unresolved":unresolved,
        "win_rate_pct":round(float((pnl>0).mean()*100),2) if len(pnl) else None,
        "net_pnl_inr":round(float(pnl.sum()),2) if len(pnl) else None,
        "expectancy_inr":round(float(pnl.mean()),2) if len(pnl) else None,
        "profit_factor":round(pf,3) if pf is not None else None,
        "status":"RESEARCH_ONLY_NOT_APPROVED"}


def main():
    parser=argparse.ArgumentParser(description="V2 actual option-feed premium stop/target replay; no broker orders")
    parser.add_argument("--cost-bps-per-side",type=float,required=True,
        help="Your conservative all-in turnover bps per side. This remains an estimate until statutory charges are modeled.")
    parser.add_argument("--max-hold-minutes",type=int,default=60)
    parser.add_argument("--stops",default="0.15,0.20,0.25")
    parser.add_argument("--targets",default="0.20,0.30,0.40")
    parser.add_argument("--min-signals",type=int,default=30)
    parser.add_argument("--max-spread-pct",type=float,default=0.025)
    parser.add_argument("--delta-min",type=float,default=0.35)
    parser.add_argument("--delta-max",type=float,default=0.65)
    parser.add_argument("--min-volume",type=int,default=100)
    parser.add_argument("--min-oi",type=int,default=1000)
    parser.add_argument("--exit-quote-max-age-seconds",type=float,default=5.0,
        help="Maximum quote age allowed for time/forced exit; older last bids remain unresolved.")
    args=parser.parse_args()
    db=ROOT/"data"/"v2"/"research.db"
    if not db.exists(): raise SystemExit("V2 research.db not found.")
    stops=[float(x) for x in args.stops.split(",")]
    targets=[float(x) for x in args.targets.split(",")]
    force_exit=time(15,20)
    with sqlite3.connect(db) as con:
        con.row_factory=sqlite3.Row
        candidates=_load_candidates(con)
        quotes=pd.read_sql_query("""SELECT observed_at,instrument_key,bid,ask,bid_qty,ask_qty,
            volume,oi,delta,source,quote_timestamp_basis,session_status,bid_ask_status
            FROM forward_option_quotes
            WHERE source='upstox_market_data_feed_v3'
              AND quote_timestamp_basis='UPSTOX_V3_CURRENTTS'
              AND session_status='REGULAR_SESSION'
              AND bid_ask_status='TWO_SIDED_VALID'
            ORDER BY observed_at""",con)
    if quotes.empty:
        raise SystemExit("No regular-session V3 option quotes yet. Old pre-market REST archive is intentionally excluded.")
    results=[]; detail=[]
    for stop in stops:
        for target in targets:
            cohort=[]
            for candidate in candidates:
                trade=_simulate(candidate,quotes,stop,target,args.max_hold_minutes,force_exit,args.cost_bps_per_side,
                    args.max_spread_pct,args.delta_min,args.delta_max,args.min_volume,args.min_oi,
                    args.exit_quote_max_age_seconds)
                if trade.get("status")!="UNRESOLVED":
                    trade.update({"signal_id":candidate["signal_id"],"symbol":candidate["payload"].get("symbol")})
                else:
                    trade.update({"signal_id":candidate["signal_id"],"symbol":candidate["payload"].get("symbol")})
                cohort.append(trade); detail.append(trade)
            results.append(_summary(cohort,stop,target))
    out=ROOT/"data"/"v2"/"research"; out.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(results).to_csv(out/"option_premium_exit_grid_summary.csv",index=False)
    pd.DataFrame(detail).to_csv(out/"option_premium_exit_grid_trades.csv",index=False)
    report={"generated_at":datetime.now(IST).isoformat(),"mode":"RESEARCH_ONLY",
        "source":"Upstox V3 exchange-timestamped regular-session option quotes only",
        "historical_preopen_rows_excluded":True,"candidate_signals":len(candidates),
        "quotes_rows":len(quotes),"stops":stops,"targets":targets,"max_hold_minutes":args.max_hold_minutes,
        "force_exit_ist":"15:20","all_in_cost_bps_per_side_assumption":args.cost_bps_per_side,
        "exit_quote_max_age_seconds":args.exit_quote_max_age_seconds,
        "entry_filters":{"max_spread_pct":args.max_spread_pct,"delta_min":args.delta_min,
            "delta_max":args.delta_max,"min_volume":args.min_volume,"min_oi":args.min_oi,
            "minimum_bid_qty_lots":1,"minimum_ask_qty_lots":1},
        "minimum_signal_count_for_review":args.min_signals,
        "release_status":"NOT APPROVED — minimum sample size, out-of-sample selection, complete statutory charge model and prospective paper validation still required.",
        "results":results}
    (out/"option_premium_exit_grid.json").write_text(json.dumps(report,indent=2,default=str),encoding="utf-8")
    print(json.dumps(report,indent=2,default=str))


if __name__=="__main__":
    main()
