from __future__ import annotations
import pandas as pd


def enrich_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    required={"open","high","low","close","volume"}
    missing=required-set(df.columns)
    if missing: raise ValueError(f"Missing columns: {sorted(missing)}")
    x=df.copy()
    if "ts" in x: x=x.sort_values("ts")
    x=x.reset_index(drop=True)
    for col in required: x[col]=pd.to_numeric(x[col],errors="coerce")
    x=x.dropna(subset=["open","high","low","close","volume"]).reset_index(drop=True)
    malformed=(x.high < x[["open","close","low"]].max(axis=1)) | (x.low > x[["open","close","high"]].min(axis=1))
    if bool(malformed.any()):
        examples=x.loc[malformed, [c for c in ("ts","open","high","low","close") if c in x.columns]].head(5).to_dict("records")
        raise ValueError(f"Malformed OHLC bars detected ({int(malformed.sum())}); quarantine affected session(s) before research. Examples: {examples}")
    x["ema9"]=x.close.ewm(span=9,adjust=False).mean()
    x["ema21"]=x.close.ewm(span=21,adjust=False).mean()
    x["ema20"]=x.close.ewm(span=20,adjust=False).mean()
    x["ema50"]=x.close.ewm(span=50,adjust=False).mean()
    delta=x.close.diff()
    gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rs=gain/loss.replace(0,float("nan"))
    x["rsi14"]=100-(100/(1+rs))
    prev=x.close.shift(1)
    tr=pd.concat([(x.high-x.low),(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr14"]=tr.rolling(14,min_periods=14).mean()
    typical=(x.high+x.low+x.close)/3
    if "ts" in x:
        session=pd.to_datetime(x.ts,utc=True,errors="coerce").dt.tz_convert("Asia/Kolkata").dt.date
        pv=typical*x.volume
        x["vwap"]=pv.groupby(session).cumsum()/x.volume.groupby(session).cumsum().replace(0,float("nan"))
    else: x["vwap"]=float("nan")
    x["volume_sma20"]=x.volume.rolling(20,min_periods=20).mean()
    x["relative_volume"]=x.volume/x.volume_sma20.replace(0,float("nan"))
    return x


def align_timeframes(bars_5m: pd.DataFrame,bars_15m: pd.DataFrame,bars_1d: pd.DataFrame) -> pd.DataFrame:
    """As-of join only completed higher-timeframe bars to completed 5m observations."""
    def prep(df,prefix,interval):
        x=enrich_ohlcv(df)
        if "ts" not in x: raise ValueError("All timeframes must include ts")
        x["ts"]=pd.to_datetime(x.ts,utc=True,errors="raise")
        x["available_at"]=x.ts+pd.Timedelta(minutes=interval)
        keep=["available_at","close","ema20","ema50","rsi14","atr14","vwap"]
        return x[keep].rename(columns={c:f"{prefix}_{c}" for c in keep if c!="available_at"})
    base=enrich_ohlcv(bars_5m)
    if "ts" not in base: raise ValueError("5m bars must include ts")
    base["ts"]=pd.to_datetime(base.ts,utc=True,errors="raise")
    base["available_at"]=base.ts+pd.Timedelta(minutes=5)
    base=base.sort_values("available_at")
    m15=prep(bars_15m,"m15",15).sort_values("available_at")
    daily=prep(bars_1d,"d1",15*60+30).sort_values("available_at")
    out=pd.merge_asof(base,m15,on="available_at",direction="backward",allow_exact_matches=True)
    return pd.merge_asof(out,daily,on="available_at",direction="backward",allow_exact_matches=True)
