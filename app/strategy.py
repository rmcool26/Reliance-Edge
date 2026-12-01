from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def _clock(value: str) -> time:
    h, m = [int(x) for x in value.split(":")[:2]]
    return time(h, m)


def strategy_agent(agents: dict, cfg: dict, market_open: bool, now: datetime | None = None) -> dict:
    now = now or datetime.now(IST)
    rules = cfg["strategy"]
    weights = rules["weights"]
    news = agents.get("news", {})
    tech = agents.get("technical", {})
    market = agents.get("market", {})
    funda = agents.get("fundamentals", {})
    dq = agents.get("data_quality", {})
    reasons = []

    # Pre-market is a directional scenario only; never generate an entry before the cash/FO session.
    if not market_open:
        pre_score = 0.55 * float(news.get("score", 0)) + 0.25 * float(funda.get("score", 0)) + 0.20 * float(tech.get("score", 0))
        bias = "BULLISH BIAS" if pre_score >= 0.20 else "BEARISH BIAS" if pre_score <= -0.20 else "NO CLEAR BIAS"
        return {"name":"Strategy & Signal Validator", "decision":"PRE-MARKET SCENARIO",
                "bias":bias,"score":round(pre_score,3),"entry_allowed":False,
                "reasons":["Market is not confirmed NORMAL_OPEN on NFO; this is not an entry signal."],
                "risk_state":"NOT_APPLICABLE"}

    if dq.get("status") != "ok" or float(dq.get("score",0)) < float(rules.get("minimum_data_quality",0.85)):
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":0,
                "entry_allowed":False,"reasons":["Data quality gate failed. Missing/stale data must never be converted into a trade."],
                "risk_state":"REJECTED_DATA_QUALITY"}

    if now.time() < _clock(rules.get("no_entry_before","09:30")):
        return {"name":"Strategy & Signal Validator", "decision":"WAIT", "score":0,
                "entry_allowed":False,"reasons":["Wait for the opening range to complete before considering an entry."],
                "risk_state":"TIME_GATE"}
    if now.time() >= _clock(rules.get("no_new_entry_after","14:45")):
        return {"name":"Strategy & Signal Validator", "decision":"NO NEW ENTRY", "score":0,
                "entry_allowed":False,"reasons":["New paper entries are disabled near the close; existing trades remain monitored."],
                "risk_state":"TIME_GATE"}

    if tech.get("status") != "ok":
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":0,
                "entry_allowed":False,"reasons":["Technical confirmation is unavailable."],"risk_state":"REJECTED_TECHNICAL"}

    available = {
        "news": news.get("score") if news.get("status") == "ok" else None,
        "technical": tech.get("score") if tech.get("status") == "ok" else None,
        "market": market.get("score") if market.get("status") in ("ok","partial") else None,
        "fundamentals": funda.get("score") if funda.get("status") == "ok" else None,
    }
    effective = {k: float(v) for k,v in available.items() if v is not None}
    total_w = sum(float(weights[k]) for k in effective)
    if total_w <= 0:
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":0,
                "entry_allowed":False,"reasons":["No directional evidence available."],"risk_state":"NO_EVIDENCE"}
    score = sum(float(weights[k]) * v for k,v in effective.items()) / total_w
    score = max(-1.0,min(1.0,score))
    threshold = float(rules.get("signal_threshold",0.58))
    tech_score = float(tech.get("score",0))
    news_score = float(news.get("score",0))
    if news.get("status") == "ok":
        reasons.extend([f"News agent score: {news_score:+.2f} from {news.get('count',0)} recent headlines."])
    else:
        reasons.append("No fresh directional company news: price-action signals are not described as news-led.")
    reasons.extend(tech.get("reasons",[])[:4])
    reasons.extend(market.get("reasons",[])[:3])
    reasons.extend(funda.get("reasons",[])[:2])

    if bool(rules.get("require_news_for_entry",False)) and (news.get("status") != "ok" or abs(news_score) < float(rules.get("minimum_news_score_abs",0.10))):
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":round(score,3),
                "entry_allowed":False,"reasons":reasons+["News catalyst requirement not met."],"risk_state":"NEWS_GATE"}

    candidate_side = None
    if score >= threshold and tech_score >= 0.35 and float(market.get("score",0)) > -0.25:
        candidate_side="CE"
    elif score <= -threshold and tech_score <= -0.35 and float(market.get("score",0)) < 0.25:
        candidate_side="PE"

    if candidate_side is None:
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":round(score,3),
                "entry_allowed":False,"reasons":reasons+["Combined score or technical confirmation did not clear the entry threshold."],
                "risk_state":"NO_CONFIRMED_SETUP"}

    # Option suitability is checked separately so directional conviction cannot override contract liquidity.
    option = agents.get("options", {})
    candidate = (option.get("by_type") or {}).get(candidate_side)
    if option.get("status") != "ok" or not candidate:
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":round(score,3),
                "entry_allowed":False,"reasons":reasons+["No liquid option contract passed spread, OI, volume and delta filters for the required direction."],
                "risk_state":"REJECTED_OPTION_QUALITY"}

    risk = (agents.get("risk", {}).get("by_type") or {}).get(candidate_side)
    if not risk or not risk.get("approved"):
        risk_reasons = (risk or {}).get("reasons", ["Risk Manager did not approve this contract."])
        return {"name":"Strategy & Signal Validator", "decision":"NO TRADE", "score":round(score,3),
                "entry_allowed":False,"reasons":reasons+list(risk_reasons),"risk_state":"REJECTED_RISK"}

    return {"name":"Strategy & Signal Validator", "decision":"BUY CE" if candidate_side=="CE" else "BUY PE",
            "score":round(score,3),"entry_allowed":True,"option":candidate,"risk":risk,
            "reasons":reasons+[f"Risk Manager approved one paper setup; premium exposure ₹{risk.get('premium_exposure_inr',0):,.2f}, planned stop amount ₹{risk.get('planned_stop_loss_inr',0):,.2f}.",
            "Direction and contract-quality gates passed. This is a paper signal, not a real order."],
            "risk_state":"PAPER_APPROVED"}
