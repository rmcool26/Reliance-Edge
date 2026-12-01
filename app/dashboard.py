from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from app.config import load_settings
from app.storage import Store

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(
    page_title="RELIANCE Edge — Multi-Stock Desk",
    page_icon="📈",
    layout="wide",
)

cfg = load_settings()
store = Store(cfg["db_path_abs"])
universe = cfg.get("universe") or [{"symbol": cfg.get("app", {}).get("symbol", "RELIANCE"), "name": "Reliance Industries"}]
symbols = [str(x.get("symbol", "")).upper() for x in universe if x.get("symbol")]
name_map = {str(x.get("symbol", "")).upper(): x.get("name", x.get("symbol")) for x in universe}

st.title("RELIANCE Edge Intelligence")
st.caption("Multi-stock option-buying decision desk · Upstox read-only market data · Paper trading only")
st.caption("Every symbol receives the same News, Fundamentals, Market, Technical, Options, Strategy, Risk and Data Quality analysis.")


def _snapshot_age_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=IST)
        return (datetime.now(IST) - parsed.astimezone(IST)).total_seconds()
    except (TypeError, ValueError):
        return None


def _agent_row(label: str, payload: dict | None) -> dict:
    payload = payload or {}
    reasons = payload.get("reasons") or []
    reason = payload.get("reason")
    if not reason and reasons:
        reason = "; ".join(str(x) for x in reasons[:2])
    score = payload.get("score")
    if score is None and payload.get("candidate"):
        score = payload["candidate"].get("quality")
    return {
        "Agent / Module": label,
        "Status": payload.get("status") or payload.get("risk_state") or "—",
        "Score": score,
        "Finding": reason or payload.get("decision") or "—",
    }


def _render_symbol(symbol: str, snap: dict | None):
    if not snap:
        st.warning(f"{symbol}: no report has been saved yet. Start the multi-stock engine and keep its terminal open.")
        return

    company = snap.get("company_name") or name_map.get(symbol, symbol)
    market_status = str(snap.get("market_status", "UNKNOWN")).upper()
    market_open = market_status in ("NORMAL_OPEN", "OPEN")
    age = _snapshot_age_seconds(snap.get("ts"))
    is_stale = age is None or age > 90
    strategy = snap.get("strategy") or {}
    decision = strategy.get("decision", snap.get("decision", "NO TRADE"))
    score = strategy.get("score", snap.get("score"))

    st.subheader(f"{company} ({symbol})")
    if snap.get("error"):
        st.error(f"Data / universe error: {snap['error']}")
    if not market_open:
        st.info(f"MARKET CLOSED / PRE-MARKET · NFO status: {market_status}. Latest saved scenario only; no new paper entry.")
    elif is_stale:
        st.warning("Market is open, but this symbol's snapshot is stale. Do not treat it as a live signal.")
    else:
        st.success("LIVE SESSION · NFO market open and this symbol's snapshot is fresh.")

    m1, m2, m3, m4 = st.columns(4)
    spot, nifty, vix = snap.get("spot"), snap.get("nifty"), snap.get("vix")
    m1.metric(f"{symbol} spot", f"₹{spot:,.2f}" if isinstance(spot, (int, float)) else "—")
    m2.metric("NIFTY 50", f"{nifty:,.2f}" if isinstance(nifty, (int, float)) else "—")
    m3.metric("India VIX", f"{vix:.2f}" if isinstance(vix, (int, float)) else "—")
    m4.metric("NFO Market", market_status)

    age_label = f"{age:.0f}s ago" if age is not None and age >= 0 else "unknown age"
    st.caption(f"Last engine update: {snap.get('ts', '—')} ({age_label}) · {snap.get('source', 'Upstox / free news sources')} · PAPER ONLY")

    if decision in ("BUY CE", "BUY PE") and market_open and not is_stale:
        st.success(f"{decision} — paper signal only · composite score {score}")
    elif decision == "PRE-MARKET SCENARIO" or not market_open:
        st.info(f"PRE-MARKET / CLOSED-SESSION SCENARIO: {strategy.get('bias', 'NO CLEAR BIAS')} · no executable entry")
    elif decision in ("WAIT", "NO NEW ENTRY"):
        st.warning(f"{decision} · score {score if score is not None else '—'}")
    else:
        st.info(f"{decision} · score {score if score is not None else '—'}")

    left, right = st.columns([1.15, 1])
    with left:
        st.markdown("#### Agent-wise analysis")
        rows = [
            _agent_row("News & Catalyst Agent", snap.get("news")),
            _agent_row("Fundamentals Agent", snap.get("fundamentals")),
            _agent_row("Market Context Agent", snap.get("market")),
            _agent_row("Technical Analysis Agent", snap.get("technical")),
            _agent_row("Options Selection Agent", snap.get("options")),
            _agent_row("Strategy & Signal Validator", snap.get("strategy")),
            _agent_row("Risk Manager", snap.get("risk")),
            _agent_row("Data Quality Monitor", snap.get("data_quality")),
        ]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    with right:
        st.markdown("#### Selected option (if eligible)")
        opt = strategy.get("option") or {}
        if opt:
            st.write(f"**{opt.get('trading_symbol') or opt.get('option_type', '')}**")
            x1, x2, x3 = st.columns(3)
            x1.metric("Bid", f"₹{opt.get('bid', 0):.2f}")
            x2.metric("Ask", f"₹{opt.get('ask', 0):.2f}")
            x3.metric("Delta", f"{opt.get('delta', 0):.2f}")
            st.caption(
                f"Expiry {opt.get('expiry')} · Strike {opt.get('strike')} · IV {opt.get('iv')} · "
                f"OI {opt.get('oi')} · Volume {opt.get('volume')} · Spread {opt.get('spread_pct', 0) * 100:.2f}%"
            )
            risk = strategy.get("risk") or {}
            if risk:
                r1, r2, r3 = st.columns(3)
                r1.metric("Premium exposure", f"₹{risk.get('premium_exposure_inr', 0):,.0f}")
                r2.metric("Planned stop amount", f"₹{risk.get('planned_stop_loss_inr', 0):,.0f}")
                r3.metric("Planned target amount", f"₹{risk.get('planned_target_gain_inr', 0):,.0f}")
        else:
            candidate = (snap.get("options") or {}).get("candidate")
            if candidate:
                st.write(f"Candidate observed: **{candidate.get('trading_symbol') or candidate.get('option_type')}**")
                st.caption("Candidate only; it is not an approved entry until Strategy and Risk both pass.")
            else:
                st.write("No contract passed liquidity, spread and delta filters.")
        st.markdown("#### Why this decision?")
        for reason in strategy.get("reasons", []):
            st.write(f"• {reason}")

    st.markdown(f"#### Latest {symbol} news")
    headlines = (snap.get("news") or {}).get("headlines") or []
    if headlines:
        news_df = pd.DataFrame([{
            "Published": x.get("published_at"), "Sentiment": x.get("sentiment"),
            "Score": x.get("score"), "Source": x.get("source"),
            "Headline": x.get("title"), "Source link": x.get("url"),
        } for x in headlines])
        st.dataframe(news_df, width="stretch", hide_index=True,
                     column_config={"Source link": st.column_config.LinkColumn("Source link")})
    else:
        st.caption("No fresh company-specific headline found in the latest scan.")

    active = store.open_trade(symbol)
    st.markdown("#### Paper position")
    if active:
        st.warning(
            f"OPEN PAPER: {active.get('side')} · {active.get('trading_symbol')} · "
            f"entry ₹{active.get('entry_price')} · stop ₹{active.get('stop_price')} · "
            f"target ₹{active.get('target_price')} · qty {active.get('quantity')}"
        )
        paper = snap.get("paper") or {}
        if paper.get("unrealized_gross_pnl") is not None:
            st.metric("Unrealised gross P&L (indicative)", f"₹{paper['unrealized_gross_pnl']:.2f}")
    else:
        paper = snap.get("paper") or {}
        st.caption(f"No open paper position for {symbol}. State: {paper.get('status', 'flat')}.")

    trades = store.trades(100, symbol)
    if trades:
        st.markdown("#### Paper trade journal")
        trade_df = pd.DataFrame(trades)
        show = [c for c in ["opened_at", "closed_at", "state", "side", "trading_symbol", "entry_price",
                "exit_price", "stop_price", "target_price", "quantity", "gross_pnl", "net_pnl", "close_reason"] if c in trade_df.columns]
        st.dataframe(trade_df[show], width="stretch", hide_index=True)
        st.download_button(f"Download {symbol} paper journal CSV", trade_df.to_csv(index=False).encode("utf-8"),
                           f"{symbol.lower()}_paper_journal.csv", "text/csv")

    with st.expander("Technical snapshot and raw data health"):
        st.json({"technical": snap.get("technical"), "options": snap.get("options"),
                 "data_quality": snap.get("data_quality"), "fundamentals": snap.get("fundamentals"),
                 "risk": snap.get("risk"), "market_status": snap.get("market_status")})


@st.fragment(run_every=10)
def live_dashboard():
    snapshots = store.latest_snapshots(symbols)
    if not snapshots:
        st.warning("Dashboard server is running, but no multi-stock engine snapshots have been saved yet.")
        st.info("Start start_all.bat and keep the engine window open. The dashboard remains available when markets are closed.")
        return

    # Cross-symbol overview.
    st.markdown("### V1 watchlist overview")
    overview = []
    for symbol in symbols:
        snap = snapshots.get(symbol) or {}
        strategy = snap.get("strategy") or {}
        option = strategy.get("option") or (snap.get("options") or {}).get("candidate") or {}
        age = _snapshot_age_seconds(snap.get("ts"))
        overview.append({
            "Symbol": symbol,
            "Company": name_map.get(symbol, symbol),
            "Spot": snap.get("spot"),
            "Decision": snap.get("decision", "WAITING"),
            "Bias": strategy.get("bias", "—"),
            "Score (not probability)": strategy.get("score", snap.get("score")),
            "Option candidate": option.get("trading_symbol") or "—",
            "NFO status": snap.get("market_status", "UNKNOWN"),
            "Snapshot age (sec)": round(age, 0) if age is not None else None,
        })
    overview_df = pd.DataFrame(overview)
    st.dataframe(overview_df, width="stretch", hide_index=True)

    open_positions = store.open_trades()
    if open_positions:
        st.markdown("### Portfolio paper positions")
        st.dataframe(pd.DataFrame(open_positions), width="stretch", hide_index=True)
    else:
        st.caption("Portfolio paper positions: flat. V1 is configured for one open position across the entire stock universe.")

    st.markdown("### Individual stock reports")
    tabs = st.tabs(symbols)
    for tab, symbol in zip(tabs, symbols):
        with tab:
            _render_symbol(symbol, snapshots.get(symbol))


live_dashboard()
