from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
UNIVERSE=["RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB"]
INTRADAY=("5m","15m")


def bad_ohlc_mask(df:pd.DataFrame)->pd.Series:
    cols=["open","high","low","close"]
    x=df.copy()
    for c in cols: x[c]=pd.to_numeric(x[c],errors="coerce")
    return (x[cols].isna().any(axis=1) |
        (x.high<x[["open","close","low"]].max(axis=1)) |
        (x.low>x[["open","close","high"]].min(axis=1)))


def main():
    p=argparse.ArgumentParser(description="Create research-only prepared CSVs by excluding whole sessions containing malformed intraday OHLC bars")
    p.add_argument("--symbols",nargs="*",default=UNIVERSE)
    p.add_argument("--source-dir",default=str(ROOT/"data"/"v2"/"historical"))
    p.add_argument("--output-dir",default=str(ROOT/"data"/"v2"/"prepared"))
    args=p.parse_args()
    source=Path(args.source_dir); output=Path(args.output_dir); output.mkdir(parents=True,exist_ok=True)
    manifest={"policy":"Raw files are never modified. If any 5m/15m OHLC bar is malformed, exclude that symbol's entire IST session from both intraday timeframes to prevent artificial adjacent-candle patterns.","symbols":{}}
    for symbol in args.symbols:
        symbol=symbol.upper(); frames={}; excluded=set(); bad_details=[]
        for tf in INTRADAY:
            path=source/f"{symbol}_{tf}.csv"
            if not path.exists():
                raise FileNotFoundError(path)
            df=pd.read_csv(path)
            if "ts" not in df: raise ValueError(f"{path} lacks ts column")
            mask=bad_ohlc_mask(df)
            if bool(mask.any()):
                local_dates=pd.to_datetime(df.loc[mask,"ts"],utc=True,errors="coerce").dt.tz_convert("Asia/Kolkata").dt.date
                excluded.update(str(x) for x in local_dates.dropna().unique())
                bad_details.extend({"timeframe":tf,**row} for row in df.loc[mask].to_dict("records"))
            frames[tf]=df
        info={"excluded_ist_sessions":sorted(excluded),"malformed_bars":bad_details,"outputs":{}}
        for tf,df in frames.items():
            local_dates=pd.to_datetime(df.ts,utc=True,errors="coerce").dt.tz_convert("Asia/Kolkata").dt.date.astype(str)
            keep=~local_dates.isin(excluded)
            cleaned=df.loc[keep].copy()
            destination=output/f"{symbol}_{tf}.csv"
            cleaned.to_csv(destination,index=False)
            info["outputs"][tf]={"rows_before":len(df),"rows_after":len(cleaned),"rows_removed":int((~keep).sum()),
                "path":str(destination.relative_to(ROOT)) if destination.is_relative_to(ROOT) else str(destination),
                "sha256":hashlib.sha256(destination.read_bytes()).hexdigest()}
        daily=source/f"{symbol}_1d.csv"
        if daily.exists():
            destination=output/f"{symbol}_1d.csv"
            daily_df=pd.read_csv(daily); daily_df.to_csv(destination,index=False)
            info["outputs"]["1d"]={"rows_before":len(daily_df),"rows_after":len(daily_df),"rows_removed":0,
                "path":str(destination.relative_to(ROOT)) if destination.is_relative_to(ROOT) else str(destination),
                "sha256":hashlib.sha256(destination.read_bytes()).hexdigest()}
        manifest["symbols"][symbol]=info
    report=ROOT/"data"/"v2"/"research"; report.mkdir(parents=True,exist_ok=True)
    path=report/"prepared_history_manifest.json"
    path.write_text(json.dumps(manifest,indent=2,default=str),encoding="utf-8")
    print(json.dumps(manifest,indent=2,default=str))
    print(f"\nPrepared data saved under: {output}")
    print(f"Manifest: {path}")
    print("Review every excluded session and malformed source row before using prepared files in a strategy result.")

if __name__=="__main__": main()
