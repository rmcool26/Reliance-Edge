from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

IST = ZoneInfo("Asia/Kolkata")
st.set_page_config(page_title="RELIANCE Edge — Remote Desk", page_icon="📈", layout="wide")


def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "") or os.getenv(name, "")).strip()
    except Exception:
        return str(os.getenv(name, "")).strip()


def authenticate() -> None:
    password = secret("DASHBOARD_PASSWORD")
    if not password:
        st.error("DASHBOARD_PASSWORD is missing from Streamlit Community Cloud → App settings → Secrets.")
        st.stop()
    if not st.session_state.get("edge_authenticated", False):
        st.title("RELIANCE Edge Intelligence")
        st.caption("Private remote dashboard · Read-only · Paper trading only")
        entered = st.text_input("Dashboard password", type="password")
        if st.button("Unlock dashboard", type="primary"):
            if entered and entered == password:
                st.session_state["edge_authenticated"] = True
                st.rerun()
            st.error("Incorrect password")
        st.stop()


def load_snapshots() -> list[dict]:
    url = secret("SUPABASE_URL").rstrip("/")
    key = secret("SUPABASE_SECRET_KEY") or secret("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        st.error("SUPABASE_URL and SUPABASE_SECRET_KEY (or legacy SUPABASE_SERVICE_ROLE_KEY) must be configured in Streamlit secrets.")
        st.stop()
    try:
        response = requests.get(
            f"{url}/rest/v1/edge_latest_snapshots",
            params={"select": "symbol,payload,updated_at", "order": "symbol.asc"},
            headers={"apikey": key, **({} if key.startswith("sb_secret_") else {"Authorization": f"Bearer {key}"})},
            timeout=12,
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        st.error(f"Remote snapshot read failed: {type(exc).__name__}: {exc}")
        st.stop()


def snapshot_age(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=IST)
        return (datetime.now(IST) - parsed.astimezone(IST)).total_seconds()
    except (TypeError, ValueError):
        return None


def render_agent_table(snap: dict) -> None:
    labels = [
        ("News & Catalyst Agent", "news"),
        ("Fundamentals Agent", "fundamentals"),
        ("Market Context Agent", "market"),
        ("Technical Analysis Agent", "technical"),
        ("Options Selection Agent", "options"),
        ("Strategy & Signal Validator", "strategy"),
        ("Risk Manager", "risk"),
        ("Data Quality Monitor", "data_quality"),
    ]
    rows = []
    for label, key in labels:
        item = snap.get(key) or {}
        reasons = item.get("reasons") or []
        finding = item.get("reason") or "; ".join(str(x) for x in reasons[:2]) or item.get("decision") or "—"
        rows.append({"Agent / Module": label, "Status": item.get("status") or item.get("risk_state") or "—",
                     "Score": item.get("score"), "Finding": finding})
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def render_symbol(symbol: str, snap: dict, synced_at: str | None) -> None:
    strategy = snap.get("strategy") or {}
    status = str(snap.get("market_status", "UNKNOWN")).upper()
    age = snapshot_age(snap.get("ts"))
    stale = age is None or age > 90
    decision = strategy.get("decision") or snap.get("decision") or "NO TRADE"
    st.subheader(f"{snap.get('company_name') or symbol} ({symbol})")
    if status not in ("NORMAL_OPEN", "OPEN"):
        st.info(f"MARKET CLOSED / PRE-MARKET · NFO: {status}. Latest saved scenario only; no new paper entry.")
    elif stale:
        st.warning(f"Market is open, but this snapshot is stale ({age:.0f}s)." if age is not None else "Snapshot timestamp unavailable; treat as stale.")
    else:
        st.success("LIVE SESSION · Recent market snapshot · PAPER ONLY")
    a, b, c, d = st.columns(4)
    spot, nifty, vix = snap.get("spot"), snap.get("nifty"), snap.get("vix")
    a.metric(f"{symbol} spot", f"₹{spot:,.2f}" if isinstance(spot, (int, float)) else "—")
    b.metric("NIFTY 50", f"{nifty:,.2f}" if isinstance(nifty, (int, float)) else "—")
    c.metric("India VIX", f"{vix:.2f}" if isinstance(vix, (int, float)) else "—")
    d.metric("NFO market", status)
    st.caption(f"Engine timestamp: {snap.get('ts', '—')} · Cloud synced: {synced_at or '—'} · PAPER ONLY")
    if decision in ("BUY CE", "BUY PE") and status in ("NORMAL_OPEN", "OPEN") and not stale:
        st.success(f"{decision} · paper signal only · score {strategy.get('score', snap.get('score'))} (not a probability)")
    else:
        st.info(f"{decision} · {strategy.get('bias', 'NO CLEAR BIAS')} · score {strategy.get('score', snap.get('score', '—'))} (not a probability)")

    left, right = st.columns([1.15, 1])
    with left:
        st.markdown("#### Agent-wise analysis")
        render_agent_table(snap)
    with right:
        st.markdown("#### Selected option (if eligible)")
        option = strategy.get("option") or {}
        if option:
            x, y, z = st.columns(3)
            x.metric("Contract", option.get("trading_symbol") or "—")
            y.metric("Bid", f"₹{option.get('bid', 0):.2f}")
            z.metric("Ask", f"₹{option.get('ask', 0):.2f}")
            st.caption(f"Expiry {option.get('expiry')} · Strike {option.get('strike')} · Delta {option.get('delta')} · IV {option.get('iv')} · OI {option.get('oi')} · Volume {option.get('volume')}")
        else:
            candidate = (snap.get("options") or {}).get("candidate") or {}
            st.write(f"Candidate observed: **{candidate.get('trading_symbol') or 'None'}**")
            st.caption("Candidate is not an approved entry unless Strategy and Risk both approve it.")
        st.markdown("#### Why this decision?")
        for reason in strategy.get("reasons", []):
            st.write(f"• {reason}")

    st.markdown(f"#### Latest {symbol} news")
    headlines = (snap.get("news") or {}).get("headlines") or []
    if headlines:
        news = pd.DataFrame([{"Published": n.get("published_at"), "Source": n.get("source"),
                              "Headline": n.get("title"), "Sentiment": n.get("sentiment"),
                              "Score": n.get("score"), "Source link": n.get("url")} for n in headlines])
        st.dataframe(news, width="stretch", hide_index=True,
                     column_config={"Source link": st.column_config.LinkColumn("Source link")})
    else:
        st.caption("No fresh company-specific headline in this saved snapshot.")
    st.markdown("#### Paper position and risk")
    st.json({"paper": snap.get("paper") or {}, "risk": snap.get("risk") or {},
             "data_quality": snap.get("data_quality") or {}})


authenticate()
st.title("RELIANCE Edge Intelligence")
st.caption("Five-stock options research desk · Remote read-only dashboard · No broker orders")
st.info("The market engine remains on your Windows PC. This page displays the latest snapshots synced to Supabase.")
if st.button("Refresh snapshots"):
    st.rerun()

rows = load_snapshots()
if not rows:
    st.warning("No snapshots have reached the cloud yet. Configure Supabase sync in the local engine and start it.")
    st.stop()

snapshots = {str(row.get("symbol", "")).upper(): row for row in rows}
overview = []
for symbol, row in snapshots.items():
    snap = row.get("payload") or {}
    strategy = snap.get("strategy") or {}
    option = strategy.get("option") or (snap.get("options") or {}).get("candidate") or {}
    age = snapshot_age(snap.get("ts"))
    overview.append({
        "Symbol": symbol, "Spot": snap.get("spot"), "Decision": strategy.get("decision") or snap.get("decision") or "WAITING",
        "Bias": strategy.get("bias", "—"), "Score (not probability)": strategy.get("score", snap.get("score")),
        "Option candidate": option.get("trading_symbol") or "—", "NFO status": snap.get("market_status", "UNKNOWN"),
        "Snapshot age (sec)": round(age, 0) if age is not None else None, "Cloud sync": row.get("updated_at", "—"),
    })
st.subheader("V1 watchlist overview")
st.dataframe(pd.DataFrame(overview), width="stretch", hide_index=True)
tabs = st.tabs(list(snapshots))
for tab, (symbol, row) in zip(tabs, snapshots.items()):
    with tab:
        render_symbol(symbol, row.get("payload") or {}, row.get("updated_at"))
