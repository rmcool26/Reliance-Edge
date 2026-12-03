from __future__ import annotations
from typing import Any


def _identified_text(item:dict[str,Any])->str:
    findings=item.get("identified_findings") or []
    if not findings:
        news=item.get("news") or {}
        if news.get("title"):
            findings=[f"News {news.get('event_class','UNCLASSIFIED')}: {news['title']}"]
        elif item.get("reasons"):
            findings=[str(item["reasons"][0])]
    return " | ".join(str(x) for x in findings)[:260] if findings else "No fresh pattern/news catalyst identified"


def build_overview_row(item:dict[str,Any])->dict[str,Any]:
    """Compact V1-style row; detailed evidence remains available in the stock expander."""
    p5=item.get("pattern") or {}
    entry_candidate=item.get("entry_pattern_candidate") or {}
    p15=item.get("analysis_pattern") or {}
    option=item.get("option") or {}
    news=item.get("news") or {}
    underlying=item.get("underlying") or {}
    technical=item.get("technical_context") or {}
    market=item.get("market_context") or {}
    fundamentals=item.get("fundamentals") or {}
    gates=item.get("gates") or {}
    direction=item.get("directional_bias") or "NO CLEAR BIAS"
    confirmed5=bool(p5 and p5.get("status")=="CONFIRMED" and p5.get("direction")==direction)
    if item.get("scan_status")=="NOT_SCANNED":
        decision="NO CURRENT SCAN"
    elif item.get("paper_entry_eligible") and item.get("research_release_status")=="APPROVED":
        decision="PAPER PLAN READY"
    elif confirmed5:
        decision="SETUP WATCH"
    else:
        decision="NO TRADE"

    spot=underlying.get("spot")
    spot_text=f"{float(spot):,.2f}" if spot is not None else "—"
    trend15=item.get("trend15_label","—")
    analysis_pattern=(f"{p15.get('pattern')} {p15.get('direction')}" if p15 else "No recent 15m candle pattern")
    analysis_text=f"{trend15} · {analysis_pattern}"
    if confirmed5:
        entry_text=f"{p5.get('pattern')} confirmed {p5.get('confirmation_at','—')}"
    elif entry_candidate:
        entry_text=f"{entry_candidate.get('pattern')} {entry_candidate.get('direction')} · {entry_candidate.get('status')} (not entry-ready)"
    else:
        entry_text="Waiting for aligned 5m next-bar confirmation"

    identified=_identified_text(item)
    option_name=option.get("trading_symbol")
    if not option_name and option.get("strike") is not None:
        option_name=f"{item.get('symbol')} {option.get('strike')} {option.get('option_type','')} {option.get('expiry','')}"
    if option_name:
        option_text=f"{option_name} · lot {option.get('lot_size','—')}"
    else:
        option_text="—"
    bid,ask=option.get("bid"),option.get("ask")
    quote_text=f"{bid if bid is not None else '—'} / {ask if ask is not None else '—'}"
    if option.get("live_feed_fresh"):
        quote_text+=f" · {option.get('feed_age_seconds','—')}s"
    elif option:
        quote_text+=" · stale/unverified"
    feed_age=underlying.get("feed_age_seconds")
    feed_text=f"{float(feed_age):.1f}s" if feed_age is not None else "—"
    block_reasons=item.get("reasons") or []
    why="; ".join(str(x) for x in block_reasons[:2])[:220] if block_reasons else "All observed checks recorded"

    # Detailed fields are retained for the expander/export, while the dashboard only renders
    # the compact columns listed in MINIMAL_OVERVIEW_COLUMNS.
    income=fundamentals.get("income_statement") or {}
    ratios={str(x.get("name")):x for x in (fundamentals.get("key_ratios") or []) if isinstance(x,dict)}
    spread=option.get("spread_pct")
    invalidation=p5.get("invalidation_level")
    return {
        "Stock":item.get("symbol","—"),
        "Decision":decision,
        "Direction":direction,
        "Spot":spot_text,
        "15m Analysis":analysis_text,
        "5m Entry":entry_text,
        "Identified finding":identified,
        "Option contract":option_text,
        "Bid / Ask":quote_text,
        "Feed age":feed_text,
        "Why / gate":why,
        "15m / Daily":f"{item.get('trend15_label','—')} / {item.get('daily_trend_label','—')}",
        "5m close / time":f"{technical.get('latest_5m_close','—')} / {technical.get('latest_5m_close_time','—')}",
        "VWAP / location":f"{technical.get('vwap','—')} / {technical.get('vwap_location','—')}",
        "Momentum / RVOL":f"{technical.get('ema_momentum','—')} / {technical.get('relative_volume','—')}",
        "Option SL":item.get("option_stop_loss") or "NOT VALIDATED",
        "Option target":item.get("option_target") or "NOT VALIDATED",
        "Gate status":"BLOCKED" if not (item.get("paper_entry_eligible") and all(gates.values()) and gates) else "PAPER ONLY",
        "Spot LTT":underlying.get("last_trade_time","—"),
        "15m pattern":p15.get("pattern","—"),
        "5m pattern":p5.get("pattern","—"),
        "Pattern confirmation":p5.get("confirmation_at","—"),
        "Daily trend":item.get("daily_trend_label","—"),
        "5m close":technical.get("latest_5m_close","—"),
        "5m close time":technical.get("latest_5m_close_time","—"),
        "VWAP":technical.get("vwap","—"),
        "VWAP location":technical.get("vwap_location","—"),
        "EMA9":technical.get("ema9","—"),
        "EMA21":technical.get("ema21","—"),
        "EMA momentum":technical.get("ema_momentum","—"),
        "Relative volume":technical.get("relative_volume","—"),
        "Fundamental status":fundamentals.get("status","UNAVAILABLE"),
        "Fundamental bias":fundamentals.get("bias","INSUFFICIENT_DATA"),
        "Revenue change":(income.get("revenue") or {}).get("change_pct","—"),
        "Operating profit change":(income.get("operating_profit") or {}).get("change_pct","—"),
        "Net profit change":(income.get("net_profit") or {}).get("change_pct","—"),
        "P/E company / sector":f"{ratios.get('P/E',{}).get('company_value','—')} / {ratios.get('P/E',{}).get('sector_value','—')}",
        "ROE company / sector":f"{ratios.get('ROE',{}).get('company_value','—')} / {ratios.get('ROE',{}).get('sector_value','—')}",
        "News headline":news.get("title") or "—",
        "News source":news.get("source") or "—",
        "News URL":news.get("url") or "—",
        "News published":news.get("published_at") or "—",
        "News event":news.get("event_class","UNCLASSIFIED"),
        "News direction":news.get("direction","UNASSESSED"),
        "News verified":bool(news.get("verified")),
        "NIFTY":market.get("nifty","—"),
        "India VIX":market.get("vix","—"),
        "Option instrument key":option.get("instrument_key","—"),
        "Expiry":option.get("expiry","—"),
        "Strike":option.get("strike","—"),
        "Option type":option.get("option_type","—"),
        "Lot size":option.get("lot_size","—"),
        "Bid quantity":option.get("bid_qty","—"),
        "Ask quantity":option.get("ask_qty","—"),
        "Spread %":round(float(spread)*100,2) if spread is not None else "—",
        "Volume":option.get("volume","—"),
        "OI":option.get("oi","—"),
        "Delta":option.get("delta","—"),
        "IV":option.get("iv","—"),
        "Entry reference ask":ask if option.get("live_feed_fresh") else "—",
        "One-lot premium INR":option.get("premium_per_lot_inr","—"),
        "Entry trigger":item.get("entry_trigger","—"),
        "Spot invalidation":invalidation if invalidation is not None else "—",
        "Option SL":item.get("option_stop_loss") or "NOT VALIDATED",
        "Option target":item.get("option_target") or "NOT VALIDATED",
        "Qty":item.get("quantity") or "NOT APPROVED",
        "Max loss INR":item.get("max_loss_inr") or "NOT APPROVED",
        "Risk reward":item.get("risk_reward") or "NOT APPROVED",
        "Alert expires":item.get("signal_expires_at") or "—",
        "Gate status":"BLOCKED" if not (item.get("paper_entry_eligible") and all(gates.values()) and gates) else "PAPER ONLY",
    }


MINIMAL_OVERVIEW_COLUMNS=[
    "Stock","Decision","Direction","Spot","15m Analysis","5m Entry",
    "Identified finding","Option contract","Bid / Ask","Feed age","Why / gate"
]


def build_overview(items:list[dict[str,Any]]):
    import pandas as pd
    universe=("RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB")
    by_symbol={str(item.get("symbol","")).upper():item for item in items}
    rows=[]
    for symbol in universe:
        item=by_symbol.get(symbol)
        if item is None:
            item={"symbol":symbol,"directional_bias":"NO CLEAR BIAS","scan_status":"NOT_SCANNED",
                  "reasons":["No V2 scan report for this stock in the current session."],
                  "paper_entry_eligible":False}
        rows.append(build_overview_row(item))
    return pd.DataFrame(rows)
