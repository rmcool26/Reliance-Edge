from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from v2.decision_summary import build_overview, MINIMAL_OVERVIEW_COLUMNS

ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/"data"/"v2"/"research.db"
IST=ZoneInfo("Asia/Kolkata")
UNIVERSE=("RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB")

st.set_page_config(page_title="RELIANCE Edge V2 — Live Trading Desk",page_icon="📈",layout="wide")


def _age_seconds(value,now):
    if not value:
        return None
    try:
        parsed=pd.Timestamp(value)
        if parsed.tzinfo is None:
            parsed=parsed.tz_localize("UTC")
        return (now.astimezone(timezone.utc)-parsed.to_pydatetime().astimezone(timezone.utc)).total_seconds()
    except Exception:
        return None


@st.cache_data(ttl=5)
def read_feed_health(db_path:str):
    with sqlite3.connect(db_path,timeout=10) as con:
        con.row_factory=sqlite3.Row
        total=con.execute("""
            SELECT COUNT(*) AS ticks,COUNT(DISTINCT instrument_key) AS instruments,
                   MAX(received_at) AS latest_received
            FROM live_market_feed_ticks
        """).fetchone()
        market=con.execute("""
            SELECT received_at,event_type,detail FROM market_feed_events
            WHERE event_type='MARKET_INFO' ORDER BY id DESC LIMIT 1
        """).fetchone()
        latest_event=con.execute("""
            SELECT received_at,event_type,detail FROM market_feed_events
            ORDER BY id DESC LIMIT 1
        """).fetchone()
        coverage=pd.read_sql_query("""
            SELECT fi.symbol,fi.instrument_role,fi.trading_symbol,fi.instrument_key,
                   fi.expiry,fi.strike,fi.option_type,fi.updated_at,
                   t.received_at,t.current_ts,t.ltp,t.best_bid,t.best_ask,
                   t.bid_qty,t.ask_qty,t.delta,t.volume,t.oi
            FROM feed_instruments fi
            LEFT JOIN live_market_feed_ticks t
              ON t.id=(SELECT x.id FROM live_market_feed_ticks x
                       WHERE x.instrument_key=fi.instrument_key
                       ORDER BY x.received_at DESC,x.id DESC LIMIT 1)
            ORDER BY CASE fi.instrument_role WHEN 'INDEX' THEN 0 WHEN 'UNDERLYING' THEN 1 ELSE 2 END,
                     fi.symbol,fi.strike,fi.option_type
        """,con)
    return dict(total),dict(market) if market else None,dict(latest_event) if latest_event else None,coverage


@st.cache_data(ttl=10)
def read_archive_summary(db_path:str):
    with sqlite3.connect(db_path,timeout=10) as con:
        con.row_factory=sqlite3.Row
        summary=con.execute("""
            SELECT COUNT(*) AS rows,
                   SUM(CASE WHEN source='upstox_market_data_feed_v3'
                              AND quote_timestamp_basis='UPSTOX_V3_CURRENTTS'
                              AND session_status='REGULAR_SESSION' THEN 1 ELSE 0 END) AS v3_regular_rows,
                   COUNT(DISTINCT symbol) AS symbols,
                   MAX(observed_at) AS latest
            FROM forward_option_quotes
        """).fetchone()
        quality=pd.read_sql_query("""
            SELECT session_status,quote_timestamp_basis,bid_ask_status,COUNT(*) AS rows
            FROM forward_option_quotes
            GROUP BY session_status,quote_timestamp_basis,bid_ask_status
            ORDER BY session_status,quote_timestamp_basis,bid_ask_status
        """,con)
        latest=pd.read_sql_query("""
            SELECT symbol,trading_symbol,expiry,strike,option_type,observed_at,
                   bid,ask,bid_qty,ask_qty,volume,oi,delta,iv,session_status,quote_timestamp_basis
            FROM forward_option_quotes ORDER BY observed_at DESC LIMIT 50
        """,con)
    return dict(summary),quality,latest


def _market_status(market_event,now):
    if not market_event:
        return "UNKNOWN"
    try:
        received=pd.Timestamp(market_event.get("received_at"))
        if received.tzinfo is None:
            received=received.tz_localize("UTC")
        if received.tz_convert(IST).date()!=now.date():
            return "UNKNOWN"
        payload=json.loads(market_event.get("detail") or "{}")
        return ((payload.get("marketInfo") or {}).get("segmentStatus") or {}).get("NSE_FO","UNKNOWN")
    except Exception:
        return "UNKNOWN"


def _load_signal_report():
    path=ROOT/"data"/"v2"/"research"/"live_signals_latest.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


@st.fragment(run_every=10)
def live_dashboard():
    now=datetime.now(IST)
    st.title("RELIANCE Edge V2 — Live Trading Desk")
    st.caption("15-minute analysis · 5-minute entry confirmation · Five-stock Upstox V3 monitor · Intraday only")
    st.info("LIVE MARKET-DATA DETECTION · PAPER-ONLY MODE · NO BROKER ORDERS. Refreshes automatically every 10 seconds.")

    if not DB.exists():
        st.error("V2 research database not found. Start the V2 collectors first.")
        return

    report=_load_signal_report()
    try:
        feed_total,market_event,latest_event,coverage=read_feed_health(str(DB))
        archive,quality,latest_quotes=read_archive_summary(str(DB))
    except Exception as exc:
        st.error(f"V2 database read failed: {type(exc).__name__}: {exc}")
        return

    nfo_status=_market_status(market_event,now)
    global_feed_age=_age_seconds(feed_total.get("latest_received"),now)
    coverage=coverage.copy()
    if not coverage.empty:
        # Liveness is measured from local receipt time; currentTs skew is shown separately.
        coverage["received_age_sec"]=coverage["received_at"].apply(lambda x:_age_seconds(x,now))
        coverage["source_age_sec"]=coverage["current_ts"].apply(lambda x:_age_seconds(x,now))
        coverage["source_clock_skew_sec"]=coverage.apply(
            lambda r: ((pd.Timestamp(r["current_ts"])-pd.Timestamp(r["received_at"])).total_seconds()
                      if pd.notna(r["current_ts"]) and pd.notna(r["received_at"]) else None),axis=1)
        coverage["feed_age_sec"]=coverage.apply(
            lambda r: max(0.0,float(r["received_age_sec"]),float(r["source_age_sec"]))
            if pd.notna(r["received_age_sec"]) and pd.notna(r["source_age_sec"])
            and float(r["source_age_sec"])>=-5 else None,axis=1)
        coverage["meta_age_sec"]=coverage["updated_at"].apply(lambda x:_age_seconds(x,now))
        core=coverage[coverage["instrument_role"].isin(["INDEX","UNDERLYING"])]
        fresh_core=core[core["feed_age_sec"].notna()&(core["feed_age_sec"]<=5)]
        active_options=coverage[(coverage["instrument_role"]=="OPTION")&
                                coverage["meta_age_sec"].notna()&(coverage["meta_age_sec"]<=720)]
    else:
        core=pd.DataFrame()
        fresh_core=pd.DataFrame()
        active_options=pd.DataFrame()

    core_ok=len(core)==7 and len(fresh_core)==7
    feed_ok=(global_feed_age is not None and global_feed_age<=5 and core_ok)
    if latest_event and latest_event.get("event_type") in {"ERROR","CLOSED","STOPPED","THREAD_EXITED"}:
        feed_ok=False

    scan_age=None
    if report:
        scan_age=_age_seconds(report.get("generated_at"),now)
    scan_fresh=scan_age is not None and 0<=scan_age<=90
    market_state=report.get("market_state","NO SCAN") if report else "NO SCAN"

    c1,c2,c3,c4=st.columns(4)
    c1.metric("NFO market",nfo_status)
    c2.metric("V3 feed", "FRESH" if feed_ok else "CHECK FEED",
              f"{global_feed_age:.1f}s since last tick" if global_feed_age is not None else "no ticks")
    c3.metric("Last scan",f"{scan_age:.0f}s ago" if scan_age is not None else "—",
              "CURRENT" if scan_fresh else "STALE / MISSING")
    c4.metric("Execution","PAPER ONLY","Broker orders disabled")

    if nfo_status=="NORMAL_OPEN" and not feed_ok:
        st.error("LIVE FEED NOT READY — at least one required index/underlying stream is missing or stale. Do not act on the displayed setup.")
    elif nfo_status=="NORMAL_OPEN" and feed_ok:
        st.success("Market and core V3 streams are fresh. Candidate option quotes are still checked independently for each setup.")
    elif nfo_status in ("NORMAL_CLOSE","CLOSED"):
        st.info("Derivatives market is closed. The dashboard remains available for the latest saved analysis.")

    if not report or not scan_fresh or market_state!="OPEN":
        items=[]
        if report and not scan_fresh:
            st.error("LATEST SCAN IS STALE — all rows below are shown as NO CURRENT SCAN.")
        elif report and market_state!="OPEN":
            st.info(report.get("summary","No active entry window."))
    else:
        items=report.get("symbols") or []

    overview=build_overview(items)
    st.subheader("Five-stock trade overview")
    st.dataframe(overview[MINIMAL_OVERVIEW_COLUMNS],width="stretch",hide_index=True)
    st.caption("15m bias sets direction. A matching 5m pattern must confirm on the next completed 5m candle. SETUP WATCH is not a BUY instruction; any failed hard gate means NO TRADE.")

    if items:
        with st.expander("Stock-by-stock evidence and decision reasons",expanded=False):
            for item in items:
                p15=item.get("analysis_pattern") or {}
                p5=item.get("pattern") or {}
                news=item.get("news") or {}
                option=item.get("option") or {}
                fundamentals=item.get("fundamentals") or {}
                st.markdown(f"**{item.get('symbol')} — {item.get('decision','NO TRADE')} · {item.get('directional_bias','NO CLEAR BIAS')}**")
                st.write("15m analysis:",item.get("trend15_label","—"),"|",p15 or "No recent confirmed 15m directional pattern")
                st.write("5m entry:",p5 or item.get("entry_pattern_candidate") or "No aligned next-bar confirmation")
                st.write("Candle history diagnostics:",item.get("candle_diagnostics") or "Not fetched because an earlier data gate failed")
                st.write("Identified findings:",item.get("identified_findings") or [])
                st.write("News:",news or "Unavailable")
                st.write("Fundamentals:",fundamentals or "Unavailable; quarterly context only")
                st.write("NIFTY / VIX:",item.get("market_context") or report.get("market_context") or {})
                st.write("Option contract and live quote:",option or "No eligible contract")
                st.write("Hard gates:",item.get("gates") or {})
                st.write("Entry condition:",item.get("entry_trigger","—"))
                st.write("Option stop / target:",item.get("option_stop_loss","NOT VALIDATED"),"/",item.get("option_target","NOT VALIDATED"))
                st.write("Quantity / maximum loss:",item.get("quantity","NOT APPROVED"),"/",item.get("max_loss_inr","NOT APPROVED"))
                if item.get("reasons"):
                    for reason in item["reasons"]:
                        st.caption("• "+str(reason))
                st.divider()

    with st.expander("Research, archive and technical health",expanded=False):
        a,b,c=st.columns(3)
        a.metric("Option archive rows",f"{int(archive.get('rows') or 0):,}")
        b.metric("V3 regular-session option rows",f"{int(archive.get('v3_regular_rows') or 0):,}")
        c.metric("Latest option capture",str(archive.get("latest") or "—"))
        st.caption(f"Feed messages: {int(feed_total.get('ticks') or 0):,} · Instruments observed: {int(feed_total.get('instruments') or 0)} · Active option subscriptions (last 12m): {len(active_options)} · Feed age uses local receipt time; source clock skew is shown separately.")

        if not core.empty:
            st.markdown("**Required stream coverage**")
            st.dataframe(core[["symbol","instrument_role","ltp","feed_age_sec","source_clock_skew_sec","current_ts"]],width="stretch",hide_index=True)
        if not active_options.empty:
            st.markdown("**Active option subscription coverage**")
            active_view=active_options[["symbol","trading_symbol","expiry","strike","option_type","ltp","best_bid","best_ask","feed_age_sec"]]
            st.dataframe(active_view,width="stretch",hide_index=True)

        walk_path=ROOT/"data"/"v2"/"research"/"walk_forward_v2_summary.csv"
        grid_path=ROOT/"data"/"v2"/"research"/"option_premium_exit_grid_summary.csv"
        st.markdown("**Historical walk-forward**")
        if walk_path.exists():
            try:
                st.dataframe(pd.read_csv(walk_path),width="stretch",hide_index=True)
            except Exception as exc:
                st.warning(f"Walk-forward report read failed: {exc}")
        else:
            st.caption("Not generated yet. Run scripts\\walk_forward_v2.py.")

        st.markdown("**Option-premium exit research**")
        if grid_path.exists():
            try:
                st.dataframe(pd.read_csv(grid_path),width="stretch",hide_index=True)
            except Exception as exc:
                st.warning(f"Option exit report read failed: {exc}")
        else:
            st.caption("No approved exit model. Actual V3 option ticks and verified candidate signals are still accumulating.")

        st.markdown("**Quote provenance and quality**")
        st.dataframe(quality,width="stretch",hide_index=True)
        st.dataframe(latest_quotes,width="stretch",hide_index=True)

        for label,filename in [
            ("V3 live-feed log",f"v2_market_feed_{now:%Y-%m-%d}.log"),
            ("REST option discovery log",f"v2_option_archive_{now:%Y-%m-%d}.log"),
        ]:
            log_path=ROOT/"logs"/filename
            if log_path.exists():
                with st.expander(label,expanded=False):
                    lines=log_path.read_text(encoding="utf-8",errors="replace").splitlines()
                    st.code("\\n".join(lines[-25:]) if lines else "No log entries yet.")

    st.caption(f"Updated {now:%H:%M:%S} IST · auto-refresh 10s · local V2 SQLite database · no broker orders")


live_dashboard()
