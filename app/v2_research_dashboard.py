from __future__ import annotations
import json, sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from v2.decision_summary import build_overview

ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/"data"/"v2"/"research.db"
IST=ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="RELIANCE Edge V2 Research Monitor",page_icon="🧪",layout="wide")

@st.cache_data(ttl=10)
def read_archive(db_path:str):
    with sqlite3.connect(db_path,timeout=10) as con:
        total=pd.read_sql_query("SELECT COUNT(*) AS records, MIN(observed_at) AS first_capture, MAX(observed_at) AS latest_capture FROM forward_option_quotes",con)
        by_symbol=pd.read_sql_query("""
            SELECT symbol, COUNT(*) AS records,
                   COUNT(DISTINCT observed_at) AS snapshots,
                   COUNT(DISTINCT instrument_key) AS contracts,
                   SUM(CASE WHEN bid_ask_status='TWO_SIDED_VALID' THEN 1 ELSE 0 END) AS two_sided_book,
                   SUM(CASE WHEN bid_ask_status='MISSING_OR_ZERO_BID' THEN 1 ELSE 0 END) AS missing_bid,
                   SUM(CASE WHEN bid_ask_status='MISSING_OR_ZERO_ASK' THEN 1 ELSE 0 END) AS missing_ask,
                   SUM(CASE WHEN bid_ask_status='CROSSED_MARKET' THEN 1 ELSE 0 END) AS crossed,
                   SUM(CASE WHEN session_status='REGULAR_SESSION' THEN 1 ELSE 0 END) AS regular_session_rows,
                   SUM(CASE WHEN session_status LIKE '%LEGACY%' OR session_status IN ('DIAGNOSTIC_OVERRIDE','REST_REGULAR_SESSION','OUTSIDE_SESSION_DIAGNOSTIC') THEN 1 ELSE 0 END) AS legacy_or_diagnostic_rows,
                   MAX(observed_at) AS latest_capture
            FROM forward_option_quotes GROUP BY symbol ORDER BY symbol
        """,con)
        quality=pd.read_sql_query("""
            SELECT session_status, quote_timestamp_basis, source, bid_ask_status, COUNT(*) AS rows
            FROM forward_option_quotes
            GROUP BY session_status,quote_timestamp_basis,source,bid_ask_status
            ORDER BY session_status,quote_timestamp_basis,source,bid_ask_status
        """,con)
        latest=pd.read_sql_query("""
            SELECT symbol, instrument_key, trading_symbol, expiry, strike, option_type,
                   observed_at, underlying_price, underlying_last_trade_time,
                   bid, ask, bid_qty, ask_qty, ltp, volume, oi, iv, delta, theta,
                   bid_ask_status, session_status, quote_timestamp_basis
            FROM forward_option_quotes
            ORDER BY observed_at DESC LIMIT 100
        """,con)
    return total,by_symbol,quality,latest

@st.cache_data(ttl=3)
def read_feed_health(db_path:str):
    with sqlite3.connect(db_path,timeout=10) as con:
        con.row_factory=sqlite3.Row
        ticks=pd.read_sql_query("""
            SELECT COUNT(*) AS total_ticks,
                   COUNT(DISTINCT instrument_key) AS instruments,
                   MAX(received_at) AS latest_received
            FROM live_market_feed_ticks
        """,con)
        latest_event=con.execute("""
            SELECT received_at,event_type,detail
            FROM market_feed_events
            WHERE event_type='MARKET_INFO'
            ORDER BY id DESC LIMIT 1
        """).fetchone()
        recent_event=con.execute("""
            SELECT received_at,event_type,detail
            FROM market_feed_events
            ORDER BY id DESC LIMIT 1
        """).fetchone()
        coverage=pd.read_sql_query("""
            SELECT fi.symbol,fi.instrument_role,fi.trading_symbol,fi.instrument_key,
                   fi.expiry,fi.strike,fi.option_type,fi.updated_at,
                   t.received_at,t.current_ts,t.last_trade_time,t.ltp,
                   t.best_bid,t.best_ask,t.bid_qty,t.ask_qty,t.volume,t.oi,t.delta
            FROM feed_instruments fi
            LEFT JOIN live_market_feed_ticks t
              ON t.id=(SELECT x.id FROM live_market_feed_ticks x
                       WHERE x.instrument_key=fi.instrument_key
                       ORDER BY x.received_at DESC,x.id DESC LIMIT 1)
            ORDER BY CASE fi.instrument_role
                       WHEN 'INDEX' THEN 0 WHEN 'UNDERLYING' THEN 1 ELSE 2 END,
                     fi.symbol,fi.strike,fi.option_type
        """,con)
    return (ticks,
            dict(latest_event) if latest_event else None,
            dict(recent_event) if recent_event else None,
            coverage)

@st.fragment(run_every=10)
def live_dashboard():
    now=datetime.now(IST)
    st.title("RELIANCE Edge V2 — Research Monitor")
    st.caption("V2 shadow decision desk and archive monitor. Observation only: no live order instructions and no broker orders.")
    st.info("This is a V2 research monitor, not the V1 multi-stock trading dashboard. It reads the local SQLite database on this PC.")
    st.caption(f"Local time: {now:%d %b %Y, %H:%M:%S} IST · Database: {DB} · Auto-refresh: every 10 seconds")
    if not DB.exists():
        st.error("V2 research database not found. Start the V2 option collector once to initialize it.")
        return
    try:
        total,by_symbol,quality,latest=read_archive(str(DB))
    except Exception as exc:
        st.error(f"Unable to read the V2 archive: {type(exc).__name__}: {exc}")
        return
    records=int(total.iloc[0]["records"] or 0)
    first=total.iloc[0]["first_capture"]
    last=total.iloc[0]["latest_capture"]
    col1,col2,col3,col4=st.columns(4)
    col1.metric("Archived option rows",f"{records:,}")
    col2.metric("Symbols captured",str(by_symbol.symbol.nunique()) if not by_symbol.empty else "0")
    col3.metric("Latest local capture",str(last or "—"))
    col4.metric("Research mode","READ ONLY")
    
    st.subheader("Upstox Market Data Feed V3 health")
    try:
        feed_totals,market_event,recent_feed_event,feed_coverage=read_feed_health(str(DB))
        total_ticks=int(feed_totals.iloc[0]["total_ticks"] or 0)
        instrument_count=int(feed_totals.iloc[0]["instruments"] or 0)
        latest_received=feed_totals.iloc[0]["latest_received"]
        feed_age=None
        if latest_received:
            dt=datetime.fromisoformat(str(latest_received).replace("Z","+00:00"))
            if dt.tzinfo is None: dt=dt.replace(tzinfo=IST)
            feed_age=max(0.0,(now-dt.astimezone(IST)).total_seconds())
        feed_cols=st.columns(4)
        feed_cols[0].metric("V3 feed ticks",f"{total_ticks:,}")
        feed_cols[1].metric("Subscribed instruments observed",instrument_count)
        feed_cols[2].metric("Latest feed tick age",f"{feed_age:.1f}s" if feed_age is not None else "—")
        feed_cols[3].metric("Latest feed event",recent_feed_event.get("event_type","NOT STARTED") if recent_feed_event else "NOT STARTED")
        if market_event:
            try:
                market_payload=json.loads(market_event.get("detail") or "{}")
                segment_status=(market_payload.get("marketInfo") or {}).get("segmentStatus") or {}
                nfo_status=segment_status.get("NSE_FO","UNKNOWN")
            except Exception:
                nfo_status="UNPARSEABLE"
        else:
            nfo_status="UNKNOWN"
        if total_ticks==0 or feed_age is None:
            st.warning("V3 feed has not produced a market tick yet. Shadow decisions will remain blocked.")
        elif feed_age>5:
            st.error(f"V3 feed is stale ({feed_age:.1f}s). Shadow decisions must not be used.")
        else:
            st.success(f"Latest V3 tick received {feed_age:.1f}s ago. NSE_FO status: {nfo_status}.")
        if not feed_coverage.empty:
            coverage=feed_coverage.copy()
            now_utc=pd.Timestamp(now.astimezone(timezone.utc))
            for col in ("updated_at","received_at","current_ts"):
                coverage[col+"_dt"]=pd.to_datetime(coverage[col],utc=True,errors="coerce")
            coverage["feed_age_seconds"]=(now_utc-coverage["current_ts_dt"]).dt.total_seconds()
            coverage["capture_age_seconds"]=(now_utc-coverage["received_at_dt"]).dt.total_seconds()
            # Re-centering refreshes the active subscription metadata every five minutes.
            active_cutoff=now_utc-pd.Timedelta(minutes=12)
            coverage=coverage[(coverage["instrument_role"]!="OPTION")|(coverage["updated_at_dt"]>=active_cutoff)]
            coverage["instrument"]=coverage.apply(
                lambda r: (str(r["trading_symbol"]) if pd.notna(r["trading_symbol"]) else
                           f'{r["symbol"]} {r["strike"]} {r["option_type"]}' if pd.notna(r["strike"]) else r["symbol"]),axis=1)
            coverage_view=coverage[["symbol","instrument_role","instrument","ltp","best_bid","best_ask",
                                    "bid_qty","ask_qty","feed_age_seconds","current_ts"]].copy()
            st.markdown("**Per-instrument V3 feed coverage**")
            st.dataframe(coverage_view,width="stretch",hide_index=True)
            core=coverage[coverage["instrument_role"].isin(["INDEX","UNDERLYING"])]
            missing_core=core[core["feed_age_seconds"].isna()|(core["feed_age_seconds"]>5)]
            if len(core)<7 or not missing_core.empty:
                st.warning("One or more required index/underlying streams are missing or stale. V2 shadow decisions must remain blocked.")
            active_options=coverage[coverage["instrument_role"]=="OPTION"]
            st.caption(f"Active option subscriptions recently refreshed: {len(active_options)} · current index/underlying instruments: {len(core)} of 7.")
        st.caption("The feed monitor is diagnostic only. A recent tick for one instrument does not prove that every required symbol and selected option contract is fresh.")
    except Exception as exc:
        st.error(f"Could not read V3 feed health: {type(exc).__name__}: {exc}")
    
    st.subheader("Five-stock archive overview")
    if by_symbol.empty:
        st.warning("No option-chain snapshots have been archived yet.")
    else:
        st.dataframe(by_symbol,width="stretch",hide_index=True)
    
    st.subheader("Quote-quality and session classification")
    st.dataframe(quality,width="stretch",hide_index=True)
    st.caption("TWO_SIDED_VALID means positive, non-crossed bid and ask only. REST_REGULAR_SESSION is a local REST capture, not an exchange-timestamped quote. V3 rows are marked UPSTOX_V3_CURRENTTS and REGULAR_SESSION; only these V3 rows feed the option-premium replay. Quote quality does not guarantee a fill.")
    if first or last:
        st.caption(f"Archive range: {first} → {last}")
    
    left,right=st.columns(2)
    with left:
        st.subheader("Prepared historical datasets")
        manifest_path=ROOT/"data"/"v2"/"research"/"prepared_history_manifest.json"
        if manifest_path.exists():
            try:
                manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
                prepared=[]
                for symbol,info in manifest.get("symbols",{}).items():
                    prepared.append({"Symbol":symbol,"Excluded sessions":", ".join(info.get("excluded_ist_sessions",[])) or "None",
                        "Malformed bars":len(info.get("malformed_bars",[])),
                        "5m rows":info.get("outputs",{}).get("5m",{}).get("rows_after"),
                        "15m rows":info.get("outputs",{}).get("15m",{}).get("rows_after"),
                        "Daily rows":info.get("outputs",{}).get("1d",{}).get("rows_after")})
                st.dataframe(pd.DataFrame(prepared),width="stretch",hide_index=True)
            except Exception as exc:
                st.warning(f"Could not read prepared-history manifest: {exc}")
        else:
            st.warning("Prepared-history manifest not generated yet.")
    with right:
        st.subheader("Historical data validation")
        validation_path=ROOT/"data"/"v2"/"research"/"history_validation.csv"
        if validation_path.exists():
            try:
                val=pd.read_csv(validation_path)
                st.dataframe(val,width="stretch",hide_index=True)
            except Exception as exc:
                st.warning(f"Could not read history validation report: {exc}")
        else:
            st.warning("Run scripts\\validate_history_v2.py to create the validation report.")
    
    
    st.subheader("Historical walk-forward research")
    walk_path=ROOT/"data"/"v2"/"research"/"walk_forward_v2_summary.csv"
    if walk_path.exists():
        try:
            walk=pd.read_csv(walk_path)
            st.dataframe(walk,width="stretch",hide_index=True)
            st.caption("Underlying-direction proxy only. Train, validation and locked-test rows are reported separately; they are not option-premium P&L or proof of profitability.")
        except Exception as exc:
            st.warning(f"Could not read walk-forward results: {exc}")
    else:
        st.info("No walk-forward report yet. Run scripts\\walk_forward_v2.py after confirming prepared datasets.")
    
    st.subheader("Observed option-premium exit grid")
    grid_path=ROOT/"data"/"v2"/"research"/"option_premium_exit_grid_summary.csv"
    if grid_path.exists():
        try:
            grid=pd.read_csv(grid_path)
            st.dataframe(grid,width="stretch",hide_index=True)
            st.caption("This grid uses only timestamped V3 regular-session option quotes, ask-side entries and bid-side exits. It remains research-only; cost bps are user-supplied estimates.")
        except Exception as exc:
            st.warning(f"Could not read option premium exit grid: {exc}")
    else:
        st.info("No option-premium grid yet. It will remain empty until shadow alerts and regular-session V3 option ticks have accumulated.")
    
    st.subheader("V2 intraday shadow decisions")
    signal_path=ROOT/"data"/"v2"/"research"/"live_signals_latest.json"
    if signal_path.exists():
        try:
            signal_report=json.loads(signal_path.read_text(encoding="utf-8"))
            generated_text=signal_report.get("generated_at","")
            st.caption(f"Generated: {generated_text or '—'} · Mode: {signal_report.get('mode','—')} · Broker orders sent: {signal_report.get('paper_orders_sent',False)}")
            scan_age_seconds=None
            if generated_text:
                try:
                    generated_dt=datetime.fromisoformat(generated_text.replace("Z","+00:00"))
                    if generated_dt.tzinfo is None:
                        generated_dt=generated_dt.replace(tzinfo=IST)
                    scan_age_seconds=max(0.0,(now-generated_dt.astimezone(IST)).total_seconds())
                except ValueError:
                    pass
            if scan_age_seconds is None:
                st.error("SCAN TIME UNKNOWN — do not act on this report.")
            elif scan_age_seconds>90:
                st.error(f"STALE SHADOW REPORT — {scan_age_seconds:.0f}s old. Do not use for any trading decision.")
            else:
                st.info(f"Shadow report age: {scan_age_seconds:.0f}s. Observation only; not a live execution quote.")
            market_state=signal_report.get("market_state","UNKNOWN")
            summary=signal_report.get("summary","No summary available")
            if market_state=="OPEN":
                st.success(summary)
            elif market_state in ("OPENING_WAIT","ENTRY_WINDOW_CLOSED"):
                st.info(summary)
            else:
                st.warning(summary)
            decision_items=signal_report.get("symbols",[])
            if decision_items:
                overview=build_overview(decision_items)
                st.dataframe(overview,width="stretch",hide_index=True)
                st.caption("Scroll horizontally for contract, quote, entry, invalidation and risk columns. Numeric option SL/target remain blocked until option-premium backtesting approves an exit model.")
                with st.expander("Full analysis by stock — contract, evidence and failed gates",expanded=False):
                    for item in decision_items:
                        st.markdown(f"**{item.get('symbol')} — {item.get('decision','NO TRADE')}**")
                        st.write("Underlying:",item.get("underlying") or "Unavailable")
                        st.write("Pattern and next-bar confirmation:",item.get("pattern") or "No confirmed pattern")
                        st.write("15-minute trend:",item.get("trend15_label","Unavailable"))
                        st.write("5m VWAP / EMA / momentum context:",item.get("technical_context") or "Unavailable")
                        st.write("Previous completed daily trend:",item.get("daily_trend_label","Unavailable"))
                        st.write("Fundamentals (cached context, not an intraday trigger):",item.get("fundamentals") or "Unavailable")
                        st.write("News evidence:",item.get("news") or "Unavailable")
                        st.write("Market context:",item.get("market_context") or signal_report.get("market_context") or "Unavailable")
                        st.write("Selected option contract:",item.get("option") or "No contract passed selection")
                        st.write("Hard-gate status:",item.get("gates") or {})
                        st.write("Entry trigger:",item.get("entry_trigger","Not available"))
                        st.write("Option stop:",item.get("option_stop_loss","NOT VALIDATED"))
                        st.write("Option target:",item.get("option_target","NOT VALIDATED"))
                        st.write("Quantity / max loss:",item.get("quantity","NOT APPROVED"),"/",item.get("max_loss_inr","NOT APPROVED"))
                        for reason in item.get("reasons",[]):
                            st.write(f"• {reason}")
                        st.divider()
            else:
                st.info("No per-stock scan has been generated. The five watchlist rows below show NO CURRENT SCAN.")
                st.dataframe(build_overview([]),width="stretch",hide_index=True)
            st.caption("SETUP WATCH is observational only. It is not a buy instruction. V2 paper entry and all broker orders remain disabled.")
        except Exception as exc:
            st.error(f"Could not read latest V2 shadow decision report: {type(exc).__name__}: {exc}")
    else:
        st.info("No V2 shadow decision report yet. Run scripts\\run_v2_shadow.py --once during market hours to generate one.")
        st.dataframe(build_overview([]),width="stretch",hide_index=True)
    
    st.subheader("Latest observed option quotes")
    st.dataframe(latest,width="stretch",hide_index=True)
    st.download_button("Download latest 100 quote rows (CSV)",latest.to_csv(index=False).encode("utf-8"),
                       file_name="v2_latest_option_quotes.csv",mime="text/csv")
    
    st.subheader("Latest V3 market-feed log")
    feed_log_path=ROOT/"logs"/f"v2_market_feed_{now:%Y-%m-%d}.log"
    if feed_log_path.exists():
        feed_lines=feed_log_path.read_text(encoding="utf-8",errors="replace").splitlines()
        st.code("\n".join(feed_lines[-40:]) if feed_lines else "No V3 feed log entries yet.")
    else:
        st.caption("No V3 market-feed log for today yet.")

    st.subheader("Latest collector log")
    log_path=ROOT/"logs"/f"v2_option_archive_{now:%Y-%m-%d}.log"
    if log_path.exists():
        lines=log_path.read_text(encoding="utf-8",errors="replace").splitlines()
        st.code("\n".join(lines[-40:]) if lines else "No log entries yet.")
    else:
        st.caption("No collector log for today yet.")
    
    st.caption("This monitor auto-refreshes every 10 seconds, like V1. It deliberately contains no BUY CE / BUY PE recommendations.")
    

live_dashboard()
