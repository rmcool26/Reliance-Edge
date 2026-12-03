from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

import pandas as pd

from app.upstox import UpstoxClient
from v2.features import enrich_ohlcv
from v2.fundamentals import load_fundamentals
from v2.market_calendar import IST, load_holidays, session_state
from v2.patterns import detect_patterns
from v2.research_strategy import model_signal
from v2.storage import ResearchStore

ROOT=Path(__file__).resolve().parents[1]
UNIVERSE=("RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB")
ISSUER_DOMAINS={
    "RELIANCE":{"ril.com"},"HDFCBANK":{"hdfcbank.com"},"TMPV":{"tatamotors.com"},
    "INFY":{"infosys.com"},"DIVISLAB":{"divislabs.com"}
}
EXCHANGE_DOMAINS={"nseindia.com","bseindia.com"}
PUBLISHER_DOMAINS={"upstox.com"}


def _timestamp(value):
    if value in (None,"",0,"0"): return None
    try:
        n=float(value)
        if n>10_000_000_000: return datetime.fromtimestamp(n/1000,tz=timezone.utc).astimezone(IST)
        if n>1_000_000_000: return datetime.fromtimestamp(n,tz=timezone.utc).astimezone(IST)
    except (TypeError,ValueError,OverflowError,OSError): pass
    try:
        dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=IST)
        return dt.astimezone(IST)
    except ValueError: return None


def _candles_frame(rows):
    if not rows: return pd.DataFrame(columns=["ts","open","high","low","close","volume"])
    df=pd.DataFrame(rows)
    if not {"ts","open","high","low","close"}.issubset(df.columns):
        df=pd.DataFrame(rows,columns=["ts","open","high","low","close","volume","oi"][:len(rows[0])])
    if "volume" not in df: df["volume"]=0
    return df[["ts","open","high","low","close","volume"]]


def _completed(df,minutes,now):
    if df.empty: return df
    x=df.copy(); x["ts"]=pd.to_datetime(x.ts,utc=True,errors="coerce")
    x=x.dropna(subset=["ts"]); cutoff=pd.Timestamp(now.astimezone(timezone.utc))
    x=x[x.ts+pd.Timedelta(minutes=minutes)<=cutoff]
    return x.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)


def _fresh_feed_quote(store,instrument_key,now,max_age_seconds,max_future_skew_seconds=5.0):
    row=store.latest_market_feed_tick(instrument_key)
    if not row: return None,"No V3 WebSocket tick archived for this instrument."
    received=_timestamp(row.get("received_at"))
    current=_timestamp(row.get("current_ts"))
    if not received or not current: return None,"V3 feed timestamp is missing."
    received_age=(now-received).total_seconds()
    source_age=(now-current).total_seconds()
    source_clock_skew=(current-received).total_seconds()
    # The websocket event clock can lead the PC clock by a small amount. Measure
    # liveness from local receipt time, tolerate only a bounded source-clock lead,
    # and never display a negative quote age.
    if received_age < -2:
        return None,"Local receipt timestamp is in the future; check Windows clock synchronisation."
    if source_age < -float(max_future_skew_seconds):
        return None,(f"V3 source clock is ahead of the PC by {-source_age:.1f}s "
                     f"(allowed {max_future_skew_seconds:.1f}s); synchronise Windows time.")
    effective_age=max(0.0,received_age,source_age)
    if effective_age>max_age_seconds:
        return None,f"V3 feed stale ({effective_age:.1f}s; limit {max_age_seconds:.1f}s)."
    result=dict(row)
    result["feed_age_seconds"]=round(effective_age,3)
    result["feed_clock_skew_seconds"]=round(source_clock_skew,3)
    return result,"Fresh V3 WebSocket quote."


def _load_completed_session_candles(api,instrument_key,now):
    """Combine V3 historical candles through yesterday with V3 intraday candles for today."""
    today=now.astimezone(IST).date()
    yesterday=today-timedelta(days=1)
    minute_start=today-timedelta(days=28)  # V3 1–15m historical retrieval limit is one month.
    historical5=api.candles_range(instrument_key,minute_start,yesterday,interval=5)
    historical15=api.candles_range(instrument_key,minute_start,yesterday,interval=15)
    intraday5=api.intraday_candles(instrument_key,interval=5)
    intraday15=api.intraday_candles(instrument_key,interval=15)
    daily_start=today-timedelta(days=180)
    encoded_key=quote(instrument_key,safe="")
    daily_payload=api.get(
        f"/v3/historical-candle/{encoded_key}/days/1/{yesterday.isoformat()}/{daily_start.isoformat()}"
    )
    daily_rows=(daily_payload.get("data") or {}).get("candles") or []
    bars5=_completed(_candles_frame(list(historical5 or [])+list(intraday5 or [])),5,now)
    bars15=_completed(_candles_frame(list(historical15 or [])+list(intraday15 or [])),15,now)
    daily=_candles_frame(daily_rows)
    if not daily.empty:
        daily["ts"]=pd.to_datetime(daily.ts,utc=True,errors="coerce")
        daily=(daily.dropna(subset=["ts"]).sort_values("ts")
               .drop_duplicates("ts").reset_index(drop=True))
        daily=daily[pd.to_datetime(daily.ts,utc=True).dt.tz_convert(IST).dt.date<today].reset_index(drop=True)
    today5=bars5[pd.to_datetime(bars5.ts,utc=True).dt.tz_convert(IST).dt.date==today].reset_index(drop=True)
    diagnostics={
        "historical_5m_rows":len(historical5 or []),"today_intraday_5m_rows":len(intraday5 or []),
        "completed_5m_rows":len(bars5),"today_completed_5m_rows":len(today5),
        "historical_15m_rows":len(historical15 or []),"today_intraday_15m_rows":len(intraday15 or []),
        "completed_15m_rows":len(bars15),"completed_daily_rows":len(daily),
        "as_of_ist":now.astimezone(IST).isoformat(),
    }
    return bars5,bars15,daily,today5,diagnostics


def _market_segment_status(store,now):
    with store.connect() as con:
        market=con.execute("""SELECT * FROM market_feed_events
            WHERE event_type='MARKET_INFO' ORDER BY id DESC LIMIT 1""").fetchone()
        latest=con.execute("""SELECT * FROM market_feed_events
            ORDER BY id DESC LIMIT 1""").fetchone()
        connected=con.execute("""SELECT * FROM market_feed_events
            WHERE event_type='CONNECTED' ORDER BY id DESC LIMIT 1""").fetchone()
    if not market:
        return None,"Waiting for today's Upstox V3 market_info segment-status message."
    if not latest:
        return None,"No V3 feed lifecycle event is recorded."
    if latest["event_type"] in {"ERROR","CLOSED","STOPPED","THREAD_EXITED"}:
        return None,f"Latest V3 feed event is {latest['event_type']}; feed must reconnect and provide a fresh market_info message."
    try:
        market_at=_timestamp(market["received_at"])
        latest_at=_timestamp(latest["received_at"])
        connected_at=_timestamp(connected["received_at"]) if connected else None
        if not market_at or market_at.date()!=now.astimezone(IST).date():
            return None,"NSE_FO market status is not from today's V3 session."
        if connected_at and market_at < connected_at:
            return None,"V3 reconnect occurred after the last market_info event; waiting for a fresh market status."
        if latest_at and latest_at < market_at:
            return None,"V3 feed lifecycle timestamps are inconsistent."
        payload=json.loads(market["detail"] or "{}")
        statuses=(payload.get("marketInfo") or {}).get("segmentStatus") or {}
        status=statuses.get("NSE_FO")
        if not status: return None,"NSE_FO segment status missing from feed."
        return status,f"NSE_FO={status}; market_info received at {market_at.isoformat()}"
    except Exception:
        return None,"Unable to parse current-session V3 market status message."


def _trend(frame):
    if len(frame)<55: return 0,"Insufficient completed bars for EMA20/EMA50"
    x=enrich_ohlcv(frame); row=x.iloc[-1]
    if pd.isna(row.ema20) or pd.isna(row.ema50): return 0,"EMA context unavailable"
    if row.close>row.ema20>row.ema50: return 1,"Bullish: close > EMA20 > EMA50"
    if row.close<row.ema20<row.ema50: return -1,"Bearish: close < EMA20 < EMA50"
    return 0,"No aligned EMA trend"



def _event_close_time(event, interval_minutes):
    opened=_timestamp(event.confirmation_time)
    return opened+timedelta(minutes=interval_minutes) if opened else None


def _event_payload(event, interval_minutes):
    payload=event.to_dict()
    closed_at=_event_close_time(event,interval_minutes)
    payload["confirmation_at"]=closed_at.isoformat() if closed_at else None
    payload["timeframe_minutes"]=interval_minutes
    return payload


def _recent_confirmed_events(frame, interval_minutes, now, max_age_minutes):
    out=[]
    for event in detect_patterns(frame):
        if event.status!="CONFIRMED" or event.direction not in ("BULLISH","BEARISH"):
            continue
        closed_at=_event_close_time(event,interval_minutes)
        if closed_at and 0 <= (now-closed_at).total_seconds() <= max_age_minutes*60:
            out.append((event,closed_at))
    return out


def _classify_news_text(text):
    value=str(text or "").lower()
    rules=[
        ("ORDER_WIN","BULLISH",r"\b(wins?|secures?|bags?|awarded|receives?)\b.{0,80}\b(order|contract|deal)\b"),
        ("EARNINGS_GROWTH","BULLISH",r"\b(revenue|operating profit|net profit|profit)\b.{0,30}\b(rises?|rose|grows?|grew|jumps?|increases?|increased|up)\b"),
        ("EARNINGS_DECLINE","BEARISH",r"\b(revenue|operating profit|net profit|profit)\b.{0,30}\b(falls?|fell|declines?|declined|drops?|dropped|down)\b"),
        ("EARNINGS_BEAT","BULLISH",r"\b(beats?|beat)\b.{0,30}\b(estimates?|expectations?|consensus)\b"),
        ("EARNINGS_MISS","BEARISH",r"\b(misses?|missed)\b.{0,30}\b(estimates?|expectations?|consensus)\b"),
        ("REGULATORY_PENALTY","BEARISH",r"\b(penalty|penalties|fine|fined|sanction|sanctions)\b"),
        ("INVESTIGATION","BEARISH",r"\b(probe|investigation|raids?|fraud|show cause notice)\b"),
        ("RATING_DOWNGRADE","BEARISH",r"\b(rating|outlook)\b.{0,30}\b(downgrade|downgraded|negative outlook)\b"),
        ("RATING_UPGRADE","BULLISH",r"\b(rating|outlook)\b.{0,30}\b(upgrade|upgraded|positive outlook)\b"),
        ("ORDER_CANCELLATION","BEARISH",r"\b(order|contract|deal)\b.{0,40}\b(cancelled|canceled|terminated|withdrawn)\b"),
        ("GUIDANCE_CUT","BEARISH",r"\b(guidance|forecast)\b.{0,40}\b(cut|lowered|reduced)\b"),
        ("DIVIDEND_OR_BUYBACK","BULLISH",r"\b(dividend declared|buyback announced|share buyback)\b"),
        ("CAPACITY_EXPANSION","BULLISH",r"\b(new plant|capacity expansion|new facility|commissioned new)\b"),
    ]
    matched=[(event,direction) for event,direction,pattern in rules if re.search(pattern,value)]
    directions={direction for _,direction in matched}
    if len(directions)!=1:
        return {"event_class":"CONFLICTED" if matched else "UNCLASSIFIED",
                "direction":"NEUTRAL","score":None,"classified":False,
                "reason":"Conflicting event cues." if matched else "No supported directional event phrase matched."}
    event=matched[0][0] if len(matched)==1 else "+".join(x[0] for x in matched)
    direction=next(iter(directions))
    return {"event_class":event,"direction":direction,"score":0.65 if direction=="BULLISH" else -0.65,
            "classified":True,"reason":"Deterministic headline phrase rules; not a semantic fact-check."}


def _news_evidence(api,symbol,now):
    try: items=api.market_news(api._v2_symbol_keys[symbol])
    except Exception as exc:
        return {"verified":False,"source_domain_approved":False,"primary_source_classified":False,
                "score":None,"title":None,"source":None,"published_at":None,
                "event_class":"UNAVAILABLE","reason":f"News retrieval failed: {type(exc).__name__}: {exc}"}
    max_age_hours=float(api._v2_news_max_age_hours) if getattr(api,"_v2_news_max_age_hours",None) else 24.0
    candidates=[]
    for item in items:
        title=str(item.get("title") or "").strip()
        summary=str(item.get("summary") or "").strip()
        url=str(item.get("url") or "").strip()
        published=_timestamp(item.get("published_at"))
        if not title or not url or not published: continue
        age=(now-published).total_seconds()
        if age<0 or age>max_age_hours*3600: continue
        parsed=urlparse(url); host=(parsed.hostname or "").lower()
        if host.startswith("www."): host=host[4:]
        if parsed.scheme.lower()!="https" or not host: continue
        issuer=any(host==d or host.endswith("."+d) for d in ISSUER_DOMAINS.get(symbol,set()))
        exchange=any(host==d or host.endswith("."+d) for d in EXCHANGE_DOMAINS)
        primary=issuer or exchange
        source_class="ISSUER_PRIMARY_SOURCE" if issuer else "EXCHANGE_PRIMARY_SOURCE" if exchange else "EXTERNAL_PUBLISHER_VIA_UPSTOX"
        classified=_classify_news_text(title+" "+summary)
        candidates.append((published,title,summary,url,item.get("source") or host,source_class,primary,classified))
    if not candidates:
        return {"verified":False,"source_domain_approved":False,"primary_source_classified":False,
                "score":None,"title":None,"source":None,"published_at":None,"event_class":"UNAVAILABLE",
                "reason":"No recent instrument-mapped HTTPS headline in Upstox News API response within the configured age window."}
    # Prefer a directionally classified primary issuer/exchange source over a newer third-party
    # headline. If no such primary item exists, show the latest instrument-mapped publisher item
    # for manual review, but it cannot pass the hybrid catalyst gate.
    primary_candidates=[x for x in candidates if x[6] and x[7].get("classified")]
    selected=max(primary_candidates or candidates,key=lambda x:x[0])
    published,title,summary,url,source,source_class,primary,classified=selected
    primary_classified=bool(primary and classified["classified"])
    return {"verified":False,"source_domain_approved":bool(primary),
            "primary_source_classified":primary_classified,
            "source_class":source_class,"score":classified["score"] if primary_classified else None,
            "direction":classified["direction"] if primary_classified else "UNASSESSED",
            "event_class":classified["event_class"] if primary_classified else "UNVERIFIED_"+classified["event_class"],
            "title":title,"summary":summary,"source":source,"url":url,
            "published_at":published.isoformat(),"age_minutes":round((now-published).total_seconds()/60,1),
            "sentiment":"RULE_CLASSIFIED_NOT_FACT_CHECKED" if primary_classified else "UNASSESSED",
            "reason":("Primary issuer/exchange domain plus deterministic event phrase classification; not a semantic fact-check."
                if primary_classified else "Headline displayed for manual review. External publisher or unclassified event cannot satisfy the hybrid news gate.")}


def _news_gate_passes(news:dict, direction:str)->bool:
    """A phrase-classified headline is not a verified catalyst; require explicit verified=True."""
    score=news.get("score")
    if news.get("verified") is not True or score is None:
        return False
    sign=1 if str(direction).upper()=="BULLISH" else -1
    try:
        return float(score)*sign>=0.15
    except (TypeError,ValueError):
        return False


def _select_option(api,symbol,underlying_key,side,spot,cfg,today,store,now):
    contracts=api.option_contracts(underlying_key)
    expiries=sorted({str(c.get("expiry")) for c in contracts if c.get("expiry")})
    avoid_days=int(cfg.get("strategy",{}).get("avoid_expiry_within_days",1))
    expiry=next((e for e in expiries if date.fromisoformat(e)>today+timedelta(days=avoid_days)),None)
    if not expiry: return None,"No suitable expiry beyond the configured expiry-avoidance window."
    chain=api.option_chain(underlying_key,expiry)
    preferred_field="call_options" if side=="BULLISH" else "put_options"
    dmin=float(cfg.get("strategy",{}).get("preferred_delta_min",.35))
    dmax=float(cfg.get("strategy",{}).get("preferred_delta_max",.65))
    min_vol=int(cfg.get("strategy",{}).get("minimum_option_volume",100))
    min_oi=int(cfg.get("strategy",{}).get("minimum_option_oi",1000))
    max_spread=float(cfg.get("strategy",{}).get("maximum_spread_pct",.025))
    max_age=float(cfg.get("v2_option_filters",{}).get("maximum_live_quote_age_seconds",5))
    max_skew=float(cfg.get("v2_option_filters",{}).get("maximum_future_feed_clock_skew_seconds",5))
    candidates=[]
    for row in chain:
        opt=row.get(preferred_field) or {}
        key=opt.get("instrument_key")
        try:
            strike=float(row.get("strike_price"))
        except (TypeError,ValueError):
            continue
        if not key:
            continue
        lot=next((int(c.get("lot_size")) for c in contracts
                  if c.get("instrument_key")==key and c.get("lot_size")),None)
        if not lot:
            continue
        candidates.append((abs(strike-spot),strike,key,lot,opt))
    if not candidates:
        return None,"No contract instrument keys were returned for the selected expiry and option side."
    candidates.sort(key=lambda x:x[0])
    nearest_fallback=None
    for _,strike,key,lot,opt in candidates:
        if nearest_fallback is None:
            nearest_fallback={"trading_symbol":opt.get("trading_symbol"),"instrument_key":key,
                "expiry":expiry,"strike":strike,"option_type":"CE" if side=="BULLISH" else "PE",
                "lot_size":lot,"live_feed_fresh":False,"bid":None,"ask":None,
                "rest_snapshot_bid":(opt.get("market_data") or {}).get("bid_price"),
                "rest_snapshot_ask":(opt.get("market_data") or {}).get("ask_price"),
                "quote_timestamp_basis":"REST chain snapshot only; not eligible for entry",
                "feed_reason":"No fresh V3 quote yet."}
        tick,reason=_fresh_feed_quote(store,key,now,max_age,max_skew)
        if not tick: continue
        bid,ask=tick.get("best_bid"),tick.get("best_ask")
        bid_qty,ask_qty=tick.get("bid_qty"),tick.get("ask_qty")
        delta=tick.get("delta")
        volume=int(tick.get("volume") or 0); oi=int(tick.get("oi") or 0)
        if bid is None or ask is None or bid<=0 or ask<=bid: continue
        if bid_qty is None or ask_qty is None or bid_qty<lot or ask_qty<lot: continue
        if delta is None or not dmin<=abs(delta)<=dmax: continue
        if volume<min_vol or oi<min_oi: continue
        spread=(ask-bid)/ask
        if spread>max_spread: continue
        result={"trading_symbol":opt.get("trading_symbol"),"instrument_key":key,
            "expiry":expiry,"strike":strike,"option_type":"CE" if side=="BULLISH" else "PE",
            "lot_size":lot,"live_feed_fresh":True,"bid":bid,"ask":ask,
            "bid_qty":bid_qty,"ask_qty":ask_qty,"spread_pct":spread,
            "delta":delta,"volume":volume,"oi":oi,"iv":tick.get("iv"),
            "theta":tick.get("theta"),"gamma":tick.get("gamma"),"vega":tick.get("vega"),
            "premium_per_lot_inr":round(ask*lot,2),
            "local_capture_at":tick.get("received_at"),"feed_current_ts":tick.get("current_ts"),
            "feed_age_seconds":tick.get("feed_age_seconds"),
            "quote_timestamp_basis":"Upstox Market Data Feed V3 currentTs/LTT; captured locally"}
        return result,"Fresh V3 two-sided quote passed spread, delta, volume, OI and one-lot depth filters."
    return nearest_fallback,"Nearest candidate identified from REST chain, but no eligible fresh V3 quote passed live feed and depth checks."


def _read_market_context(store,cfg,now):
    app=cfg.get("app",{})
    filters=cfg.get("v2_option_filters",{})
    max_age=float(filters.get("maximum_market_feed_age_seconds",10))
    max_skew=float(filters.get("maximum_future_feed_clock_skew_seconds",5))
    nifty,nreason=_fresh_feed_quote(store,app["nifty_key"],now,max_age,max_skew)
    vix,vreason=_fresh_feed_quote(store,app["india_vix_key"],now,max_age,max_skew)
    if not nifty or not vix:
        return {"available":False,"score":0,"nifty":None,"vix":None,"reason":f"NIFTY: {nreason}; India VIX: {vreason}"}
    nprice=nifty.get("ltp"); prev=nifty.get("close_price"); vix_value=vix.get("ltp")
    if not nprice or not prev or not vix_value:
        return {"available":False,"score":0,"nifty":nprice,"vix":vix_value,"reason":"V3 NIFTY/VIX price or previous close missing."}
    score=1 if nprice>prev else -1 if nprice<prev else 0
    if vix_value>=25: score=0
    return {"available":True,"score":score,"nifty":nprice,"nifty_prev_close":prev,"vix":vix_value,
            "nifty_feed_age_seconds":nifty["feed_age_seconds"],"vix_feed_age_seconds":vix["feed_age_seconds"],
            "nifty_current_ts":nifty.get("current_ts"),"vix_current_ts":vix.get("current_ts"),
            "reason":"Fresh V3 NIFTY/VIX feed available; directional check uses NIFTY versus previous close."}



def _identified_findings(item, market):
    """Concise evidence strings used in the five-stock decision overview."""
    findings=[]
    trend=item.get("trend15_label")
    if trend and trend!="UNAVAILABLE":
        findings.append("15m "+trend)
    p15=item.get("analysis_pattern") or {}
    if p15:
        findings.append(f"15m {p15.get('pattern')} {p15.get('direction')} ({p15.get('status')})")
    p5=item.get("pattern") or item.get("entry_pattern_candidate") or {}
    if p5:
        if p5.get("status")=="CONFIRMED" and p5.get("direction")==item.get("directional_bias"):
            findings.append(f"5m {p5.get('pattern')} {p5.get('direction')} confirmed")
        else:
            findings.append(f"5m {p5.get('pattern')} {p5.get('direction')} {p5.get('status','candidate')} — not aligned/confirmed for entry")
    news=item.get("news") or {}
    if news.get("title"):
        findings.append(f"News {news.get('event_class','UNCLASSIFIED')}: {news.get('title')}")
    elif news.get("reason"):
        findings.append("News "+str(news.get("reason")))
    fundamentals=item.get("fundamentals") or {}
    if fundamentals.get("bias"):
        findings.append("Fundamentals "+str(fundamentals.get("bias")))
    if market and market.get("available"):
        findings.append(f"NIFTY/VIX {market.get('score')} / {market.get('vix')}")
    return findings


def analyse_symbol(api,symbol_cfg,cfg,market,now,holidays,store):
    symbol=str(symbol_cfg.get("symbol","")).upper(); name=symbol_cfg.get("name",symbol)
    result={"symbol":symbol,"company":name,"decision":"NO TRADE","directional_bias":"NO CLEAR BIAS",
        "candidate":None,"score":None,"pattern":None,"news":None,"option":None,"gates":{},"reasons":[],
        "underlying":None,"trend15_label":"UNAVAILABLE","daily_trend_label":"UNAVAILABLE",
        "analysis_pattern":None,"pattern":None,"entry_pattern_candidate":None,"identified_findings":[],
        "analysis_timeframe":"15m","entry_timeframe":"5m",
        "entry_trigger":"NOT AVAILABLE","option_stop_loss":"NOT VALIDATED","option_target":"NOT VALIDATED",
        "quantity":"NOT APPROVED","max_loss_inr":"NOT APPROVED","risk_reward":"NOT APPROVED",
        "paper_entry_eligible":False,"signal_expires_at":None}
    try:
        exact=api.search_instrument(symbol,exchanges="NSE",segments="EQ",records=30)
        equity=next((r for r in exact if str(r.get("trading_symbol","")).upper()==symbol
                     and str(r.get("segment","")).upper()=="NSE_EQ"),None)
        if not equity:
            result["reasons"].append("Exact NSE_EQ instrument mapping unavailable."); return result
        key=equity["instrument_key"]; api._v2_symbol_keys[symbol]=key
        result["fundamentals"]=load_fundamentals(
            api,symbol,equity.get("isin"),now,ROOT/"data"/"v2"/"research"/"fundamentals_cache.json"
        )
        filters=cfg.get("v2_option_filters",{})
        max_spot_age=float(filters.get("maximum_underlying_feed_age_seconds",5))
        max_future_skew=float(filters.get("maximum_future_feed_clock_skew_seconds",5))
        stock_quote,feed_reason=_fresh_feed_quote(store,key,now,max_spot_age,max_future_skew)
        if not stock_quote:
            result["gates"]["underlying_feed_fresh"]=False
            result["reasons"].append(f"Underlying live feed gate failed: {feed_reason}"); return result
        spot=float(stock_quote.get("ltp") or 0)
        if spot<=0:
            result["reasons"].append("Underlying V3 LTP is invalid."); return result
        result["underlying"]={"spot":spot,"last_trade_time":stock_quote.get("last_trade_time"),
            "feed_current_ts":stock_quote.get("current_ts"),"feed_age_seconds":stock_quote.get("feed_age_seconds"),
            "quote_source":"Upstox Market Data Feed V3 full mode"}
        b5,b15,bd,local5,candle_diagnostics=_load_completed_session_candles(api,key,now)
        result["candle_diagnostics"]=candle_diagnostics
        daily_frame=bd.copy()
        if b5.empty or b15.empty or daily_frame.empty:
            result["gates"]["history"]=False
            result["reasons"].append(
                "Candle API returned an empty timeframe: "
                f"5m={len(b5)}, 15m={len(b15)}, daily={len(daily_frame)}; "
                "check Upstox historical/intraday candle responses."
            )
            return result
        if len(b5)<60 or len(b15)<55 or len(daily_frame)<55 or local5.empty:
            result["gates"]["history"]=False
            result["reasons"].append(
                "Insufficient candle history for the agreed 15m/5m plan: "
                f"completed 5m={len(b5)} (need 60), completed 15m={len(b15)} (need 55), "
                f"completed daily={len(daily_frame)} (need 55), today's completed 5m={len(local5)}. "
                "Current-day bars are sourced from Upstox Intraday Candle V3."
            )
            return result
        # 15m is the analysis timeframe; completed 5m candles are used only for entry timing.
        trend15,trend15_reason=_trend(b15)
        result["trend15_label"]=trend15_reason
        analysis_direction="BULLISH" if trend15>0 else "BEARISH" if trend15<0 else "NO CLEAR BIAS"
        result["directional_bias"]=analysis_direction

        daily_trend,daily_reason=_trend(daily_frame) if len(daily_frame)>=55 else (0,"Insufficient previous completed daily history")
        result["daily_trend_label"]=daily_reason

        # Surface the latest 15m directional pattern as analysis context.
        all_15m_events=[e for e in detect_patterns(b15) if e.direction in ("BULLISH","BEARISH")]
        recent_15m=_recent_confirmed_events(b15,15,now,60)
        analysis_event=recent_15m[-1][0] if recent_15m else None
        if analysis_event:
            result["analysis_pattern"]=_event_payload(analysis_event,15)
        elif all_15m_events:
            latest15=all_15m_events[-1]
            if latest15.pattern_index>=max(0,len(b15)-4):
                result["analysis_pattern"]=_event_payload(latest15,15)
        result["analysis_timeframe"]="15m"
        result["entry_timeframe"]="5m"

        # Keep 5m VWAP/momentum as execution context, not as the source of trade direction.
        enriched5=enrich_ohlcv(b5)
        latest5=enriched5.iloc[-1]
        candle_open=pd.to_datetime(latest5.ts,utc=True).to_pydatetime()
        candle_close=(candle_open+timedelta(minutes=5)).astimezone(IST)
        candle_age=(now-candle_close).total_seconds()
        result["underlying"]["latest_5m_close_time"]=candle_close.isoformat()
        latest_close=float(latest5.close)
        latest_vwap=float(latest5.vwap) if pd.notna(latest5.vwap) else None
        ema9=float(latest5.ema9) if pd.notna(latest5.ema9) else None
        ema21=float(latest5.ema21) if pd.notna(latest5.ema21) else None
        raw_relative_volume=float(latest5.relative_volume) if pd.notna(latest5.relative_volume) else None
        price_loc=1 if latest_vwap is not None and latest_close>latest_vwap else -1 if latest_vwap is not None and latest_close<latest_vwap else 0
        momentum=1 if ema9 is not None and ema21 is not None and ema9>ema21 and latest_close>ema9 else -1 if ema9 is not None and ema21 is not None and ema9<ema21 and latest_close<ema9 else 0
        relvol=min(1.0,max(0.0,(raw_relative_volume-.8))) if raw_relative_volume is not None else 0.0
        result["technical_context"]={
            "latest_5m_close":latest_close,"latest_5m_close_time":candle_close.isoformat(),
            "vwap":latest_vwap,
            "vwap_location":"ABOVE_VWAP" if price_loc>0 else "BELOW_VWAP" if price_loc<0 else "AT_OR_UNAVAILABLE",
            "ema9":ema9,"ema21":ema21,
            "ema_momentum":"BULLISH" if momentum>0 else "BEARISH" if momentum<0 else "NEUTRAL",
            "relative_volume":raw_relative_volume,
        }
        if candle_age < -2 or candle_age > 10*60:
            result["gates"]["five_minute_candle_fresh"]=False
            result["reasons"].append("Latest completed 5m candle missing or older than 10 minutes.")
            return result

        # News is captured for every stock, even when no 5m entry trigger exists.
        api._v2_news_max_age_hours=float(cfg.get("v2",{}).get("news",{}).get("max_age_hours",24))
        news=_news_evidence(api,symbol,now)
        result["news"]=news

        # Keep the newest 5m directional pattern candidate visible for learning, even if it
        # is pending or points against the 15m bias. Only a confirmed aligned event can trigger.
        recent_5m_candidates=[
            e for e in detect_patterns(local5)
            if e.direction in ("BULLISH","BEARISH") and e.pattern_index>=max(0,len(local5)-4)
        ]
        if recent_5m_candidates:
            result["entry_pattern_candidate"]=_event_payload(recent_5m_candidates[-1],5)

        analysis_conflict=bool(
            analysis_event and analysis_direction in ("BULLISH","BEARISH")
            and analysis_event.direction!=analysis_direction
        )
        if trend15==0:
            result["gates"].update({"15m_analysis":False,"five_minute_entry":False})
            result["reasons"].extend([trend15_reason,daily_reason,"15m analysis has no aligned EMA20/EMA50 directional bias."])
            result["identified_findings"]=_identified_findings(result,market)
            return result
        if analysis_conflict:
            result["gates"].update({"15m_analysis":False,"five_minute_entry":False})
            result["reasons"].extend([trend15_reason,daily_reason,
                f"Latest confirmed 15m pattern ({analysis_event.pattern}) conflicts with the 15m EMA direction."])
            result["identified_findings"]=_identified_findings(result,market)
            return result

        entry_events=_recent_confirmed_events(local5,5,now,10)
        aligned_events=[(e,t) for e,t in entry_events if e.direction==analysis_direction]
        if not aligned_events:
            opposite=[e for e,_ in entry_events if e.direction!=analysis_direction]
            result["gates"].update({"15m_analysis":True,"five_minute_entry":False})
            if opposite:
                result["entry_pattern_candidate"]=_event_payload(opposite[-1],5)
                result["reasons"].append(f"Confirmed 5m {opposite[-1].pattern} {opposite[-1].direction} conflicts with the 15m analysis direction; no entry trigger.")
            else:
                result["reasons"].append("15m analysis is directional, but no matching 5m next-bar entry pattern is confirmed in the last 10 minutes.")
            result["reasons"].extend([trend15_reason,daily_reason,news.get("reason","")])
            result["identified_findings"]=_identified_findings(result,market)
            return result

        event,confirmed_at=aligned_events[-1]
        direction=analysis_direction
        result["directional_bias"]=direction
        result["pattern"]=_event_payload(event,5)
        result["pattern"]["confirmation_at"]=confirmed_at.isoformat()
        result["entry_pattern_candidate"]=result["pattern"]
        result["entry_trigger"]="15m directional analysis + matching 5m pattern confirmed by the next completed 5m close."
        result["signal_expires_at"]=(confirmed_at+timedelta(minutes=10)).isoformat()
        result["reasons"].extend([trend15_reason,daily_reason])
        option,option_reason=_select_option(api,symbol,key,direction,spot,cfg,now.date(),store,now)
        result["option"]=option
        result["candidate"]="CE candidate (watch only)" if direction=="BULLISH" else "PE candidate (watch only)"
        result["entry_trigger"]="15m analysis direction + matching 5m next-bar candle confirmation; paper observation only."
        result["signal_expires_at"]=(confirmed_at+timedelta(minutes=10)).isoformat() if confirmed_at else None
        risk_cfg=cfg.get("risk",{}); release_cfg=cfg.get("release",{})
        max_premium=float(risk_cfg.get("max_premium_per_trade_inr") or 0)
        max_daily_loss=float(risk_cfg.get("max_daily_loss_inr") or 0)
        result["max_premium_budget_inr"]=max_premium; result["daily_loss_budget_inr"]=max_daily_loss
        research_approved=bool(release_cfg.get("research_approved",False))
        paper_signal_enabled=bool(release_cfg.get("paper_entry_enabled",False))
        paper_enabled=bool(cfg.get("trading",{}).get("execution")=="paper_only")
        option_ok=bool(option and option.get("live_feed_fresh"))
        market_score=float(market.get("score",0)) if market.get("available") else 0.0
        sign=1 if direction=="BULLISH" else -1
        market_ok=bool(market.get("available") and market_score*sign>=0 and market.get("vix",99)<25)
        trend_ok=trend15*sign>0; daily_ok=daily_trend*sign>0
        news_ok=_news_gate_passes(news,direction)
        premium_ok=bool(option_ok and max_premium>0 and option.get("premium_per_lot_inr",float("inf"))<=max_premium)
        risk_ok=bool(paper_enabled and paper_signal_enabled and research_approved and max_premium>0 and max_daily_loss>0)
        result["gates"]={"underlying_feed_fresh":True,"five_minute_candle_fresh":True,"15m_analysis":True,
            "five_minute_entry_confirmation":True,"trend15":trend_ok,"daily_trend":daily_ok,
            "verified_news_catalyst":news_ok,"market_context":market_ok,
            "option_live_feed":option_ok,"option_liquidity":option_ok,"premium_budget":premium_ok,
            "daily_risk_budget":max_daily_loss>0,"research_approved":research_approved,
            "paper_entry_switch":paper_signal_enabled}
        decision=model_signal("V2_HYBRID",direction=direction,pattern=event,trend15=float(trend15),
            price_location=float(price_loc),vwap_momentum=float(momentum),relative_volume=float(relvol),
            market_sector=float(market_score),news_score=news.get("score"),news_verified=bool(news.get("verified")),
            option_eligible=option_ok,risk_approved=risk_ok)
        result["score"]=decision.score; result["reasons"]+=list(decision.reasons)
        result["reasons"] += [trend15_reason,daily_reason,news.get("reason",""),option_reason,market.get("reason","")]
        if not trend_ok: result["reasons"].append("15m trend does not agree with the proposed direction.")
        if not daily_ok: result["reasons"].append("Previous completed daily trend does not agree.")
        if not market_ok: result["reasons"].append("NIFTY/VIX live market-context gate failed.")
        if not option_ok: result["reasons"].append("No fresh, two-sided V3 option quote with adequate one-lot depth.")
        if not risk_ok: result["reasons"].append("V2 release and rupee risk budgets are not approved/configured.")
        result["decision"]="SETUP WATCH — NOT TRADE READY"
        result["paper_entry_eligible"]=False
        result["option_stop_loss"]="NOT VALIDATED — pending actual option-premium walk-forward test"
        result["option_target"]="NOT VALIDATED — pending actual option-premium walk-forward test"
        result["quantity"]="NOT APPROVED — V2 risk budget is zero/unconfigured"
        result["max_loss_inr"]="NOT APPROVED"; result["risk_reward"]="NOT APPROVED"
        result["research_release_status"]="BLOCKED — verified news, historical OOS, option exit and paper risk gates not approved"
        result["identified_findings"]=_identified_findings(result,market)
        return result
    except Exception as exc:
        result["reasons"].append(f"Analysis failed closed: {type(exc).__name__}: {exc}")
        result["decision"]="NO TRADE"
        return result


def run_shadow_scan(now=None,settings=None):
    now=now or datetime.now(IST)
    if now.tzinfo is None: now=now.replace(tzinfo=IST)
    cfg=settings
    if cfg is None:
        from app.config import load_v2_settings
        cfg=load_v2_settings()
    store=ResearchStore(str(ROOT/"data"/"v2"/"research.db"))
    holidays=load_holidays(ROOT/"config"/f"nse_holidays_{now.year}.csv")
    state,reason=session_state(now,holidays)
    report={"generated_at":now.isoformat(),"mode":"LIVE_SIGNAL_ONLY","execution_mode":"PAPER_ONLY",
        "broker_order_enabled":False,"market_state":state,
        "session_reason":reason,"paper_orders_sent":False,"symbols":[]}
    if state!="OPEN":
        report["summary"]="NO TRADE — NSE single-stock derivatives session is not open."
        _write_report(report); return report
    clock=now.astimezone(IST).time().replace(tzinfo=None)
    before=datetime.strptime(cfg.get("strategy",{}).get("no_entry_before","09:30"),"%H:%M").time()
    after=datetime.strptime(cfg.get("strategy",{}).get("no_new_entry_after","14:45"),"%H:%M").time()
    if clock<before:
        report["market_state"]="OPENING_WAIT"; report["summary"]=f"WAIT — V2 analysis begins at {before:%H:%M} IST."
        _write_report(report); return report
    if clock>=after:
        report["market_state"]="ENTRY_WINDOW_CLOSED"; report["summary"]=f"NO NEW ENTRY — V2 entry window closed at {after:%H:%M} IST."
        _write_report(report); return report
    segment_status,segment_reason=_market_segment_status(store,now)
    report["nfo_feed_status"]=segment_status or "UNKNOWN"
    if segment_status!="NORMAL_OPEN":
        report["market_state"]="FEED_NOT_READY"
        report["summary"]=f"NO TRADE — derivatives segment not confirmed NORMAL_OPEN. {segment_reason}"
        _write_report(report); return report
    api=UpstoxClient(cfg.get("token","")); api._v2_symbol_keys={}
    market=_read_market_context(store,cfg,now); report["market_context"]=market
    for symbol_cfg in cfg.get("universe",[]):
        symbol=str(symbol_cfg.get("symbol","")).upper()
        if symbol not in UNIVERSE: continue
        result=analyse_symbol(api,symbol_cfg,cfg,market,now,holidays,store)
        result["market_context"]=market; report["symbols"].append(result)
    present={r["symbol"] for r in report["symbols"]}
    for symbol in UNIVERSE:
        if symbol not in present:
            report["symbols"].append({"symbol":symbol,"decision":"NO TRADE","directional_bias":"NO CLEAR BIAS",
                "reasons":["Symbol missing from V2 configuration/universe."],"paper_entry_eligible":False})
    report["symbols"].sort(key=lambda r:UNIVERSE.index(r["symbol"]))
    report["summary"]="V2 LIVE SIGNAL SCAN COMPLETE — live market-data detection; paper execution remains disabled and no broker orders are sent."
    _write_report(report)
    with store.connect() as con:
        con.executemany("INSERT INTO research_signals(symbol,signal_at,model,decision,score,payload) VALUES(?,?,?,?,?,?)",
            [(r["symbol"],report["generated_at"],"V2_HYBRID_SHADOW",r["decision"],r.get("score"),json.dumps(r,default=str))
             for r in report["symbols"]])
    return report


def _write_report(report):
    folder=ROOT/"data"/"v2"/"research"; folder.mkdir(parents=True,exist_ok=True)
    (folder/"live_signals_latest.json").write_text(json.dumps(report,indent=2,default=str),encoding="utf-8")
