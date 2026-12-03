from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

import pandas as pd

from app.upstox import UpstoxClient
from v2.features import enrich_ohlcv
from v2.market_calendar import IST, load_holidays, session_state
from v2.patterns import detect_patterns
from v2.research_strategy import model_signal
from v2.storage import ResearchStore

ROOT = Path(__file__).resolve().parents[1]
UNIVERSE = ("RELIANCE", "HDFCBANK", "TMPV", "INFY", "DIVISLAB")
OFFICIAL_DOMAINS = {
    "RELIANCE": {"ril.com"},
    "HDFCBANK": {"hdfcbank.com"},
    "TMPV": {"tatamotors.com"},
    "INFY": {"infosys.com"},
    "DIVISLAB": {"divislabs.com"},
}
EXCHANGE_DOMAINS = {"nseindia.com", "bseindia.com"}
POSITIVE = {"approved", "wins", "award", "record", "growth", "profit", "contract", "order", "acquisition", "upgrade", "launch", "expansion", "strong"}
NEGATIVE = {"fraud", "probe", "penalty", "fine", "downgrade", "loss", "decline", "fall", "resign", "default", "recall", "ban", "investigation", "weak"}


def _timestamp(value):
    if value in (None, "", 0, "0"):
        return None
    try:
        num = float(value)
        if num > 10_000_000_000:
            return datetime.fromtimestamp(num / 1000, tz=timezone.utc).astimezone(IST)
        if num > 1_000_000_000:
            return datetime.fromtimestamp(num, tz=timezone.utc).astimezone(IST)
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt.astimezone(IST)
    except ValueError:
        return None


def _candles_frame(rows):
    if not rows:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    if not {"ts", "open", "high", "low", "close"}.issubset(df.columns):
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume", "oi"][:len(rows[0])])
    if "volume" not in df:
        df["volume"] = 0
    return df[["ts", "open", "high", "low", "close", "volume"]]


def _completed(df, minutes, now):
    if df.empty:
        return df
    x = df.copy()
    x["ts"] = pd.to_datetime(x.ts, utc=True, errors="coerce")
    x = x.dropna(subset=["ts"])
    cutoff = pd.Timestamp(now.astimezone(timezone.utc))
    x = x[x.ts + pd.Timedelta(minutes=minutes) <= cutoff]
    return x.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)


def _trend(frame):
    if len(frame) < 55:
        return 0, "Insufficient completed bars for EMA20/EMA50"
    x = enrich_ohlcv(frame)
    row = x.iloc[-1]
    if pd.isna(row.ema20) or pd.isna(row.ema50):
        return 0, "EMA context unavailable"
    if row.close > row.ema20 > row.ema50:
        return 1, "Bullish: close > EMA20 > EMA50"
    if row.close < row.ema20 < row.ema50:
        return -1, "Bearish: close < EMA20 < EMA50"
    return 0, "No aligned EMA trend"


def _news_evidence(api, symbol, now):
    try:
        items = api.market_news(api._v2_symbol_keys[symbol])
    except Exception as exc:
        return {"verified": False, "source_domain_approved": False, "score": None, "title": None, "source": None,
                "published_at": None, "reason": f"News retrieval failed: {type(exc).__name__}: {exc}"}
    allowed = OFFICIAL_DOMAINS.get(symbol, set()) | EXCHANGE_DOMAINS
    candidates = []
    for item in items:
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        published = _timestamp(item.get("published_at"))
        if not title or not url or published is None:
            continue
        age = (now - published).total_seconds()
        host = (urlparse(url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        official = any(host == d or host.endswith("." + d) for d in allowed)
        if not official or age < 0 or age > 6 * 3600:
            continue
        words = set((title + " " + str(item.get("summary") or "")).lower().replace("/", " ").split())
        pos = sum(1 for w in POSITIVE if w in words)
        neg = sum(1 for w in NEGATIVE if w in words)
        score = 0.0 if pos == neg else (0.65 if pos > neg else -0.65)
        if score:
            candidates.append((published, score, title, item.get("source"), url))
    if not candidates:
        return {"verified": False, "source_domain_approved": False, "score": None, "title": None, "source": None,
                "published_at": None, "reason": "No recent (6h), directionally classifiable company/exchange-origin headline."}
    published, score, title, source, url = max(candidates, key=lambda x: x[0])
    return {"verified": False, "source_domain_approved": True, "score": score, "title": title, "source": source,
            "published_at": published.isoformat(), "url": url,
            "reason": "Issuer/exchange-domain headline found. Domain provenance is not factual verification or a validated catalyst classification; news gate remains BLOCKED."}


def _select_option(api, symbol, underlying_key, side, spot, cfg, today):
    contracts = api.option_contracts(underlying_key)
    expiries = sorted({str(c.get("expiry")) for c in contracts if c.get("expiry")})
    expiry = next((e for e in expiries if date.fromisoformat(e) > today + timedelta(days=1)), None)
    if not expiry:
        return None, "No suitable expiry beyond the one-day expiry avoidance window."
    chain = api.option_chain(underlying_key, expiry)
    preferred_field = "call_options" if side == "BULLISH" else "put_options"
    dmin = float(cfg.get("strategy", {}).get("preferred_delta_min", 0.35))
    dmax = float(cfg.get("strategy", {}).get("preferred_delta_max", 0.65))
    min_vol = int(cfg.get("strategy", {}).get("minimum_option_volume", 100))
    min_oi = int(cfg.get("strategy", {}).get("minimum_option_oi", 1000))
    max_spread = float(cfg.get("strategy", {}).get("maximum_spread_pct", 0.025))
    choices = []
    for row in chain:
        opt = row.get(preferred_field) or {}
        md = opt.get("market_data") or {}
        greeks = opt.get("option_greeks") or {}
        bid, ask = md.get("bid_price"), md.get("ask_price")
        try:
            bid, ask = float(bid), float(ask)
            delta = float(greeks.get("delta"))
            volume, oi = int(md.get("volume") or 0), int(md.get("oi") or 0)
            bid_qty, ask_qty = int(md.get("bid_qty") or 0), int(md.get("ask_qty") or 0)
            strike = float(row.get("strike_price"))
        except (TypeError, ValueError):
            continue
        abs_delta = abs(delta)
        spread = (ask - bid) / ask if ask > 0 else 999
        if bid <= 0 or ask <= bid or spread > max_spread or volume < min_vol or oi < min_oi:
            continue
        if not dmin <= abs_delta <= dmax:
            continue
        key = opt.get("instrument_key")
        if not key:
            continue
        lot = next((int(c.get("lot_size")) for c in contracts
                    if c.get("instrument_key") == key and c.get("lot_size")), None)
        if not lot:
            continue
        if ask_qty < lot or bid_qty < lot:
            continue
        premium = ask * lot
        choices.append((abs(strike - spot), spread, {
            "trading_symbol": opt.get("trading_symbol"), "instrument_key": key,
            "expiry": expiry, "strike": strike, "option_type": "CE" if side == "BULLISH" else "PE",
            "bid": bid, "ask": ask, "bid_qty": bid_qty, "ask_qty": ask_qty,
            "spread_pct": spread, "delta": delta, "volume": volume, "oi": oi,
            "lot_size": lot, "premium_per_lot_inr": round(premium, 2),
            "iv": greeks.get("iv"), "theta": greeks.get("theta"), "gamma": greeks.get("gamma"),
            "vega": greeks.get("vega"),
        }))
    if not choices:
        return None, "No contract passed bid/ask, spread, volume, OI, delta and one-lot top-of-book quantity filters."
    return min(choices, key=lambda x: (x[0], x[1]))[2], "Nearest eligible near-ATM contract."


def _read_market_context(api, cfg, now):
    app = cfg.get("app", {})
    try:
        nifty = api.quote(app["nifty_key"])
        vix = api.quote(app["india_vix_key"])
    except Exception as exc:
        return {"available": False, "score": 0, "reason": f"NIFTY/VIX quote unavailable: {type(exc).__name__}: {exc}"}
    nifty_ltt = _timestamp(nifty.get("last_trade_time") or nifty.get("timestamp"))
    vix_ltt = _timestamp(vix.get("last_trade_time") or vix.get("timestamp"))
    if not nifty_ltt or not vix_ltt:
        return {"available": False, "score": 0, "reason": "NIFTY/VIX last-trade timestamps unavailable."}
    if (now - nifty_ltt).total_seconds() > 90 or (now - vix_ltt).total_seconds() > 90:
        return {"available": False, "score": 0, "reason": "NIFTY/VIX quote is older than 90 seconds."}
    nprice = float(nifty.get("last_price") or 0)
    prev = (nifty.get("ohlc") or {}).get("close")
    vix_value = float(vix.get("last_price") or 0)
    if not nprice or not prev or not vix_value:
        return {"available": False, "score": 0, "reason": "NIFTY/VIX price fields incomplete."}
    score = 1 if nprice > float(prev) else -1 if nprice < float(prev) else 0
    if vix_value >= 25:
        score = 0
    return {"available": True, "score": score, "nifty": nprice, "nifty_prev_close": float(prev),
            "vix": vix_value, "nifty_ltt": nifty_ltt.isoformat(), "vix_ltt": vix_ltt.isoformat(),
            "reason": "NIFTY intraday direction and VIX regime available; sector-index confirmation not included."}


def analyse_symbol(api, symbol_cfg, cfg, market, now, holidays):
    symbol = str(symbol_cfg.get("symbol", "")).upper()
    name = symbol_cfg.get("name", symbol)
    result = {"symbol": symbol, "company": name, "decision": "NO TRADE",
              "directional_bias": "NO CLEAR BIAS", "candidate": None, "score": None,
              "pattern": None, "news": None, "option": None, "gates": {}, "reasons": [],
              "underlying": None, "trend15_label": "UNAVAILABLE", "daily_trend_label": "UNAVAILABLE",
              "entry_trigger": "NOT AVAILABLE", "option_stop_loss": None, "option_target": None,
              "quantity": None, "max_loss_inr": None, "risk_reward": None,
              "paper_entry_eligible": False, "signal_expires_at": None}
    try:
        exact = api.search_instrument(symbol, exchanges="NSE", segments="EQ", records=30)
        equity = next((r for r in exact if str(r.get("trading_symbol", "")).upper() == symbol
                       and str(r.get("segment", "")).upper() == "NSE_EQ"), None)
        if not equity:
            result["reasons"].append("Exact NSE equity instrument mapping unavailable.")
            return result
        key = equity["instrument_key"]
        api._v2_symbol_keys[symbol] = key
        stock_quote = api.quote(key)
        stock_ltt = _timestamp(stock_quote.get("last_trade_time") or stock_quote.get("timestamp"))
        if not stock_ltt or (now - stock_ltt).total_seconds() < -5 or (now - stock_ltt).total_seconds() > 90:
            result["reasons"].append("Underlying quote missing or older than 90 seconds.")
            result["gates"]["underlying_quote_fresh"] = False
            return result
        spot = float(stock_quote.get("last_price") or 0)
        if spot <= 0:
            result["reasons"].append("Underlying spot quote invalid.")
            return result
        result["underlying"] = {"spot": spot, "last_trade_time": stock_ltt.isoformat(), "quote_source": "Upstox REST; timestamp parsed from underlying quote"}
        start = now.date() - timedelta(days=28)
        daily_start = now.date() - timedelta(days=180)
        raw5 = api.candles_range(key, start, now.date(), interval=5)
        raw15 = api.candles_range(key, start, now.date(), interval=15)
        endq = quote(key, safe="")
        daily_payload = api.get(f"/v3/historical-candle/{endq}/days/1/{now.date().isoformat()}/{daily_start.isoformat()}")
        rawd = (daily_payload.get("data") or {}).get("candles") or []
        b5 = _completed(_candles_frame(raw5), 5, now)
        b15 = _completed(_candles_frame(raw15), 15, now)
        bd = _candles_frame(rawd)
        if b5.empty or b15.empty or bd.empty:
            result["reasons"].append("Insufficient completed 5m/15m/daily candles.")
            return result
        local5 = b5[pd.to_datetime(b5.ts, utc=True).dt.tz_convert(IST).dt.date == now.date()].reset_index(drop=True)
        if len(b5) < 60 or len(b15) < 55 or len(bd) < 55 or local5.empty:
            result["reasons"].append("Insufficient history or no completed 5m candle in today's session.")
            result["gates"]["history"] = False
            return result
        events = [e for e in detect_patterns(local5) if e.status == "CONFIRMED" and e.direction in ("BULLISH", "BEARISH")]
        fresh_events = []
        for event in events:
            confirmation_bar_open = _timestamp(event.confirmation_time)
            confirmed_at = confirmation_bar_open + timedelta(minutes=5) if confirmation_bar_open else None
            if confirmed_at and 0 <= (now - confirmed_at).total_seconds() <= 10 * 60:
                fresh_events.append(event)
        if not fresh_events:
            result["reasons"].append("No directional candlestick pattern confirmed by the immediately following completed 5m bar in the last 10 minutes.")
            result["gates"]["pattern"] = False
            return result
        event = fresh_events[-1]
        direction = event.direction
        result["directional_bias"] = direction
        pattern_payload = event.to_dict()
        confirmation_bar_open = _timestamp(event.confirmation_time)
        pattern_payload["confirmation_at"] = (confirmation_bar_open + timedelta(minutes=5)).isoformat() if confirmation_bar_open else None
        result["pattern"] = pattern_payload
        trend15, trend15_reason = _trend(b15)
        result["trend15_label"] = trend15_reason
        daily_frame = bd.copy()
        daily_frame["ts"] = pd.to_datetime(daily_frame.ts, utc=True, errors="coerce")
        daily_frame = daily_frame[pd.to_datetime(daily_frame.ts, utc=True).dt.tz_convert(IST).dt.date < now.date()]
        daily_trend, daily_reason = _trend(daily_frame) if len(daily_frame) >= 55 else (0, "Insufficient completed daily history")
        result["daily_trend_label"] = daily_reason
        latest5 = enrich_ohlcv(b5).iloc[-1]
        latest5_open = pd.to_datetime(latest5.ts, utc=True).to_pydatetime()
        latest5_close = latest5_open + timedelta(minutes=5)
        latest5_close_ist = latest5_close.astimezone(IST)
        if (now - latest5_close_ist).total_seconds() < -2 or (now - latest5_close_ist).total_seconds() > 10 * 60:
            result["reasons"].append("Latest completed 5m candle is missing or older than 10 minutes.")
            result["gates"]["five_minute_candle_fresh"] = False
            return result
        result["underlying"]["latest_5m_close_time"] = latest5_close_ist.isoformat()
        price_loc = 1 if latest5.close > latest5.vwap else -1 if latest5.close < latest5.vwap else 0
        momentum = 1 if latest5.ema9 > latest5.ema21 and latest5.close > latest5.ema9 else -1 if latest5.ema9 < latest5.ema21 and latest5.close < latest5.ema9 else 0
        relvol = min(1.0, max(0.0, (float(latest5.relative_volume) - 0.8) / 1.0)) if pd.notna(latest5.relative_volume) else 0.0
        news = _news_evidence(api, symbol, now)
        result["news"] = news
        option, option_reason = _select_option(api, symbol, key, direction, spot, cfg, now.date())
        if option is not None:
            option["local_capture_at"] = now.isoformat()
            option["quote_timestamp_basis"] = "REST response capture time only; per-contract exchange quote time unavailable"
        result["option"] = option
        result["candidate"] = "CE candidate (watch only)" if direction == "BULLISH" else "PE candidate (watch only)"
        result["entry_trigger"] = "Next completed 5m confirmation already observed; no entry until live V3 quote and all release gates pass."
        event_confirmation_open = _timestamp(event.confirmation_time)
        event_confirmed_at = event_confirmation_open + timedelta(minutes=5) if event_confirmation_open else None
        result["signal_expires_at"] = (event_confirmed_at + timedelta(minutes=10)).isoformat() if event_confirmed_at else None
        paper = cfg.get("paper", {})
        risk_cfg = cfg.get("risk", {})
        release_cfg = cfg.get("release", {})
        max_premium = float(risk_cfg.get("max_premium_per_trade_inr") or paper.get("max_premium_per_trade_inr") or 0)
        max_daily_loss = float(risk_cfg.get("max_daily_loss_inr") or paper.get("max_daily_loss_inr") or 0)
        result["max_premium_budget_inr"] = max_premium
        result["daily_loss_budget_inr"] = max_daily_loss
        research_approved = bool(release_cfg.get("research_approved", False))
        paper_signal_enabled = bool(release_cfg.get("paper_entry_enabled", False))
        option_ok = bool(option and max_premium > 0 and option["premium_per_lot_inr"] <= max_premium)
        risk_ok = bool(paper.get("enabled") and max_premium > 0 and max_daily_loss > 0
                        and int(paper.get("max_open_positions") or 0) >= 1
                        and int(paper.get("max_entries_per_day") or 0) >= 1)
        market_score = float(market.get("score", 0)) if market.get("available") else 0.0
        market_ok = bool(market.get("available") and market_score * (1 if direction == "BULLISH" else -1) >= 0
                         and (market.get("vix", 99) < 25))
        daily_ok = daily_trend * (1 if direction == "BULLISH" else -1) > 0
        trend_ok = trend15 * (1 if direction == "BULLISH" else -1) > 0
        news_ok = bool(news.get("verified") and news.get("score") is not None
                       and news["score"] * (1 if direction == "BULLISH" else -1) >= 0.15)
        result["gates"] = {"pattern": True, "trend15": trend_ok, "daily_trend": daily_ok,
            "verified_news": news_ok, "market_context": market_ok, "option_liquidity": bool(option),
            "premium_budget": bool(option and max_premium > 0 and option["premium_per_lot_inr"] <= max_premium),
            "daily_risk_budget": max_daily_loss > 0, "research_approved": research_approved,
            "paper_entry_switch": paper_signal_enabled}
        decision = model_signal("V2_HYBRID", direction=direction, pattern=event,
            trend15=float(trend15), price_location=float(price_loc), vwap_momentum=float(momentum),
            relative_volume=float(relvol), market_sector=float(market_score),
            news_score=news.get("score"), news_verified=bool(news.get("verified")),
            option_eligible=bool(option), risk_approved=risk_ok)
        result["score"] = decision.score
        result["reasons"] += list(decision.reasons)
        result["reasons"] += [trend15_reason, daily_reason, news.get("reason", ""),
                             option_reason, market.get("reason", "")]
        if not trend_ok: result["reasons"].append("15m trend conflicts with the confirmed 5m pattern.")
        if not daily_ok: result["reasons"].append("Previous completed daily trend does not align.")
        if not market_ok: result["reasons"].append("NIFTY/VIX market-context gate failed.")
        if not risk_ok: result["reasons"].append("Risk limits are not configured; maximum premium and daily loss must be positive INR amounts.")
        result["decision"] = "SETUP WATCH — NOT TRADE READY"
        # V2 has no approved paper-position executor; no paper entry or broker order can be sent.
        result["paper_entry_eligible"] = False
        result["paper_signal_enabled"] = paper_signal_enabled
        result["option_stop_loss"] = "NOT VALIDATED — no options premium exit model approved"
        result["option_target"] = "NOT VALIDATED — no options premium exit model approved"
        result["quantity"] = "NOT APPROVED — risk budget not configured"
        result["max_loss_inr"] = "NOT APPROVED"
        result["risk_reward"] = "NOT APPROVED"
        result["research_release_status"] = "BLOCKED — V2 historical and option-premium acceptance gates not approved"
        return result
    except Exception as exc:
        result["reasons"].append(f"Analysis failed closed: {type(exc).__name__}: {exc}")
        result["decision"] = "NO TRADE"
        return result


def run_shadow_scan(now=None, settings=None):
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    cfg = settings
    if cfg is None:
        from app.config import load_settings
        cfg = load_settings()
    holidays = load_holidays(ROOT / "config" / f"nse_holidays_{now.year}.csv")
    state, reason = session_state(now, holidays)
    report = {"generated_at": now.isoformat(), "mode": "SHADOW_ONLY", "market_state": state,
              "session_reason": reason, "paper_orders_sent": False, "symbols": []}
    if state != "OPEN":
        report["summary"] = "NO TRADE — derivatives regular session is not open."
        _write_report(report)
        return report
    clock = now.astimezone(IST).time().replace(tzinfo=None)
    if clock < datetime.strptime("09:30", "%H:%M").time():
        report["market_state"] = "OPENING_WAIT"
        report["summary"] = "WAIT — opening-range filter: V2 analysis begins at 09:30 IST."
        _write_report(report)
        return report
    if clock >= datetime.strptime("14:45", "%H:%M").time():
        report["market_state"] = "ENTRY_WINDOW_CLOSED"
        report["summary"] = "NO NEW ENTRY — V2 entry window closes at 14:45 IST."
        _write_report(report)
        return report
    api = UpstoxClient(cfg.get("token", ""))
    api._v2_symbol_keys = {}
    market = _read_market_context(api, cfg, now)
    for symbol_cfg in cfg.get("universe", []):
        symbol = str(symbol_cfg.get("symbol", "")).upper()
        if symbol not in UNIVERSE:
            continue
        result = analyse_symbol(api, symbol_cfg, cfg, market, now, holidays)
        result["market_context"] = market
        report["symbols"].append(result)
    report["summary"] = "SHADOW ANALYSIS COMPLETE — no paper or broker orders are placed."
    _write_report(report)
    store = ResearchStore(str(ROOT / "data" / "v2" / "research.db"))
    with store.connect() as con:
        con.executemany("INSERT INTO research_signals(symbol,signal_at,model,decision,score,payload) VALUES(?,?,?,?,?,?)",
            [(r["symbol"], report["generated_at"], "V2_HYBRID_SHADOW", r["decision"],
              r.get("score"), json.dumps(r, default=str)) for r in report["symbols"]])
    return report


def _write_report(report):
    folder = ROOT / "data" / "v2" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "live_signals_latest.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
