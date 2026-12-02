from __future__ import annotations
import pandas as pd
from .features import enrich_ohlcv
from .patterns import detect_patterns


def _pattern_map(df):
    out={}
    for e in detect_patterns(df):
        if e.status=="CONFIRMED" and e.confirmation_index is not None and e.direction!="CONTEXT":
            out.setdefault(e.confirmation_index,[]).append(e.to_dict())
    return out


def _news_score(events,timestamp):
    if events is None or events.empty or not {"published_at","verified","score"}.issubset(events.columns): return None
    x=events.copy()
    x["published_at"]=pd.to_datetime(x.published_at,utc=True,errors="coerce")
    t=pd.to_datetime(timestamp,utc=True,errors="coerce")
    verified=x.verified.astype(str).str.lower().isin(("true","1","yes"))
    x=x[(x.published_at<=t)&verified]
    vals=pd.to_numeric(x.score,errors="coerce").dropna()
    return float(vals.tail(20).mean()) if len(vals) else None


def run_backtest(bars:pd.DataFrame,model:str="A",*,bars_15m=None,bars_daily=None,news_events=None,
                 cost_bps_per_side:float=5.0,max_hold_bars:int=8):
    """Underlying-direction research proxy with next-bar fills. Never claims option P&L."""
    if model not in ("A","B","C","D"): raise ValueError("model must be A, B, C or D")
    x=enrich_ohlcv(bars)
    if len(x)<60: raise ValueError("At least 60 bars are required")
    if model in ("C","D") and bars_15m is None: raise ValueError("Model C/D requires 15-minute bars")
    if model in ("C","D") and bars_daily is None: raise ValueError("Model C/D requires daily bars")
    if model=="D" and news_events is None: raise ValueError("Model D requires verified news events")
    patterns=_pattern_map(x) if model in ("B","C","D") else {}
    if model in ("C","D"):
        if "ts" not in x or "ts" not in bars_15m or "ts" not in bars_daily: raise ValueError("C/D require timestamped 5m, 15m and daily bars")
        m15=enrich_ohlcv(bars_15m); m15["available_at"]=pd.to_datetime(m15.ts,utc=True)+pd.Timedelta(minutes=15)
        d1=enrich_ohlcv(bars_daily); d1["available_at"]=pd.to_datetime(d1.ts,utc=True)+pd.Timedelta(hours=15,minutes=30)
        x["available_at"]=pd.to_datetime(x.ts,utc=True)+pd.Timedelta(minutes=5)
        x=pd.merge_asof(x.sort_values("available_at"),m15[["available_at","close","ema20","ema50"]].rename(columns={"close":"m15_close","ema20":"m15_ema20","ema50":"m15_ema50"}).sort_values("available_at"),on="available_at",direction="backward")
        x=pd.merge_asof(x.sort_values("available_at"),d1[["available_at","close","ema20","ema50"]].rename(columns={"close":"d1_close","ema20":"d1_ema20","ema50":"d1_ema50"}).sort_values("available_at"),on="available_at",direction="backward")
    cost=float(cost_bps_per_side)/10000
    trades=[]; pos=0; entry=None; entry_at=None; entry_idx=None; entry_pattern=None
    for i in range(55,len(x)-1):
        row=x.iloc[i]; nxt=x.iloc[i+1]
        # Close positions at the final bar of each date; never carry overnight.
        if "ts" in x and pd.to_datetime(row.ts,utc=True).date()!=pd.to_datetime(nxt.ts,utc=True).date():
            if pos and entry is not None:
                px=float(row.close)*(1-cost if pos==1 else 1+cost)
                trades.append({"model":model,"side":"LONG" if pos==1 else "SHORT","entry_at":entry_at,"exit_at":str(row.ts),
                    "entry_underlying":entry,"exit_underlying":px,"points_after_costs":(px-entry)*pos,
                    "bars_held":i-int(entry_idx),"pattern":entry_pattern,"exit_reason":"SESSION_END"})
                pos=0; entry=None; entry_at=None; entry_idx=None; entry_pattern=None
            continue
        desired=0; candidate_pattern=None
        if model=="A":
            if row.close>row.ema9>row.ema21 and pd.notna(row.vwap) and row.close>row.vwap: desired=1
            elif row.close<row.ema9<row.ema21 and pd.notna(row.vwap) and row.close<row.vwap: desired=-1
        else:
            for ev in patterns.get(i,[]):
                side=1 if ev["direction"]=="BULLISH" else -1
                if model=="B": desired=side; candidate_pattern=ev["pattern"]; break
                trend15=(row.m15_close>row.m15_ema20>row.m15_ema50) if side==1 else (row.m15_close<row.m15_ema20<row.m15_ema50)
                trendd=(row.d1_close>row.d1_ema20>row.d1_ema50) if side==1 else (row.d1_close<row.d1_ema20<row.d1_ema50)
                location=(pd.notna(row.vwap) and row.close>row.vwap) if side==1 else (pd.notna(row.vwap) and row.close<row.vwap)
                vol=pd.notna(row.relative_volume) and row.relative_volume>=1.0
                news=_news_score(news_events,pd.to_datetime(row.ts,utc=True)+pd.Timedelta(minutes=5)) if model=="D" else 0
                if trend15 and trendd and location and vol and (model=="C" or (news is not None and news*side>=.15)):
                    desired=side; candidate_pattern=ev["pattern"]; break
        fill=float(nxt.open)
        if pos==0 and desired:
            pos=desired; entry=fill*(1+cost if pos==1 else 1-cost); entry_at=str(nxt.ts); entry_idx=i+1; entry_pattern=candidate_pattern
        elif pos:
            held=i-int(entry_idx)+1
            if desired==-pos or held>=max_hold_bars:
                px=fill*(1-cost if pos==1 else 1+cost)
                trades.append({"model":model,"side":"LONG" if pos==1 else "SHORT","entry_at":entry_at,"exit_at":str(nxt.ts),
                    "entry_underlying":entry,"exit_underlying":px,"points_after_costs":(px-entry)*pos,
                    "bars_held":held,"pattern":entry_pattern,"exit_reason":"REVERSAL" if desired==-pos else "TIME_STOP"})
                pos=0; entry=None; entry_at=None; entry_idx=None; entry_pattern=None
    if pos and entry is not None:
        last=x.iloc[-1]; px=float(last.close)*(1-cost if pos==1 else 1+cost)
        trades.append({"model":model,"side":"LONG" if pos==1 else "SHORT","entry_at":entry_at,"exit_at":str(last.ts),
            "entry_underlying":entry,"exit_underlying":px,"points_after_costs":(px-entry)*pos,
            "bars_held":len(x)-1-int(entry_idx),"pattern":entry_pattern,"exit_reason":"DATA_END"})
    out=pd.DataFrame(trades)
    if out.empty:
        return out,{"model":model,"trades":0,"win_rate_pct":0.0,"net_points":0.0,"expectancy_points":None,
                    "profit_factor":None,"max_drawdown_points":0.0,"label":"Underlying-direction proxy only; not options P&L."}
    pnl=pd.to_numeric(out.points_after_costs); wins=pnl[pnl>0]; losses=pnl[pnl<0]; eq=pnl.cumsum()
    dd=eq-eq.cummax().clip(lower=0)
    pf=float(wins.sum()/abs(losses.sum())) if len(losses) and losses.sum()!=0 else None
    return out,{"model":model,"trades":int(len(out)),"win_rate_pct":round(float((pnl>0).mean()*100),2),
        "net_points":round(float(pnl.sum()),4),"expectancy_points":round(float(pnl.mean()),4),
        "profit_factor":round(pf,4) if pf is not None else None,"max_drawdown_points":round(float(dd.min()),4),
        "label":"Underlying-direction proxy only; not options P&L."}
