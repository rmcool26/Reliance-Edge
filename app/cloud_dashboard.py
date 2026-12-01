from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from supabase import create_client

IST = ZoneInfo("Asia/Kolkata")
st.set_page_config(page_title="RELIANCE Edge — Remote Desk", page_icon="📈", layout="wide")

def secret(name: str, default: str = "") -> str:
    try:
        value = st.secrets.get(name, default)
    except Exception:
        value = default
    return str(value or os.getenv(name, default)).strip()

password = secret("DASHBOARD_PASSWORD")
if password:
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if not st.session_state.authenticated:
        st.title("RELIANCE Edge Intelligence")
        st.caption("Private remote dashboard · Read-only · Paper trading only")
        entered = st.text_input("Dashboard password", type="password")
        if st.button("Unlock dashboard", type="primary"):
            if entered and entered == password:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Incorrect password")
        st.stop()

url = secret("SUPABASE_URL")
key = secret("SUPABASE_ANON_KEY")
if not url or not key:
    st.error("Cloud database is not configured. Add SUPABASE_URL and SUPABASE_ANON_KEY in Streamlit secrets.")
    st.stop()

try:
    db = create_client(url, key)
    response = db.table("edge_latest_snapshots").select("symbol, payload, updated_at").order("symbol").execute()
    rows = response.data or []
except Exception as exc:
    st.error(f"Could not read remote snapshots: {type(exc).__name__}: {exc}")
    st.stop()

st.title("RELIANCE Edge Intelligence")
st.caption("Multi-stock options research · Remote read-only view · No broker orders")
st.info("The market engine runs on your Windows PC. This page displays the latest snapshot successfully synced to the cloud.")
if not rows:
    st.warning("No snapshots have reached the cloud yet. Configure cloud sync in the local engine and start it.")
    st.stop()

snapshots = {}
for row in rows:
    payload = row.get("payload") or {}
    symbol = str(row.get("symbol") or payload.get("symbol") or "").upper()
    if symbol:
        snapshots[symbol] = (payload, row.get("updated_at"))

overview = []
for symbol, (snap, synced_at) in snapshots.items():
    strategy = snap.get("strategy") or {}
    option = strategy.get("option") or (snap.get("options") or {}).get("candidate") or {}
    overview.append({
        "Symbol": symbol,
        "Spot": snap.get("spot"),
        "Decision": strategy.get("decision") or snap.get("decision") or "WAITING",
        "Bias": strategy.get("bias", "—"),
        "Score (not probability)": strategy.get("score", snap.get("score")),
        "Option candidate": option.get("trading_symbol") or "—",
        "NFO status": snap.get("market_status", "UNKNOWN"),
        "Last engine snapshot": snap.get("ts", "—"),
        "Cloud sync": synced_at or "—",
    })
st.subheader("Five-stock overview")
st.dataframe(pd.DataFrame(overview), width="stretch", hide_index=True)

symbols = list(snapshots)
tabs = st.tabs(symbols)
for tab, symbol in zip(tabs, symbols):
    with tab:
        snap, synced_at = snapshots[symbol]
        strategy = snap.get("strategy") or {}
        market_status = str(snap.get("market_status", "UNKNOWN")).upper()
        stamp = snap.get("ts")
        age = None
        try:
            dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=IST)
            age = (datetime.now(IST) - dt.astimezone(IST)).total_seconds()
        except Exception:
            pass
        st.subheader(f"{snap.get('company_name', symbol)} ({symbol})")
        if market_status not in ("NORMAL_OPEN", "OPEN"):
            st.info(f"MARKET CLOSED / PRE-MARKET · NFO: {market_status}. Latest saved scenario only.")
        elif age is None or age > 90:
            st.warning(f"Snapshot stale ({age:.0f}s). Do not treat this as a live signal." if age is not None else "Snapshot timestamp unavailable; treat as stale.")
        else:
            st.success("Market open · recent snapshot. Paper-only research signal.")
        a,b,c,d = st.columns(4)
        a.metric("Spot", f"₹{snap['spot']:,.2f}" if isinstance(snap.get("spot"), (int,float)) else "—")
        b.metric("NIFTY 50", f"{snap['nifty']:,.2f}" if isinstance(snap.get("nifty"), (int,float)) else "—")
        c.metric("India VIX", f"{snap['vix']:.2f}" if isinstance(snap.get("vix"), (int,float)) else "—")
        d.metric("Decision", strategy.get("decision") or snap.get("decision", "—"))
        st.caption(f"Engine timestamp: {stamp or '—'} · Cloud synced: {synced_at or '—'} · PAPER ONLY")
        st.markdown("#### Agent-wise analysis")
        labels = [("News & Catalyst Agent","news"),("Fundamentals Agent","fundamentals"),
                  ("Market Context Agent","market"),("Technical Analysis Agent","technical"),
                  ("Options Selection Agent","options"),("Strategy & Signal Validator","strategy"),
                  ("Risk Manager","risk"),("Data Quality Monitor","data_quality")]
        agent_rows = []
        for label, key_name in labels:
            item = snap.get(key_name) or {}
            reasons = item.get("reasons") or []
            reason = item.get("reason") or "; ".join(map(str, reasons[:2])) or item.get("decision") or "—"
            agent_rows.append({"Agent / Module":label,"Status":item.get("status") or item.get("risk_state") or "—",
                               "Score":item.get("score"),"Finding":reason})
        st.dataframe(pd.DataFrame(agent_rows), width="stretch", hide_index=True)
        st.markdown("#### Selected option (if eligible)")
        option = strategy.get("option") or {}
        if option:
            x,y,z = st.columns(3)
            x.metric("Contract", option.get("trading_symbol") or "—")
            y.metric("Bid", f"₹{option.get('bid',0):.2f}")
            z.metric("Ask", f"₹{option.get('ask',0):.2f}")
            st.caption(f"Expiry {option.get('expiry')} · Strike {option.get('strike')} · Delta {option.get('delta')} · OI {option.get('oi')} · Volume {option.get('volume')}")
        else:
            candidate = (snap.get("options") or {}).get("candidate") or {}
            st.write(f"Candidate observed: {candidate.get('trading_symbol','None')}. Candidate is not an approved entry.")
        st.markdown("#### Decision reasoning")
        for reason in strategy.get("reasons", []):
            st.write(f"• {reason}")
        headlines = (snap.get("news") or {}).get("headlines") or []
        st.markdown("#### Latest news")
        if headlines:
            news_df = pd.DataFrame([{"Published":n.get("published_at"),"Source":n.get("source"),
                                     "Headline":n.get("title"),"Sentiment":n.get("sentiment"),
                                     "Score":n.get("score"),"URL":n.get("url")} for n in headlines])
            st.dataframe(news_df, width="stretch", hide_index=True,
                         column_config={"URL":st.column_config.LinkColumn("Source link")})
        else:
            st.caption("No fresh company-specific headline in this snapshot.")
        st.markdown("#### Paper position")
        paper = snap.get("paper") or {}
        st.json(paper)
        st.markdown("#### Data health")
        st.json(snap.get("data_quality") or {})
