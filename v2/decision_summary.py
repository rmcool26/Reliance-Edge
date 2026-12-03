from __future__ import annotations
from typing import Any


def build_overview_row(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize one V2 shadow result into a transparent, non-executable overview row."""
    pattern = item.get("pattern") or {}
    option = item.get("option") or {}
    news = item.get("news") or {}
    market = item.get("market_context") or {}
    underlying = item.get("underlying") or {}
    fundamentals = item.get("fundamentals") or {}
    technical = item.get("technical_context") or {}
    income = fundamentals.get("income_statement") or {}
    ratios = {str(x.get("name")):x for x in (fundamentals.get("key_ratios") or []) if isinstance(x,dict)}
    gates = item.get("gates") or {}
    direction = item.get("directional_bias") or "NO CLEAR BIAS"
    has_confirmed = bool(pattern and pattern.get("status") == "CONFIRMED" and direction in ("BULLISH", "BEARISH"))
    if item.get("scan_status") == "NOT_SCANNED":
        state = "NO CURRENT SCAN"
    elif item.get("paper_entry_eligible") and item.get("research_release_status") == "APPROVED":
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
        "Spot LTT": underlying.get("last_trade_time", "—"),
        "5m pattern": pattern.get("pattern", "—"),
        "Pattern bar": pattern.get("pattern_time", "—"),
        "Confirmed at": pattern.get("confirmation_at", "—"),
        "15m / Daily": f"{item.get('trend15_label','—')} / {item.get('daily_trend_label','—')}",
        "5m close / time": f"{technical.get('latest_5m_close','—')} / {technical.get('latest_5m_close_time','—')}",
        "VWAP / location": f"{technical.get('vwap','—')} / {technical.get('vwap_location','—')}",
        "EMA9 / EMA21": f"{technical.get('ema9','—')} / {technical.get('ema21','—')}",
        "Momentum / RVOL": f"{technical.get('ema_momentum','—')} / {technical.get('relative_volume','—')}",
        "Fundamental status": fundamentals.get("status","UNAVAILABLE"),
        "Fundamental bias": fundamentals.get("bias","INSUFFICIENT_DATA"),
        "Revenue change": (income.get("revenue") or {}).get("change_pct","—"),
        "Operating profit change": (income.get("operating_profit") or {}).get("change_pct","—"),
        "Net profit change": (income.get("net_profit") or {}).get("change_pct","—"),
        "P/E company / sector": f"{ratios.get('P/E',{}).get('company_value','—')} / {ratios.get('P/E',{}).get('sector_value','—')}",
        "ROE company / sector": f"{ratios.get('ROE',{}).get('company_value','—')} / {ratios.get('ROE',{}).get('sector_value','—')}",
        "News / source": news.get("title") or news.get("reason") or "No recent headline",
        "News publisher / time": f"{news.get('source','—')} / {news.get('published_at','—')}",
        "News event": news.get("event_class","UNCLASSIFIED"),
        "News direction / score": f"{news.get('direction','—')} / {news.get('score','—')}",
        "News status": ("PRIMARY SOURCE · RULE CLASSIFIED · NOT FACT-CHECKED" if news.get("primary_source_classified")
            else "PRIMARY SOURCE · UNCLASSIFIED" if news.get("source_domain_approved")
            else "EXTERNAL PUBLISHER · MANUAL REVIEW"),
        "NIFTY / VIX": f"{market.get('nifty','—')} / {market.get('vix','—')}",
        "Market status": market.get("reason", "Unavailable"),
        "Option contract": contract,
        "Instrument key": option.get("instrument_key", "—"),
        "Bid / Ask": quote,
        "Bid qty / Ask qty": f"{option.get('bid_qty','—')} / {option.get('ask_qty','—')}",
        "Spread": spread_text,
        "Volume / OI": f"{option.get('volume','—')} / {option.get('oi','—')}",
        "Delta / IV": f"{option.get('delta','—')} / {option.get('iv','—')}",
        "Entry reference ask": (
            f"₹{float(ask):,.2f} (V3 feed)" if ask is not None and option.get("live_feed_fresh")
            else f"₹{float(ask):,.2f} (REST discovery only)" if ask is not None else "—"
        ),
        "One-lot premium": premium_text,
        "Premium cap ₹": item.get("max_premium_budget_inr", "—"),
        "Daily loss cap ₹": item.get("daily_loss_budget_inr", "—"),
        "Quote captured": option.get("local_capture_at", "—"),
        "Quote basis": option.get("quote_timestamp_basis", "No contract quote"),
        "Entry trigger": item.get("entry_trigger") or trigger,
        "Spot invalidation": round(float(invalidation), 2) if invalidation is not None else "—",
        "Option SL": item.get("option_stop_loss") or "NOT VALIDATED",
        "Option target": item.get("option_target") or "NOT VALIDATED",
        "Qty": item.get("quantity") or "NOT APPROVED",
        "Max loss ₹": item.get("max_loss_inr") or "NOT APPROVED",
        "R:R": item.get("risk_reward") or "NOT APPROVED",
        "Alert expires": item.get("signal_expires_at") or "—",
        "Gate status": "BLOCKED" if not (item.get("paper_entry_eligible") and all(gates.values()) and gates) else "PAPER ONLY",
        "Reason": " | ".join(item.get("reasons") or [])[:500],
    }


def build_overview(items: list[dict[str, Any]]):
    import pandas as pd
    universe = ("RELIANCE", "HDFCBANK", "TMPV", "INFY", "DIVISLAB")
    by_symbol = {str(item.get("symbol", "")).upper(): item for item in items}
    rows = []
    for symbol in universe:
        item = by_symbol.get(symbol)
        if item is None:
            item = {
                "symbol": symbol,
                "directional_bias": "NO CLEAR BIAS",
                "scan_status": "NOT_SCANNED",
                "reasons": ["No V2 scan report for this stock in the current session."],
                "paper_entry_eligible": False,
            }
        rows.append(build_overview_row(item))
    return pd.DataFrame(rows)
