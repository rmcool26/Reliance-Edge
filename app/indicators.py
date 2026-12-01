from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
import math
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")


def candles_to_frame(raw: list) -> pd.DataFrame:
    rows = []
    for c in raw or []:
        try:
            rows.append({"ts": pd.to_datetime(c[0]), "open": float(c[1]), "high": float(c[2]),
                         "low": float(c[3]), "close": float(c[4]), "volume": float(c[5] or 0)})
        except (IndexError, TypeError, ValueError):
            continue
    if not rows:
        return pd.DataFrame(columns=["ts","open","high","low","close","volume"])
    df = pd.DataFrame(rows).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    if df["ts"].dt.tz is None:
        df["ts"] = df["ts"].dt.tz_localize("UTC").dt.tz_convert(IST)
    else:
        df["ts"] = df["ts"].dt.tz_convert(IST)
    return df


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    x = df.copy()
    x["ema9"] = x.close.ewm(span=9, adjust=False).mean()
    x["ema21"] = x.close.ewm(span=21, adjust=False).mean()
    delta = x.close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    x["rsi14"] = 100 - (100 / (1 + rs))
    prev_close = x.close.shift(1)
    tr = pd.concat([(x.high-x.low), (x.high-prev_close).abs(), (x.low-prev_close).abs()], axis=1).max(axis=1)
    x["atr14"] = tr.rolling(14).mean()
    typical = (x.high + x.low + x.close) / 3
    session = x.ts.dt.date
    pv = typical * x.volume
    x["vwap"] = pv.groupby(session).cumsum() / x.volume.replace(0, float("nan")).groupby(session).cumsum()
    return x


def technical_agent(df: pd.DataFrame) -> dict:
    if df.empty or len(df) < 25:
        return {"name":"Technical Agent", "status":"insufficient_data", "score":0.0,
                "reason":"Need at least 25 five-minute candles."}
    x = enrich(df)
    last = x.iloc[-1]
    prev = x.iloc[-2]
    score = 0.0
    reasons = []
    if last.close > last.ema9 > last.ema21:
        score += 0.35; reasons.append("Price above EMA 9 and EMA 21; short trend aligned bullish")
    elif last.close < last.ema9 < last.ema21:
        score -= 0.35; reasons.append("Price below EMA 9 and EMA 21; short trend aligned bearish")
    if pd.notna(last.vwap):
        if last.close > last.vwap: score += 0.20; reasons.append("Price above session VWAP")
        elif last.close < last.vwap: score -= 0.20; reasons.append("Price below session VWAP")
    if pd.notna(last.rsi14):
        if 55 <= last.rsi14 <= 72: score += 0.15; reasons.append(f"RSI supports bullish momentum ({last.rsi14:.1f})")
        elif 28 <= last.rsi14 <= 45: score -= 0.15; reasons.append(f"RSI supports bearish momentum ({last.rsi14:.1f})")
        elif last.rsi14 > 78: score -= 0.05; reasons.append("RSI is extended; bullish chase risk")
        elif last.rsi14 < 22: score += 0.05; reasons.append("RSI is extended; bearish chase risk")
    # Opening range = first three 5-minute candles of the current trading date.
    day = x[x.ts.dt.date == datetime.now(IST).date()]
    orb_high = orb_low = None
    orb_broken_up = orb_broken_down = False
    if len(day) >= 3:
        orb_high = float(day.head(3).high.max())
        orb_low = float(day.head(3).low.min())
        if len(day) > 3:
            orb_broken_up = float(last.close) > orb_high and float(prev.close) <= orb_high
            orb_broken_down = float(last.close) < orb_low and float(prev.close) >= orb_low
            if orb_broken_up: score += 0.30; reasons.append("15-minute opening-range high breakout confirmed")
            if orb_broken_down: score -= 0.30; reasons.append("15-minute opening-range low breakdown confirmed")
    # Clamp for consistent comparable scoring.
    score = max(-1.0, min(1.0, score))
    return {"name":"Technical Agent", "status":"ok", "score":score,
            "price":float(last.close), "ema9":float(last.ema9), "ema21":float(last.ema21),
            "vwap":float(last.vwap) if pd.notna(last.vwap) else None,
            "rsi14":float(last.rsi14) if pd.notna(last.rsi14) else None,
            "atr14":float(last.atr14) if pd.notna(last.atr14) else None,
            "opening_range_high":orb_high, "opening_range_low":orb_low,
            "breakout_up":orb_broken_up, "breakout_down":orb_broken_down,
            "reasons":reasons, "last_candle_at":str(last.ts)}
