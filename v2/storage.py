from __future__ import annotations
import json, sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS pattern_events(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT NOT NULL,timeframe TEXT NOT NULL,pattern TEXT NOT NULL,direction TEXT NOT NULL,pattern_at TEXT NOT NULL,confirmation_at TEXT,status TEXT NOT NULL,payload TEXT NOT NULL,strategy_version TEXT NOT NULL DEFAULT '2.0.0-research');
CREATE TABLE IF NOT EXISTS research_signals(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT NOT NULL,signal_at TEXT NOT NULL,model TEXT NOT NULL,decision TEXT NOT NULL,score REAL,payload TEXT NOT NULL,strategy_version TEXT NOT NULL DEFAULT '2.0.0-research');
CREATE TABLE IF NOT EXISTS forward_option_quotes(id INTEGER PRIMARY KEY AUTOINCREMENT,observed_at TEXT NOT NULL,symbol TEXT NOT NULL,instrument_key TEXT NOT NULL,trading_symbol TEXT,expiry TEXT,strike REAL,option_type TEXT,bid REAL,ask REAL,bid_qty REAL,ask_qty REAL,ltp REAL,volume REAL,oi REAL,delta REAL,gamma REAL,theta REAL,vega REAL,iv REAL,underlying_price REAL,source TEXT NOT NULL DEFAULT 'upstox',payload TEXT);
CREATE INDEX IF NOT EXISTS idx_v2_option_symbol_time ON forward_option_quotes(symbol,observed_at);
CREATE TABLE IF NOT EXISTS backtest_runs(run_id TEXT PRIMARY KEY,created_at TEXT NOT NULL,symbol TEXT NOT NULL,model TEXT NOT NULL,period_start TEXT,period_end TEXT,config_hash TEXT NOT NULL,dataset_hash TEXT NOT NULL,metrics TEXT NOT NULL,notes TEXT);
CREATE TABLE IF NOT EXISTS backtest_trades(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL,symbol TEXT NOT NULL,entry_at TEXT,exit_at TEXT,side TEXT,entry_underlying REAL,exit_underlying REAL,pnl_points REAL,payload TEXT NOT NULL,FOREIGN KEY(run_id) REFERENCES backtest_runs(run_id));
"""

class ResearchStore:
    """V2-only DB. Never opens or migrates the V1 production SQLite file."""
    def __init__(self,path:str):
        self.path=str(path); Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as con: con.executescript(SCHEMA)
    @contextmanager
    def connect(self):
        con=sqlite3.connect(self.path,timeout=20); con.row_factory=sqlite3.Row
        try:
            yield con; con.commit()
        except Exception:
            con.rollback(); raise
        finally: con.close()
    def save_pattern_events(self,symbol,timeframe,events):
        with self.connect() as con:
            con.executemany("INSERT INTO pattern_events(symbol,timeframe,pattern,direction,pattern_at,confirmation_at,status,payload) VALUES(?,?,?,?,?,?,?,?)",
                [(symbol.upper(),timeframe,e["pattern"],e["direction"],e["pattern_time"],e.get("confirmation_time"),e["status"],json.dumps(e,default=str)) for e in events])
    def save_option_quotes(self,symbol,observed_at,chain_rows,underlying_price=None):
        rows=[]
        def n(v):
            try: return float(v) if v is not None else None
            except (TypeError,ValueError): return None
        for row in chain_rows or []:
            for field,side in (("call_options","CE"),("put_options","PE")):
                opt=row.get(field) or {}; md=opt.get("market_data") or {}; gr=opt.get("option_greeks") or {}
                key=opt.get("instrument_key")
                if not key: continue
                rows.append((observed_at,symbol.upper(),str(key),opt.get("trading_symbol"),str(opt.get("expiry") or row.get("expiry") or ""),
                    n(row.get("strike_price")),side,n(md.get("bid_price")),n(md.get("ask_price")),n(md.get("bid_qty")),n(md.get("ask_qty")),
                    n(md.get("ltp")),n(md.get("volume")),n(md.get("oi")),n(gr.get("delta")),n(gr.get("gamma")),n(gr.get("theta")),n(gr.get("vega")),
                    n(gr.get("iv")),n(underlying_price),"upstox",json.dumps(opt,default=str)))
        if rows:
            with self.connect() as con:
                con.executemany("INSERT INTO forward_option_quotes(observed_at,symbol,instrument_key,trading_symbol,expiry,strike,option_type,bid,ask,bid_qty,ask_qty,ltp,volume,oi,delta,gamma,theta,vega,iv,underlying_price,source,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",rows)
        return len(rows)
    def save_backtest(self,run_id,symbol,model,metrics,trades,config_hash,dataset_hash,period_start=None,period_end=None):
        with self.connect() as con:
            con.execute("INSERT INTO backtest_runs(run_id,created_at,symbol,model,period_start,period_end,config_hash,dataset_hash,metrics) VALUES(?,?,?,?,?,?,?,?,?)",
                (run_id,datetime.now(timezone.utc).isoformat(),symbol.upper(),model,period_start,period_end,config_hash,dataset_hash,json.dumps(metrics,default=str)))
            con.executemany("INSERT INTO backtest_trades(run_id,symbol,entry_at,exit_at,side,entry_underlying,exit_underlying,pnl_points,payload) VALUES(?,?,?,?,?,?,?,?,?)",
                [(run_id,symbol.upper(),t.get("entry_at"),t.get("exit_at"),t.get("side"),t.get("entry_underlying"),t.get("exit_underlying"),t.get("points_after_costs"),json.dumps(t,default=str)) for t in trades])
