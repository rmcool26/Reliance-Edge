from __future__ import annotations
from datetime import date, datetime
from zoneinfo import ZoneInfo
import math

IST = ZoneInfo("Asia/Kolkata")


def _num(v):
    try: return float(v)
    except (TypeError, ValueError): return None


def market_agent(nifty: dict | None, vix: dict | None) -> dict:
    score = 0.0; reasons=[]
    def pct(q):
        if not q: return None
        price = _num(q.get("last_price")); ohlc=q.get("ohlc") or {}
        prev = _num(ohlc.get("close"))
        if price is None or prev in (None,0): return None
        return (price/prev-1)*100
    n_pct, v_pct = pct(nifty), pct(vix)
    if n_pct is not None:
        if n_pct > 0.25: score += 0.55; reasons.append(f"NIFTY 50 positive ({n_pct:.2f}%)")
        elif n_pct < -0.25: score -= 0.55; reasons.append(f"NIFTY 50 negative ({n_pct:.2f}%)")
        else: reasons.append(f"NIFTY 50 range-bound ({n_pct:.2f}%)")
    if v_pct is not None:
        if v_pct > 5: score -= 0.25; reasons.append(f"India VIX rising ({v_pct:.1f}%) — volatility risk elevated")
        elif v_pct < -5: score += 0.10; reasons.append(f"India VIX easing ({v_pct:.1f}%)")
    return {"name":"Market Context Agent", "status":"ok" if n_pct is not None else "partial",
            "score":max(-1,min(1,score)),"nifty_change_pct":n_pct,"vix_change_pct":v_pct,"reasons":reasons}


def fundamentals_agent(income: dict | None, ratios: list[dict] | None) -> dict:
    data = (income or {}).get("data") or {}
    categories = {str(x.get("category")): x.get("history") or [] for x in data.get("income_statement", [])}
    metrics, score, evidence = {}, 0.0, []
    for cat, weight in (("revenue",0.25),("operating_profit",0.35),("net_profit",0.40)):
        hist=categories.get(cat) or []
        if hist:
            change = _num(str(hist[0].get("change", "")).replace("%",""))
            if change is not None:
                metrics[cat+"_growth_pct"] = change
                score += weight * (1 if change > 0 else -1 if change < 0 else 0) * min(1,abs(change)/15)
                evidence.append(f"{cat.replace('_',' ').title()} latest reported change {change:+.2f}%")
    ratio_map={str(x.get("name")):x for x in (ratios or [])}
    roe = ratio_map.get("ROE")
    if roe:
        try:
            company=float(str(roe.get("company_value","")).replace("%",""))
            sector=float(str(roe.get("sector_value","")).replace("%",""))
            metrics["roe_company_pct"]=company; metrics["roe_sector_pct"]=sector
            if sector: score += 0.15 * (1 if company >= sector else -1)
            evidence.append(f"ROE {company:.2f}% vs sector {sector:.2f}%")
        except Exception: pass
    status="ok" if metrics else "unavailable"
    return {"name":"Fundamentals Agent", "status":status,"score":max(-1,min(1,score)),"metrics":metrics,
            "reasons":evidence or ["Fundamentals not available; treated as neutral, not fabricated."]}


def _entry_for(expiry: str, spot: float) -> int:
    return 0


def option_agent(chain: list[dict], spot: float, expiry: str, cfg: dict, direction: str | None = None) -> dict:
    rules=cfg["strategy"]
    candidates=[]
    for row in chain or []:
        strike=_num(row.get("strike_price"))
        for opt_type, key, sign in (("CE","call_options",1),("PE","put_options",-1)):
            option=row.get(key) or {}
            md=option.get("market_data") or {}
            greeks=option.get("option_greeks") or {}
            inst=option.get("instrument_key")
            ltp=_num(md.get("ltp")); bid=_num(md.get("bid_price")); ask=_num(md.get("ask_price"))
            vol=_num(md.get("volume")) or 0; oi=_num(md.get("oi")) or 0
            delta=_num(greeks.get("delta")); iv=_num(greeks.get("iv"))
            if direction and direction != opt_type: continue
            bid_qty=_num(md.get("bid_qty")) or 0
            ask_qty=_num(md.get("ask_qty")) or 0
            # Reject crossed/empty top-of-book quotes rather than treating them as executable.
            if (not inst or strike is None or ltp is None or bid is None or ask is None
                    or ltp <= 0 or bid <= 0 or ask <= 0 or ask < bid
                    or bid_qty <= 0 or ask_qty <= 0):
                continue
            spread=(ask-bid)/((ask+bid)/2) if (ask+bid)>0 else 99
            if vol < float(rules.get("minimum_option_volume",100)): continue
            if oi < float(rules.get("minimum_option_oi",1000)): continue
            if spread > float(rules.get("maximum_spread_pct",0.025)): continue
            abs_delta=abs(delta) if delta is not None else None
            if abs_delta is not None and not (float(rules.get("preferred_delta_min",0.35)) <= abs_delta <= float(rules.get("preferred_delta_max",0.65))):
                continue
            if abs_delta is None: continue
            # Quality ranking: delta near 0.50, tight spread, healthy activity.
            quality=(1-abs(abs_delta-0.50))*0.45 + max(0,1-spread/0.05)*0.35 + min(1,math.log1p(vol)/10)*0.10 + min(1,math.log1p(oi)/15)*0.10
            candidates.append({"option_type":opt_type,"instrument_key":inst,"trading_symbol":option.get("trading_symbol"),
                "strike":strike,"expiry":expiry,"ltp":ltp,"bid":bid,"ask":ask,"spread_pct":spread,
                "volume":int(vol),"oi":int(oi),"bid_qty":int(bid_qty),"ask_qty":int(ask_qty),
                "delta":delta,"iv":iv,"lot_size":option.get("lot_size"),"quality":quality})
    if not candidates:
        return {"name":"Options Selection Agent","status":"no_eligible_contract","candidate":None,
                "reason":"No near-ATM contract passed the configured volume, OI, spread and delta filters."}
    candidates.sort(key=lambda x:x["quality"], reverse=True)
    by_type = {}
    for side in ("CE", "PE"):
        side_rows = [x for x in candidates if x["option_type"] == side]
        if side_rows:
            by_type[side] = side_rows[0]
    selected = by_type.get(direction) if direction else (candidates[0] if candidates else None)
    return {"name":"Options Selection Agent","status":"ok" if by_type else "no_eligible_contract",
            "candidate":selected,"by_type":by_type,"candidate_count":len(candidates),
            "reason":"Selected by delta proximity, spread and liquidity; OI is not treated as directional proof."}


def data_quality_agent(spot: dict, candles: list, chain: list, now: datetime | None = None) -> dict:
    now=now or datetime.now(IST)
    price=_num(spot.get("last_price"))
    age_sec=None
    rawts=spot.get("timestamp") or spot.get("last_trade_time")
    if rawts is not None:
        try:
            raw_text=str(rawts).strip()
            if raw_text.replace(".","",1).isdigit():
                epoch=float(raw_text)
                if epoch > 10_000_000_000: epoch /= 1000.0
                from datetime import timezone
                ts=datetime.fromtimestamp(epoch, tz=timezone.utc)
            else:
                ts=datetime.fromisoformat(raw_text.replace("Z","+00:00"))
                if ts.tzinfo is None: ts=ts.replace(tzinfo=IST)
            age_sec=(now-ts.astimezone(IST)).total_seconds()
        except Exception:
            age_sec=None
    candle_age_sec = None
    if candles:
        try:
            candle_ts = datetime.fromisoformat(str(candles[-1][0]).replace("Z", "+00:00"))
            if candle_ts.tzinfo is None:
                candle_ts = candle_ts.replace(tzinfo=IST)
            candle_age_sec = (now - candle_ts.astimezone(IST)).total_seconds()
        except Exception:
            candle_age_sec = None
    checks={"spot_price_present":price is not None and price>0,
            "spot_timestamp_fresh":age_sec is not None and -5 <= age_sec <= 120,
            "candles_present":len(candles or [])>=25,
            "latest_candle_fresh":candle_age_sec is not None and -300 <= candle_age_sec <= 900,
            "option_chain_present":len(chain or [])>0}
    score=sum(bool(v) for v in checks.values())/max(1,len(checks))
    return {"name":"Data Quality Agent","status":"ok" if score>=0.85 else "degraded",
            "score":score,"checks":checks,"spot_age_seconds":age_sec,
            "latest_candle_age_seconds":candle_age_sec}


def risk_agent(options: dict, cfg: dict) -> dict:
    """Pre-trade premium exposure and planned loss for long-option paper entries."""
    paper = cfg.get("paper", {})
    assumed_lots = int(paper.get("assumed_lots", 1))
    max_lots = int(paper.get("max_lots", 1))
    stop_pct = float(paper.get("stop_loss_pct", 0.20))
    target_pct = float(paper.get("target_pct", 0.35))
    exposure_cap = float(paper.get("max_premium_per_trade_inr", 0) or 0)
    by_type = {}
    for side, candidate in (options.get("by_type") or {}).items():
        try:
            ask = float(candidate.get("ask") or 0)
            lot_size = int(candidate.get("lot_size") or 0)
            quantity = lot_size * assumed_lots
            premium = ask * quantity
            planned_loss = premium * stop_pct
            planned_gain = premium * target_pct
            reasons = []
            approved = True
            if ask <= 0 or lot_size <= 0:
                approved = False; reasons.append("Missing executable ask or lot-size metadata.")
            if assumed_lots < 1 or assumed_lots > max_lots:
                approved = False; reasons.append(f"Lot count {assumed_lots} exceeds configured paper limit ({max_lots}).")
            if exposure_cap > 0 and premium > exposure_cap:
                approved = False; reasons.append(f"Premium exposure ₹{premium:,.0f} exceeds configured cap ₹{exposure_cap:,.0f}.")
            if approved:
                reasons.append("Long-option exposure calculated; paper size is capped at the configured lot count.")
            by_type[side] = {"approved":approved,"quantity":quantity,"premium_exposure_inr":round(premium,2),
                "planned_stop_loss_inr":round(planned_loss,2),"planned_target_gain_inr":round(planned_gain,2),
                "assumed_lots":assumed_lots,"max_lots":max_lots,"reasons":reasons}
        except (TypeError, ValueError, OverflowError) as exc:
            by_type[side] = {"approved":False,"reasons":[f"Risk calculation failed: {type(exc).__name__}"]}
    return {"name":"Risk Manager","status":"ok" if by_type else "no_candidate",
            "by_type":by_type,"policy":"Long premium only; no option writing; paper lots only."}
