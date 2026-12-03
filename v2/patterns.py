from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal
import pandas as pd

Direction = Literal["BULLISH", "BEARISH", "CONTEXT"]

@dataclass(frozen=True)
class PatternEvent:
    pattern: str
    direction: Direction
    pattern_index: int
    pattern_time: str
    pattern_high: float
    pattern_low: float
    pattern_close: float
    confirmation_index: int | None
    confirmation_time: str | None
    confirmation_close: float | None
    status: str
    invalidation_level: float

    def to_dict(self) -> dict:
        return asdict(self)


def _valid_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing OHLC columns: {sorted(missing)}")
    x = df.copy().reset_index(drop=True)
    for col in ("open", "high", "low", "close"):
        x[col] = pd.to_numeric(x[col], errors="coerce")
    x = x.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    valid = (x.high >= x[["open", "close", "low"]].max(axis=1)) & (x.low <= x[["open", "close", "high"]].min(axis=1))
    if not bool(valid.all()):
        raise ValueError("Malformed OHLC bar: high/low do not contain open and close")
    if "ts" not in x:
        x["ts"] = x.index.astype(str)
    return x


def _shape(row: pd.Series) -> dict[str, float]:
    o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
    rng = max(h-l, 1e-12)
    body = abs(c-o)
    upper, lower = h-max(o,c), min(o,c)-l
    return {"range":rng,"body":body,"upper":upper,"lower":lower,
            "body_ratio":body/rng,"upper_ratio":upper/rng,
            "lower_ratio":lower/rng,"close_location":(c-l)/rng}


def _bullish_engulfing(a, b):
    ao, ac, bo, bc = float(a.open), float(a.close), float(b.open), float(b.close)
    return ac < ao and bc > bo and bo <= ac and bc >= ao and abs(bc-bo) > abs(ac-ao)


def _bearish_engulfing(a, b):
    ao, ac, bo, bc = float(a.open), float(a.close), float(b.open), float(b.close)
    return ac > ao and bc < bo and bo >= ac and bc <= ao and abs(bc-bo) > abs(ac-ao)


def _hammer(row):
    s = _shape(row)
    return s["body_ratio"] <= .35 and s["lower"] >= max(2*s["body"], .12*s["range"]) and s["upper_ratio"] <= .15 and s["close_location"] >= .65


def _shooting_star(row):
    s = _shape(row)
    return s["body_ratio"] <= .35 and s["upper"] >= max(2*s["body"], .12*s["range"]) and s["lower_ratio"] <= .15 and s["close_location"] <= .35


def _morning_star(a,b,c):
    sa,sb,sc = _shape(a),_shape(b),_shape(c)
    return float(a.close)<float(a.open) and sa["body_ratio"]>=.45 and sb["body_ratio"]<=.30 and float(c.close)>float(c.open) and sc["body_ratio"]>=.40 and float(c.close)>(float(a.open)+float(a.close))/2


def _evening_star(a,b,c):
    sa,sb,sc = _shape(a),_shape(b),_shape(c)
    return float(a.close)>float(a.open) and sa["body_ratio"]>=.45 and sb["body_ratio"]<=.30 and float(c.close)<float(c.open) and sc["body_ratio"]>=.40 and float(c.close)<(float(a.open)+float(a.close))/2


def _same_session(*rows) -> bool:
    try:
        dates=[pd.to_datetime(row.ts,utc=True).tz_convert("Asia/Kolkata").date() for row in rows]
        return len(set(dates))==1
    except Exception:
        return True


def detect_patterns(df: pd.DataFrame) -> list[PatternEvent]:
    """Detect on completed bars; the immediately following completed bar confirms or expires."""
    x = _valid_ohlcv(df)
    events: list[PatternEvent] = []

    def add(name: str, direction: Direction, idx: int) -> None:
        row=x.iloc[idx]
        has_next=idx+1<len(x)
        nxt=x.iloc[idx+1] if has_next else None
        same_session = False
        if has_next:
            try:
                t0 = pd.to_datetime(row.ts, utc=True).tz_convert("Asia/Kolkata").date()
                t1 = pd.to_datetime(nxt.ts, utc=True).tz_convert("Asia/Kolkata").date()
                same_session = t0 == t1
            except Exception:
                same_session = True
        can_confirm = has_next and same_session
        if direction=="BULLISH":
            passed=bool(float(nxt.close)>float(row.high)) if can_confirm else False
        elif direction=="BEARISH":
            passed=bool(float(nxt.close)<float(row.low)) if can_confirm else False
        else:
            passed=False
        status="CONFIRMED" if passed else "EXPIRED_SESSION_BOUNDARY" if has_next and not same_session else "EXPIRED" if has_next else "PENDING_NEXT_BAR"
        events.append(PatternEvent(name,direction,idx,str(row.ts),float(row.high),float(row.low),float(row.close),
            idx+1 if can_confirm else None,str(nxt.ts) if can_confirm else None,float(nxt.close) if can_confirm else None,
            status,float(row.low if direction=="BULLISH" else row.high)))

    for i in range(len(x)):
        if i>=1:
            a,b=x.iloc[i-1],x.iloc[i]
            if _same_session(a,b):
                if _bullish_engulfing(a,b): add("BULLISH_ENGULFING","BULLISH",i)
                if _bearish_engulfing(a,b): add("BEARISH_ENGULFING","BEARISH",i)
        if _hammer(x.iloc[i]): add("HAMMER","BULLISH",i)
        if _shooting_star(x.iloc[i]): add("SHOOTING_STAR","BEARISH",i)
        if i>=2:
            a,b,c=x.iloc[i-2],x.iloc[i-1],x.iloc[i]
            if _same_session(a,b,c):
                if _morning_star(a,b,c): add("MORNING_STAR","BULLISH",i)
                if _evening_star(a,b,c): add("EVENING_STAR","BEARISH",i)
        shape=_shape(x.iloc[i])
        if shape["body_ratio"]<=.10: add("DOJI_CONTEXT","CONTEXT",i)
        if i>=1:
            p=x.iloc[i-1]
            if _same_session(p,x.iloc[i]) and float(x.iloc[i].high)<float(p.high) and float(x.iloc[i].low)>float(p.low):
                add("INSIDE_BAR_CONTEXT","CONTEXT",i)
    return events


def confirmed_directional_events(df: pd.DataFrame) -> list[PatternEvent]:
    return [e for e in detect_patterns(df) if e.status=="CONFIRMED" and e.direction in ("BULLISH","BEARISH")]
