from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST=ZoneInfo("Asia/Kolkata")


def _pct(value):
    if value is None: return None
    try: return float(str(value).replace("%","").replace(",",""))
    except (TypeError,ValueError): return None


def _extract_income(payload:dict)->dict:
    data=payload.get("data") or {}
    result={}
    for category in data.get("income_statement") or []:
        name=str(category.get("category") or "").lower()
        history=category.get("history") or []
        if not history: continue
        latest=history[0]
        result[name]={
            "period":latest.get("period"),
            "value_inr_crore":latest.get("value"),
            "change_pct":_pct(latest.get("change")),
        }
    return result


def _fundamental_bias(income:dict)->str:
    growth=[]
    for key in ("revenue","operating_profit","net_profit"):
        item=income.get(key) or {}
        value=item.get("change_pct")
        if value is not None: growth.append(float(value))
    if len(growth)<2: return "INSUFFICIENT_DATA"
    positives=sum(1 for x in growth if x>0)
    negatives=sum(1 for x in growth if x<0)
    if positives>=2 and negatives==0: return "FUNDAMENTAL_TAILWIND"
    if negatives>=2 and positives==0: return "FUNDAMENTAL_HEADWIND"
    return "MIXED_FUNDAMENTALS"


def load_fundamentals(api,symbol:str,isin:str|None,now:datetime,cache_path:str|Path)->dict[str,Any]:
    """Cache quarterly company fundamentals once per 24h; never treat them as intraday signal."""
    path=Path(cache_path)
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        cache=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        cache={}
    entry=cache.get(symbol.upper())
    if entry:
        try:
            fetched=datetime.fromisoformat(entry["fetched_at"])
            if fetched.tzinfo is None: fetched=fetched.replace(tzinfo=IST)
            age=(now.astimezone(IST)-fetched.astimezone(IST)).total_seconds()
            if 0<=age<24*3600:
                result=dict(entry)
                result["age_hours"]=round(age/3600,2)
                result["cache_hit"]=True
                return result
        except Exception:
            pass
    if not isin:
        return {"symbol":symbol.upper(),"status":"UNAVAILABLE","bias":"INSUFFICIENT_DATA",
                "reason":"Upstox instrument search did not return an ISIN for this symbol.",
                "cache_hit":False,"intraday_gate":False}
    errors=[]
    income={}; ratios=[]
    try:
        income_payload=api.income_statement(isin)
        income=_extract_income(income_payload)
    except Exception as exc:
        errors.append(f"income statement: {type(exc).__name__}: {exc}")
    try:
        ratios=api.key_ratios(isin)
    except Exception as exc:
        errors.append(f"key ratios: {type(exc).__name__}: {exc}")
    status="AVAILABLE" if income and ratios else "PARTIAL" if income or ratios else "UNAVAILABLE"
    snapshot={
        "symbol":symbol.upper(),"isin":isin,"fetched_at":now.astimezone(IST).isoformat(),
        "status":status,"income_statement":income,"key_ratios":ratios,
        "bias":_fundamental_bias(income),
        "reason":"Quarterly/yearly financial context; not an intraday trigger or trade gate.",
        "errors":errors,"cache_hit":False,"intraday_gate":False,
        "source":"Upstox Company Fundamentals API",
    }
    if status!="UNAVAILABLE":
        cache[symbol.upper()]=snapshot
        path.write_text(json.dumps(cache,indent=2,default=str),encoding="utf-8")
    return snapshot
