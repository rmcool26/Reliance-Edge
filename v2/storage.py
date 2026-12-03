from __future__ import annotations
import json, sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS pattern_events(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT NOT NULL,timeframe TEXT NOT NULL,pattern TEXT NOT NULL,direction TEXT NOT NULL,pattern_at TEXT NOT NULL,confirmation_at TEXT,status TEXT NOT NULL,payload TEXT NOT NULL,strategy_version TEXT NOT NULL DEFAULT '2.0.0-research');
CREATE TABLE IF NOT EXISTS research_signals(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT NOT NULL,signal_at TEXT NOT NULL,model TEXT NOT NULL,decision TEXT NOT NULL,score REAL,payload TEXT NOT NULL,strategy_version TEXT NOT NULL DEFAULT '2.0.0-research');
CREATE TABLE IF NOT EXISTS forward_option_quotes(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 observed_at TEXT NOT NULL,
 symbol TEXT NOT NULL,
 instrument_key TEXT NOT NULL,
 trading_symbol TEXT,
 expiry TEXT,
 strike REAL,
 option_type TEXT,
 bid REAL,
 ask REAL,
 bid_qty REAL,
 ask_qty REAL,
 ltp REAL,
 volume REAL,
 oi REAL,
 delta REAL,
 gamma REAL,
 theta REAL,
 vega REAL,
 iv REAL,
 underlying_price REAL,
 source TEXT NOT NULL DEFAULT 'upstox',
 payload TEXT,
 underlying_last_trade_time TEXT,
 bid_ask_status TEXT NOT NULL DEFAULT 'UNASSESSED',
 session_status TEXT NOT NULL DEFAULT 'UNKNOWN',
 quote_timestamp_basis TEXT NOT NULL DEFAULT 'LOCAL_CAPTURE_ONLY'
);
CREATE INDEX IF NOT EXISTS idx_v2_option_symbol_time ON forward_option_quotes(symbol,observed_at);
CREATE INDEX IF NOT EXISTS idx_v2_option_instrument_time ON forward_option_quotes(instrument_key,observed_at);
CREATE TABLE IF NOT EXISTS feed_instruments(
 instrument_key TEXT PRIMARY KEY,
 symbol TEXT NOT NULL,
 instrument_role TEXT NOT NULL,
 trading_symbol TEXT,
 expiry TEXT,
 strike REAL,
 option_type TEXT,
 lot_size INTEGER,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS live_market_feed_ticks(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 instrument_key TEXT NOT NULL,
 received_at TEXT NOT NULL,
 current_ts TEXT,
 last_trade_time TEXT,
 ltp REAL,
 close_price REAL,
 best_bid REAL,
 best_ask REAL,
 bid_qty REAL,
 ask_qty REAL,
 volume REAL,
 oi REAL,
 iv REAL,
 delta REAL,
 gamma REAL,
 theta REAL,
 vega REAL,
 source TEXT NOT NULL DEFAULT 'upstox_market_data_feed_v3',
 raw_payload TEXT
);
CREATE INDEX IF NOT EXISTS idx_v2_feed_key_time ON live_market_feed_ticks(instrument_key,received_at);
CREATE TABLE IF NOT EXISTS market_feed_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 received_at TEXT NOT NULL,
 event_type TEXT NOT NULL,
 detail TEXT
);
CREATE TABLE IF NOT EXISTS backtest_runs(run_id TEXT PRIMARY KEY,created_at TEXT NOT NULL,symbol TEXT NOT NULL,model TEXT NOT NULL,period_start TEXT,period_end TEXT,config_hash TEXT NOT NULL,dataset_hash TEXT NOT NULL,metrics TEXT NOT NULL,notes TEXT);
CREATE TABLE IF NOT EXISTS backtest_trades(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL,symbol TEXT NOT NULL,entry_at TEXT,exit_at TEXT,side TEXT,entry_underlying REAL,exit_underlying REAL,pnl_points REAL,payload TEXT NOT NULL,FOREIGN KEY(run_id) REFERENCES backtest_runs(run_id));
"""

class ResearchStore:
    """V2-only DB. Never opens or migrates the V1 production SQLite file."""
    def __init__(self,path:str):
        self.path=str(path); Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)
            self._migrate_option_table(con)

    @staticmethod
    def _migrate_option_table(con):
        existing={row["name"] for row in con.execute("PRAGMA table_info(forward_option_quotes)")}
        additions={
            "underlying_last_trade_time":"TEXT",
            "bid_ask_status":"TEXT NOT NULL DEFAULT 'UNASSESSED'",
            "session_status":"TEXT NOT NULL DEFAULT 'UNKNOWN'",
            "quote_timestamp_basis":"TEXT NOT NULL DEFAULT 'LOCAL_CAPTURE_ONLY'",
        }
        for name,sql_type in additions.items():
            if name not in existing:
                con.execute(f"ALTER TABLE forward_option_quotes ADD COLUMN {name} {sql_type}")
        # Legacy V2 snapshots created before market-hour controls are retained but labelled.
        rows=con.execute("SELECT id,observed_at FROM forward_option_quotes WHERE session_status IN ('UNKNOWN','') OR session_status IS NULL").fetchall()
        for row in rows:
            try:
                stamp=datetime.fromisoformat(str(row["observed_at"]).replace("Z","+00:00"))
                if stamp.tzinfo is None:
                    stamp=stamp.replace(tzinfo=timezone.utc)
                local=stamp.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata"))
                if local.weekday()>=5:
                    label="WEEKEND_LEGACY"
                elif local.time().replace(tzinfo=None)<datetime.strptime("09:15","%H:%M").time():
                    label="PREMARKET_LEGACY"
                elif local.time().replace(tzinfo=None)>=datetime.strptime("15:45","%H:%M").time():
                    label="AFTER_HOURS_LEGACY"
                else:
                    label="LEGACY_TIME_WINDOW_ONLY"
                con.execute("UPDATE forward_option_quotes SET session_status=?,quote_timestamp_basis='LOCAL_CAPTURE_ONLY' WHERE id=?",(label,row["id"]))
            except Exception:
                con.execute("UPDATE forward_option_quotes SET session_status='LEGACY_TIME_UNPARSED' WHERE id=?",(row["id"],))
        # Backfill quote quality for legacy snapshots using archived bid/ask values.
        # This classifies book shape only; it does not prove freshness or executable size.
        con.execute("""UPDATE forward_option_quotes
            SET bid_ask_status = CASE
                WHEN bid IS NULL OR bid <= 0 THEN 'MISSING_OR_ZERO_BID'
                WHEN ask IS NULL OR ask <= 0 THEN 'MISSING_OR_ZERO_ASK'
                WHEN bid > ask THEN 'CROSSED_MARKET'
                ELSE 'TWO_SIDED_VALID'
            END
            WHERE bid_ask_status='UNASSESSED' OR bid_ask_status IS NULL OR bid_ask_status=''
        """)

    @contextmanager
    def connect(self):
        con=sqlite3.connect(self.path,timeout=30); con.row_factory=sqlite3.Row
        try:
            yield con; con.commit()
        except Exception:
            con.rollback(); raise
        finally: con.close()

    def save_pattern_events(self,symbol,timeframe,events):
        with self.connect() as con:
            con.executemany("INSERT INTO pattern_events(symbol,timeframe,pattern,direction,pattern_at,confirmation_at,status,payload) VALUES(?,?,?,?,?,?,?,?)",
                [(symbol.upper(),timeframe,e["pattern"],e["direction"],e["pattern_time"],e.get("confirmation_time"),e["status"],json.dumps(e,default=str)) for e in events])

    def save_option_quotes(self,symbol,observed_at,chain_rows,underlying_price=None,
                           underlying_last_trade_time=None,session_status="UNKNOWN"):
        rows=[]
        def n(v):
            try:
                value=float(v) if v is not None else None
                return value if value is not None else None
            except (TypeError,ValueError):
                return None
        for row in chain_rows or []:
            for field,side in (("call_options","CE"),("put_options","PE")):
                opt=row.get(field) or {}; md=opt.get("market_data") or {}; gr=opt.get("option_greeks") or {}
                key=opt.get("instrument_key")
                if not key: continue
                bid,ask=n(md.get("bid_price")),n(md.get("ask_price"))
                if bid is None or bid<=0:
                    quality="MISSING_OR_ZERO_BID"
                elif ask is None or ask<=0:
                    quality="MISSING_OR_ZERO_ASK"
                elif bid>ask:
                    quality="CROSSED_MARKET"
                else:
                    quality="TWO_SIDED_VALID"
                rows.append((observed_at,symbol.upper(),str(key),opt.get("trading_symbol"),str(opt.get("expiry") or row.get("expiry") or ""),
                    n(row.get("strike_price")),side,bid,ask,n(md.get("bid_qty")),n(md.get("ask_qty")),
                    n(md.get("ltp")),n(md.get("volume")),n(md.get("oi")),n(gr.get("delta")),n(gr.get("gamma")),n(gr.get("theta")),n(gr.get("vega")),
                    n(gr.get("iv")),n(underlying_price),"upstox",json.dumps(opt,default=str),
                    underlying_last_trade_time,quality,session_status,"LOCAL_CAPTURE_ONLY"))
        if rows:
            with self.connect() as con:
                con.executemany("""INSERT INTO forward_option_quotes(
                    observed_at,symbol,instrument_key,trading_symbol,expiry,strike,option_type,bid,ask,bid_qty,ask_qty,
                    ltp,volume,oi,delta,gamma,theta,vega,iv,underlying_price,source,payload,
                    underlying_last_trade_time,bid_ask_status,session_status,quote_timestamp_basis
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",rows)
        return len(rows)

    def register_feed_instruments(self, instruments: list[dict]) -> None:
        if not instruments:
            return
        now=datetime.now(timezone.utc).isoformat()
        rows=[(x["instrument_key"],x["symbol"],x["instrument_role"],x.get("trading_symbol"),
               x.get("expiry"),x.get("strike"),x.get("option_type"),x.get("lot_size"),now)
              for x in instruments]
        with self.connect() as con:
            con.executemany("""INSERT INTO feed_instruments(
                instrument_key,symbol,instrument_role,trading_symbol,expiry,strike,option_type,lot_size,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(instrument_key) DO UPDATE SET
                symbol=excluded.symbol,instrument_role=excluded.instrument_role,
                trading_symbol=excluded.trading_symbol,expiry=excluded.expiry,strike=excluded.strike,
                option_type=excluded.option_type,lot_size=excluded.lot_size,updated_at=excluded.updated_at
            """,rows)

    def feed_instrument_map(self) -> dict[str,dict]:
        with self.connect() as con:
            rows=con.execute("SELECT * FROM feed_instruments").fetchall()
            return {r["instrument_key"]:dict(r) for r in rows}

    def save_market_feed_tick(self, tick: dict) -> None:
        with self.connect() as con:
            con.execute("""INSERT INTO live_market_feed_ticks(
                instrument_key,received_at,current_ts,last_trade_time,ltp,close_price,
                best_bid,best_ask,bid_qty,ask_qty,volume,oi,iv,delta,gamma,theta,vega,raw_payload
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(
                tick["instrument_key"],tick["received_at"],tick.get("current_ts"),tick.get("last_trade_time"),
                tick.get("ltp"),tick.get("close_price"),tick.get("best_bid"),tick.get("best_ask"),
                tick.get("bid_qty"),tick.get("ask_qty"),tick.get("volume"),tick.get("oi"),
                tick.get("iv"),tick.get("delta"),tick.get("gamma"),tick.get("theta"),tick.get("vega"),
                json.dumps(tick.get("raw_payload"),default=str),
            ))

    def save_market_feed_ticks(self, ticks: list[dict]) -> int:
        if not ticks:
            return 0
        rows=[]
        for tick in ticks:
            rows.append((
                tick["instrument_key"],tick["received_at"],tick.get("current_ts"),tick.get("last_trade_time"),
                tick.get("ltp"),tick.get("close_price"),tick.get("best_bid"),tick.get("best_ask"),
                tick.get("bid_qty"),tick.get("ask_qty"),tick.get("volume"),tick.get("oi"),
                tick.get("iv"),tick.get("delta"),tick.get("gamma"),tick.get("theta"),tick.get("vega"),
                json.dumps(tick.get("raw_payload"),default=str),
            ))
        with self.connect() as con:
            con.executemany("""INSERT INTO live_market_feed_ticks(
                instrument_key,received_at,current_ts,last_trade_time,ltp,close_price,
                best_bid,best_ask,bid_qty,ask_qty,volume,oi,iv,delta,gamma,theta,vega,raw_payload
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",rows)
            # Persist every timestamped option-feed update into the option replay archive.
            # current_ts is the V3 feed event time; received_at is retained as local ingestion time in payload.
            instrument_map={r["instrument_key"]:dict(r) for r in con.execute("SELECT * FROM feed_instruments")}
            underlying_by_symbol={}
            for tick in ticks:
                meta=instrument_map.get(tick["instrument_key"])
                if meta and meta["instrument_role"]=="UNDERLYING" and tick.get("ltp") is not None:
                    underlying_by_symbol[meta["symbol"]]=float(tick["ltp"])
            # Fall back to the newest prior underlying tick for symbols whose underlying was not in this message.
            for symbol in {m["symbol"] for m in instrument_map.values() if m["instrument_role"]=="UNDERLYING"}:
                if symbol in underlying_by_symbol:
                    continue
                row=con.execute("""SELECT t.ltp FROM live_market_feed_ticks t
                    JOIN feed_instruments i ON i.instrument_key=t.instrument_key
                    WHERE i.symbol=? AND i.instrument_role='UNDERLYING'
                    ORDER BY t.received_at DESC,t.id DESC LIMIT 1""",(symbol,)).fetchone()
                if row and row["ltp"] is not None:
                    underlying_by_symbol[symbol]=float(row["ltp"])
            option_rows=[]
            for tick in ticks:
                meta=instrument_map.get(tick["instrument_key"])
                if not meta or meta["instrument_role"]!="OPTION":
                    continue
                event_time=tick.get("current_ts")
                if not event_time:
                    continue
                bid=tick.get("best_bid"); ask=tick.get("best_ask")
                if bid is None or bid<=0:
                    quality="MISSING_OR_ZERO_BID"
                elif ask is None or ask<=0:
                    quality="MISSING_OR_ZERO_ASK"
                elif bid>ask:
                    quality="CROSSED_MARKET"
                else:
                    quality="TWO_SIDED_VALID"
                payload={
                    "received_at":tick.get("received_at"),
                    "current_ts":tick.get("current_ts"),
                    "last_trade_time":tick.get("last_trade_time"),
                    "source":"Upstox Market Data Feed V3",
                }
                option_rows.append((
                    event_time,meta["symbol"],tick["instrument_key"],meta.get("trading_symbol"),
                    meta.get("expiry"),meta.get("strike"),meta.get("option_type"),
                    bid,ask,tick.get("bid_qty"),tick.get("ask_qty"),tick.get("ltp"),
                    tick.get("volume"),tick.get("oi"),tick.get("delta"),tick.get("gamma"),
                    tick.get("theta"),tick.get("vega"),tick.get("iv"),
                    underlying_by_symbol.get(meta["symbol"]),"upstox_market_data_feed_v3",
                    json.dumps(payload,default=str),tick.get("last_trade_time"),quality,
                    "REGULAR_SESSION","UPSTOX_V3_CURRENTTS"
                ))
            if option_rows:
                con.executemany("""INSERT INTO forward_option_quotes(
                    observed_at,symbol,instrument_key,trading_symbol,expiry,strike,option_type,
                    bid,ask,bid_qty,ask_qty,ltp,volume,oi,delta,gamma,theta,vega,iv,underlying_price,
                    source,payload,underlying_last_trade_time,bid_ask_status,session_status,quote_timestamp_basis
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",option_rows)
        return len(rows)

    def latest_market_feed_tick(self, instrument_key: str):
        with self.connect() as con:
            row=con.execute("""SELECT * FROM live_market_feed_ticks
                WHERE instrument_key=? ORDER BY received_at DESC,id DESC LIMIT 1""",(instrument_key,)).fetchone()
            return dict(row) if row else None

    def save_market_feed_event(self, event_type: str, detail: str = "", received_at: str | None = None) -> None:
        timestamp=received_at or datetime.now(timezone.utc).isoformat()
        with self.connect() as con:
            con.execute("INSERT INTO market_feed_events(received_at,event_type,detail) VALUES(?,?,?)",
                (timestamp,event_type,detail[:2000]))

    def latest_market_feed_event(self):
        with self.connect() as con:
            row=con.execute("SELECT * FROM market_feed_events ORDER BY id DESC LIMIT 1").fetchone()
            return dict(row) if row else None

    def save_backtest(self,run_id,symbol,model,metrics,trades,config_hash,dataset_hash,period_start=None,period_end=None):
        with self.connect() as con:
            con.execute("INSERT INTO backtest_runs(run_id,created_at,symbol,model,period_start,period_end,config_hash,dataset_hash,metrics) VALUES(?,?,?,?,?,?,?,?,?)",
                (run_id,datetime.now(timezone.utc).isoformat(),symbol.upper(),model,period_start,period_end,config_hash,dataset_hash,json.dumps(metrics,default=str)))
            con.executemany("INSERT INTO backtest_trades(run_id,symbol,entry_at,exit_at,side,entry_underlying,exit_underlying,pnl_points,payload) VALUES(?,?,?,?,?,?,?,?,?)",
                [(run_id,symbol.upper(),t.get("entry_at"),t.get("exit_at"),t.get("side"),t.get("entry_underlying"),t.get("exit_underlying"),t.get("points_after_costs"),json.dumps(t,default=str)) for t in trades])
