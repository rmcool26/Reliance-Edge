from __future__ import annotations
from typing import Any


def build_overview_row(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize one V2 shadow result into a transparent, non-executable overview row."""
    pattern = item.get("pattern") or {}
    option = item.get("option") or {}
    news = item.get("news") or {}
    market = item.get("market_context") or {}
    underlying = item.get("underlying") or {}
    gates = item.get("gates") or {}
    direction = item.get("directional_bias") or "NO CLEAR BIAS"
    has_confirmed = bool(pattern and pattern.get("status") == "CONFIRMED" and direction in ("BULLISH", "BEARISH"))
    if item.get("paper_entry_eligible") and item.get("research_release_status") == "APPROVED":
        state = "PAPER PLAN READY"
    elif has_confirmed:
        state = "SETUP WATCH — NOT APPROVED"
    else:
        state = "NO TRADE"
    spot = underlying.get("spot")
    bid, ask = option.get("bid"), option.get("ask")
    premium = option.get("premium_per_lot_inr")
    spread = option.get("spread_pct")
    if spread is not None:
        spread_text = f"{float(spread)*100:.2f}%"
    else:
        spread_text = "—"
    option_name = option.get("trading_symbol") or (
        f"{item.get('symbol')} {option.get('strike')} {option.get('option_type')} {option.get('expiry')}"
        if option else "—"
    )
    if option:
        contract = f"{option_name} | lot {option.get('lot_size','—')}"
        quote = f"{bid if bid is not None else '—'} / {ask if ask is not None else '—'}"
        premium_text = f"₹{float(premium):,.0f}" if premium is not None else "—"
    else:
        contract, quote, premium_text = "—", "—", "—"
    trigger = "5m pattern + next completed bar close" if has_confirmed else "No confirmed 5m setup"
    invalidation = pattern.get("invalidation_level")
    return {
        "Stock": item.get("symbol", "—"),
        "Decision": state,
        "Bias": direction,
        "Spot": round(float(spot), 2) if spot is not None else "—",
        "5m pattern": pattern.get("pattern", "—"),
        "15m / Daily": f"{item.get('trend15_label','—')} / {item.get('daily_trend_label','—')}",
        "News / source": news.get("title") or news.get("reason") or "No approved catalyst",
        "News status": "DOMAIN ONLY — not fact-verified" if news.get("source_domain_approved") else "NOT VERIFIED",
        "NIFTY / VIX": f"{market.get('nifty','—')} / {market.get('vix','—')}",
        "Option contract": contract,
        "Bid / Ask": quote,
        "Spread": spread_text,
        "One-lot premium": premium_text,
        "Quote basis": option.get("quote_timestamp_basis", "No contract quote"),
        "Entry trigger": item.get("entry_trigger") or trigger,
        "Spot invalidation": round(float(invalidation), 2) if invalidation is not None else "—",
        "Option SL": "NOT VALIDATED",
        "Option target": "NOT VALIDATED",
        "Qty": "NOT APPROVED",
        "Max loss ₹": "NOT APPROVED",
        "R:R": "NOT APPROVED",
        "Alert expires": item.get("signal_expires_at") or "—",
        "Gate status": "BLOCKED" if not (item.get("paper_entry_eligible") and all(gates.values()) and gates) else "PAPER ONLY",
        "Reason": " | ".join(item.get("reasons") or [])[:500],
    }


def build_overview(items: list[dict[str, Any]]):
    import pandas as pd
    return pd.DataFrame([build_overview_row(item) for item in items])
