from __future__ import annotations
import argparse
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
UNIVERSE=["RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB"]
TIMEFRAMES={"5m":("5m",65,76),"15m":("15m",20,26),"1d":("1d",1,1)}


def inspect(path:Path, label:str, low:int, high:int)->dict:
    if not path.exists():
        return {"dataset":label,"status":"MISSING_FILE","rows":0,"start":None,"end":None,
                "duplicates":None,"bad_ohlc":None,"review_dates":None}
    df=pd.read_csv(path)
    required={"ts","open","high","low","close","volume"}
    if not required.issubset(df.columns):
        return {"dataset":label,"status":"INVALID_COLUMNS","rows":len(df),"start":None,"end":None,
                "duplicates":None,"bad_ohlc":None,"review_dates":None}
    df["ts"]=pd.to_datetime(df.ts,utc=True,errors="coerce")
    for col in ("open","high","low","close","volume"): df[col]=pd.to_numeric(df[col],errors="coerce")
    dup=int(df.ts.duplicated().sum())
    bad=int((df[["open","high","low","close"]].isna().any(axis=1)|
        (df.high<df[["open","close","low"]].max(axis=1))|
        (df.low>df[["open","close","high"]].min(axis=1))).sum())
    clean=df.dropna(subset=["ts","open","high","low","close","volume"]).sort_values("ts")
    local=clean.assign(session=clean.ts.dt.tz_convert("Asia/Kolkata").dt.date)
    counts=local.groupby("session").size()
    review=[str(d) for d,n in counts.items() if n<low or n>high] if label.endswith(("5m","15m")) else []
    status="PASS" if len(clean)>0 and dup==0 and bad==0 else "REVIEW"
    return {"dataset":label,"status":status,"rows":len(df),"start":str(clean.ts.min()) if len(clean) else None,
        "end":str(clean.ts.max()) if len(clean) else None,"duplicates":dup,"bad_ohlc":bad,
        "sessions":int(counts.size),"review_dates":len(review),"review_date_examples":";".join(review[:12])}


def main():
    p=argparse.ArgumentParser(description="Validate V2 historical OHLCV coverage; reports review dates, not assumed holidays")
    p.add_argument("--symbols",nargs="*",default=UNIVERSE); p.add_argument("--dir",default=str(ROOT/"data"/"v2"/"historical"))
    args=p.parse_args(); base=Path(args.dir); results=[]
    for symbol in args.symbols:
        for tf,(suffix,lo,hi) in TIMEFRAMES.items():
            results.append(inspect(base/f"{symbol.upper()}_{suffix}.csv",f"{symbol.upper()}_{tf}",lo,hi))
    out=pd.DataFrame(results); report=ROOT/"data"/"v2"/"research"; report.mkdir(parents=True,exist_ok=True)
    path=report/"history_validation.csv"; out.to_csv(path,index=False)
    print(out.to_string(index=False)); print(f"\nSaved: {path}")
    print("Review-date counts are anomaly flags only; exchange holidays and special sessions require a separate official calendar check.")

if __name__=="__main__": main()
