from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
IST=ZoneInfo("Asia/Kolkata")
WATCHLIST=("RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB")


def _num(value):
    try:
        return float(value) if value is not None else None
    except (TypeError,ValueError):
        return None


def _ms_iso(value):
    if value in (None,"",0,"0"):
        return None
    try:
        n=int(value)
        if n>10_000_000_000:
            return datetime.fromtimestamp(n/1000,tz=timezone.utc).isoformat()
        if n>1_000_000_000:
            return datetime.fromtimestamp(n,tz=timezone.utc).isoformat()
    except (TypeError,ValueError,OverflowError,OSError):
        return None
    return None


def _parse_feed_message(message):
    if isinstance(message,(bytes,bytearray)):
        try: message=json.loads(message.decode("utf-8"))
        except Exception: return [],None,"unparsed_binary"
    elif isinstance(message,str):
        try: message=json.loads(message)
        except Exception: return [],None,"unparsed_text"
    if not isinstance(message,dict):
        return [],None,"unknown_message"
    current_ts=message.get("currentTs")
    kind=message.get("type","unknown")
    if kind=="market_info":
        return [],current_ts,kind
    records=[]
    for instrument_key,feed in (message.get("feeds") or {}).items():
        if not isinstance(feed,dict): continue
        wrapper=feed.get("fullFeed") or feed.get("firstLevelWithGreeks") or feed
        market=wrapper.get("marketFF") or wrapper.get("indexFF") or wrapper
        ltpc=market.get("ltpc") or wrapper.get("ltpc") or {}
        depth=(market.get("marketLevel") or {}).get("bidAskQuote") or []
        first=(wrapper.get("firstDepth") or market.get("firstDepth") or {})
        if depth:
            top=depth[0]
            bid=_num(top.get("bidP")); ask=_num(top.get("askP"))
            bid_qty=_num(top.get("bidQ")); ask_qty=_num(top.get("askQ"))
        else:
            bid=_num(first.get("bidP")); ask=_num(first.get("askP"))
            bid_qty=_num(first.get("bidQ")); ask_qty=_num(first.get("askQ"))
        greeks=market.get("optionGreeks") or wrapper.get("optionGreeks") or {}
        records.append({
            "instrument_key":instrument_key,
            "current_ts":_ms_iso(current_ts),
            "last_trade_time":_ms_iso(ltpc.get("ltt")),
            "ltp":_num(ltpc.get("ltp")),
            "close_price":_num(ltpc.get("cp")),
            "best_bid":bid,"best_ask":ask,"bid_qty":bid_qty,"ask_qty":ask_qty,
            "volume":_num(market.get("vtt") or wrapper.get("vtt")),
            "oi":_num(market.get("oi") or wrapper.get("oi")),
            "iv":_num(market.get("iv") or wrapper.get("iv")),
            "delta":_num(greeks.get("delta")),"gamma":_num(greeks.get("gamma")),
            "theta":_num(greeks.get("theta")),"vega":_num(greeks.get("vega")),
            "raw_payload":feed,
        })
    return records,current_ts,kind


def _discover_keys(api,settings,expiry_offset_days=1,wing_count=4):
    today=datetime.now(IST).date()
    keys={settings["app"]["nifty_key"],settings["app"]["india_vix_key"]}
    metadata={}
    instruments=[
        {"instrument_key":settings["app"]["nifty_key"],"symbol":"NIFTY50","instrument_role":"INDEX","trading_symbol":"NIFTY 50"},
        {"instrument_key":settings["app"]["india_vix_key"],"symbol":"INDIAVIX","instrument_role":"INDEX","trading_symbol":"INDIA VIX"},
    ]
    for item in settings.get("universe",[]):
        symbol=str(item.get("symbol","")).upper()
        if symbol not in WATCHLIST: continue
        rows=api.search_instrument(symbol,exchanges="NSE",segments="EQ",records=30)
        eq=next((r for r in rows if str(r.get("trading_symbol","")).upper()==symbol
                 and str(r.get("segment","")).upper()=="NSE_EQ" and r.get("instrument_key")),None)
        if not eq: raise RuntimeError(f"Could not resolve exact NSE_EQ mapping for {symbol}")
        underlying=eq["instrument_key"]; keys.add(underlying)
        instruments.append({"instrument_key":underlying,"symbol":symbol,"instrument_role":"UNDERLYING",
                            "trading_symbol":symbol})
        spot=float(api.quote(underlying).get("last_price") or 0)
        if spot<=0: raise RuntimeError(f"Invalid reference spot for {symbol}")
        contracts=api.option_contracts(underlying)
        expiries=sorted({str(c.get("expiry")) for c in contracts if c.get("expiry")})
        expiry=next((e for e in expiries if date.fromisoformat(e)>today+timedelta(days=expiry_offset_days)),None)
        if not expiry: raise RuntimeError(f"No eligible live expiry for {symbol}")
        expiry_contracts=[c for c in contracts if str(c.get("expiry"))==expiry and c.get("instrument_key")]
        strikes=sorted({float(c.get("strike_price")) for c in expiry_contracts if c.get("strike_price") is not None})
        nearest=sorted(strikes,key=lambda x:abs(x-spot))[:(2*wing_count+1)]
        selected=[c for c in expiry_contracts if float(c.get("strike_price") or 0) in nearest
                  and c.get("instrument_type") in ("CE","PE")]
        for contract in selected:
            keys.add(contract["instrument_key"])
            instruments.append({"instrument_key":contract["instrument_key"],"symbol":symbol,
                "instrument_role":"OPTION","trading_symbol":contract.get("trading_symbol"),
                "expiry":contract.get("expiry"),"strike":contract.get("strike_price"),
                "option_type":contract.get("instrument_type"),"lot_size":contract.get("lot_size")})
        metadata[symbol]={"underlying_key":underlying,"spot_reference":spot,"expiry":expiry,
                          "contracts_subscribed":len(selected),"strikes":sorted(nearest)}
    return sorted(keys),metadata,instruments


def main():
    p=argparse.ArgumentParser(description="V2 Upstox Market Data Feed V3 collector — market data only")
    p.add_argument("--wing-count",type=int,default=4,help="Number of strikes either side of ATM (plus nearest ATM)")
    args=p.parse_args()
    if args.wing_count<1 or args.wing_count>8: raise SystemExit("--wing-count must be between 1 and 8")
    logdir=ROOT/"logs"; logdir.mkdir(parents=True,exist_ok=True)
    logpath=logdir/f"v2_market_feed_{datetime.now(IST):%Y-%m-%d}.log"
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(),logging.FileHandler(logpath,encoding="utf-8")])
    log=logging.getLogger("v2-feed")
    from app.config import load_v2_settings
    from app.upstox import UpstoxClient
    from v2.market_calendar import load_holidays,session_state,seconds_until_open
    from v2.storage import ResearchStore
    settings=load_v2_settings()
    store=ResearchStore(str(ROOT/"data"/"v2"/"research.db"))
    holidays=load_holidays(ROOT/"config"/f"nse_holidays_{datetime.now(IST).year}.csv")
    while True:
        state,reason=session_state(datetime.now(IST),holidays)
        if state=="CLOSED":
            log.info("[session] feed not started: %s",reason); return
        if state=="OPEN": break
        log.info("[session] waiting for 09:15; %s",reason)
        time.sleep(min(30,seconds_until_open(datetime.now(IST))))
    api=UpstoxClient(settings["token"])
    keys,metadata,instruments=_discover_keys(api,settings,wing_count=args.wing_count)
    store.register_feed_instruments(instruments)
    log.info("[discovery] subscriptions=%s metadata=%s",len(keys),json.dumps(metadata))
    try:
        import upstox_client
    except ImportError as exc:
        raise SystemExit("Missing official Upstox SDK. Run: python -m pip install -r requirements.txt") from exc
    configuration=upstox_client.Configuration()
    configuration.access_token=settings["token"]
    api_client=upstox_client.ApiClient(configuration)
    streamer=upstox_client.MarketDataStreamerV3(api_client,keys,"full")
    subscribed=set(keys)

    def on_open(*_):
        log.info("[feed] websocket connected; awaiting market_info and snapshots")
        store.save_market_feed_event("CONNECTED","Market Data Feed V3 socket opened")

    def on_message(message,*_):
        try:
            records,current_ts,kind=_parse_feed_message(message)
            if kind=="market_info":
                store.save_market_feed_event("MARKET_INFO",json.dumps(message,default=str))
                log.info("[feed] market status received")
                return
            received=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            for row in records:
                row["received_at"]=received
            if records:
                store.save_market_feed_ticks(records)
                log.info("[feed] saved %s instrument updates",len(records))
        except Exception:
            log.exception("[feed] message processing error")

    def on_error(error,*_):
        log.error("[feed] error: %s",error)
        store.save_market_feed_event("ERROR",str(error))

    def on_close(*args_):
        log.warning("[feed] websocket closed: %s",args_)
        store.save_market_feed_event("CLOSED",str(args_))

    streamer.on("open",on_open)
    streamer.on("message",on_message)
    streamer.on("error",on_error)
    streamer.on("close",on_close)
    try:
        streamer.auto_reconnect(True,5,20)
    except Exception as exc:
        log.warning("[feed] auto-reconnect config unavailable: %s",exc)
    store.save_market_feed_event("STARTING",f"subscriptions={len(keys)}")
    log.info("[feed] starting MarketDataStreamerV3 full mode")
    feed_thread=threading.Thread(target=streamer.connect,name="upstox-v3-feed",daemon=True)
    feed_thread.start()
    next_recenter=time.monotonic()+300
    try:
        while True:
            now=datetime.now(IST)
            state,reason=session_state(now,holidays)
            if state=="CLOSED":
                log.info("[session] feed stop: %s",reason)
                break
            if not feed_thread.is_alive():
                log.error("[feed] SDK connection thread exited unexpectedly.")
                store.save_market_feed_event("THREAD_EXITED","Market Data Feed V3 connect thread exited.")
                break
            # Re-centre the subscribed option strikes every five minutes as spot moves.
            if time.monotonic() >= next_recenter:
                next_recenter=time.monotonic()+300
                try:
                    refreshed, refreshed_meta, refreshed_instruments = _discover_keys(api,settings,wing_count=args.wing_count)
                    store.register_feed_instruments(refreshed_instruments)
                    additions=sorted(set(refreshed)-subscribed)
                    if additions:
                        streamer.subscribe(additions,"full")
                        subscribed.update(additions)
                        log.info("[feed] added %s recentered instruments; total subscriptions=%s",
                                 len(additions),len(subscribed))
                        store.save_market_feed_event("SUBSCRIPTIONS_UPDATED",
                            json.dumps({"added":len(additions),"total":len(subscribed),"metadata":refreshed_meta}))
                except Exception as refresh_error:
                    log.exception("[feed] strike refresh failed; existing subscriptions retained: %s",refresh_error)
            time.sleep(1)
    except KeyboardInterrupt:
        log.warning("[feed] Ctrl+C — disconnecting")
    finally:
        try: streamer.disconnect()
        except Exception: pass
        feed_thread.join(timeout=8)
        store.save_market_feed_event("STOPPED","Market feed collector stopped")


if __name__=="__main__":
    main()
