from __future__ import annotations
import argparse, logging, sys, time
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
IST=ZoneInfo("Asia/Kolkata")


def configure_logging():
    log_dir=ROOT/"logs"; log_dir.mkdir(parents=True,exist_ok=True)
    path=log_dir/f"v2_option_archive_{datetime.now(IST):%Y-%m-%d}.log"
    logging.basicConfig(level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(),logging.FileHandler(path,encoding="utf-8")])
    return logging.getLogger("v2-option-archive")


def resolve_symbol(api,symbol):
    rows=api.search_instrument(symbol,exchanges="NSE",segments="EQ",records=30)
    return next((r for r in rows if str(r.get("trading_symbol","")).upper()==symbol.upper()
                 and str(r.get("segment","")).upper()=="NSE_EQ" and r.get("instrument_key")),None)


def choose_expiry(contracts,today):
    expiries=sorted({str(x.get("expiry")) for x in contracts if x.get("expiry")})
    for value in expiries:
        try:
            if (date.fromisoformat(value)-today).days>1: return value
        except ValueError:
            continue
    return None


def normalise_timestamp(value):
    if value in (None,"",0,"0"):
        return None
    try:
        number=float(value)
        if number>10_000_000_000:
            return datetime.fromtimestamp(number/1000,tz=timezone.utc).astimezone(IST).isoformat()
        if number>1_000_000_000:
            return datetime.fromtimestamp(number,tz=timezone.utc).astimezone(IST).isoformat()
    except (TypeError,ValueError,OverflowError,OSError):
        pass
    try:
        parsed=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if parsed.tzinfo is None:
            parsed=parsed.replace(tzinfo=IST)
        return parsed.astimezone(IST).isoformat()
    except ValueError:
        return None


def finalize_archive(log, day=None):
    try:
        from scripts.backup_option_archive_v2 import export_and_backup
        result=export_and_backup(day or datetime.now(IST).date().isoformat())
        log.info("[archive-finalize] %s",result)
    except Exception:
        log.exception("[archive-finalize] failed; source SQLite DB remains intact")


def main():
    p=argparse.ArgumentParser(description="Market-hours-aware V2 Upstox option-chain archive (research only)")
    p.add_argument("--symbols",nargs="*",default=None)
    p.add_argument("--interval",type=float,default=30.0)
    p.add_argument("--once",action="store_true",help="Capture one cycle, subject to the market-hours gate")
    p.add_argument("--no-market-hours",action="store_true",help="Diagnostic override; captures outside session. Do not use for research collection.")
    p.add_argument("--holiday-file",default=str(ROOT/"config"/"nse_holidays_2026.csv"))
    args=p.parse_args()
    if args.interval<10:
        raise SystemExit("Use --interval >= 10 seconds; respect Upstox rate limits.")
    log=configure_logging()
    from app.config import load_settings
    from app.upstox import UpstoxClient
    from v2.storage import ResearchStore
    from v2.market_calendar import load_holidays,session_state,seconds_until_open
    cfg=load_settings(); api=UpstoxClient(cfg["token"])
    universe=cfg.get("universe",[])
    wanted={x.upper() for x in args.symbols} if args.symbols else None
    items=[x for x in universe if not wanted or str(x.get("symbol","")).upper() in wanted]
    holidays=load_holidays(args.holiday_file)
    today=datetime.now(IST).date()
    if not args.no_market_hours:
        initial_state, initial_reason=session_state(datetime.now(IST),holidays)
        if initial_state=="CLOSED":
            log.info("[session] no collection started: %s",initial_reason)
            return
    resolved=[]
    for item in items:
        symbol=str(item.get("symbol","")).upper()
        try:
            equity=resolve_symbol(api,symbol)
            if not equity: raise RuntimeError("Exact NSE_EQ instrument mapping not found")
            contracts=api.option_contracts(equity["instrument_key"])
            expiry=choose_expiry(contracts,today)
            if not expiry: raise RuntimeError("No option expiry beyond one-day avoidance window")
            resolved.append((symbol,equity["instrument_key"],expiry))
            log.info("[resolve] %s: %s expiry=%s contracts=%s",symbol,equity["instrument_key"],expiry,len(contracts))
        except Exception as exc:
            log.exception("[resolve] %s unavailable: %s",symbol,exc)
    if not resolved:
        raise SystemExit("No symbols resolved; check Upstox token and V1 universe config.")
    store=ResearchStore(str(ROOT/"data"/"v2"/"research.db"))
    log.info("[start] symbols=%s interval=%ss mode=%s session=09:15-15:45 IST",
             ",".join(x[0] for x in resolved),args.interval,
             "DIAGNOSTIC_OVERRIDE" if args.no_market_hours else "NSE_SESSION_ONLY")
    was_interrupted=False
    try:
        while True:
            now=datetime.now(IST)
            if not args.no_market_hours:
                state,reason=session_state(now,holidays)
                if state=="CLOSED":
                    log.info("[session] collector stopped: %s",reason)
                    break
                if state=="WAIT":
                    if args.once:
                        log.info("[session] no capture: %s. Run during 09:15-15:45 IST.",reason)
                        break
                    wait=min(30.0,seconds_until_open(now))
                    log.info("[session] waiting for market open; next check in %.0fs",wait)
                    time.sleep(wait)
                    continue
            cycle_start=time.monotonic()
            captured=0
            for symbol,underlying,expiry in resolved:
                if not args.no_market_hours:
                    state,reason=session_state(datetime.now(IST),holidays)
                    if state!="OPEN":
                        log.info("[session] stopping symbol loop: %s",reason)
                        break
                try:
                    chain=api.option_chain(underlying,expiry)
                    capture_at=datetime.now(IST)
                    try:
                        underlying_quote=api.quote(underlying)
                    except Exception as quote_error:
                        underlying_quote={}
                        log.warning("[%s] underlying reference quote unavailable: %s",symbol,quote_error)
                    spot=underlying_quote.get("last_price")
                    if spot is None and chain:
                        spot=chain[0].get("underlying_spot_price")
                    underlying_ltt=normalise_timestamp(underlying_quote.get("last_trade_time") or underlying_quote.get("timestamp"))
                    for row in chain:
                        row.setdefault("expiry",expiry)
                    state_now,_=session_state(capture_at,holidays)
                    session_label="DIAGNOSTIC_OVERRIDE" if args.no_market_hours else ("REST_REGULAR_SESSION" if state_now=="OPEN" else "OUTSIDE_SESSION_DIAGNOSTIC")
                    saved=store.save_option_quotes(symbol,capture_at.isoformat(timespec="milliseconds"),
                        chain,spot,underlying_ltt,session_label)
                    captured+=saved
                    log.info("[%s] archived=%s contracts capture=%s spot=%s underlying_ltt=%s",
                        symbol,saved,capture_at.isoformat(timespec="seconds"),spot,underlying_ltt or "unavailable")
                except Exception as exc:
                    log.exception("[%s] cycle error: %s",symbol,exc)
            if args.once:
                break
            if not args.no_market_hours:
                state,reason=session_state(datetime.now(IST),holidays)
                if state=="CLOSED":
                    log.info("[session] regular collection ended: %s",reason)
                    break
            elapsed=time.monotonic()-cycle_start
            time.sleep(max(1.0,args.interval-elapsed))
    except KeyboardInterrupt:
        was_interrupted=True
        log.warning("[stop] Ctrl+C received; stopping cleanly and finalizing the day's archive.")
    finally:
        finalize_archive(log,datetime.now(IST).date().isoformat())
    if was_interrupted:
        log.info("[stop] interrupted by user; no data was deleted.")


if __name__=="__main__":
    main()
