from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


class Store:
    """SQLite archive shared by all symbols in the V1 universe."""

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    @staticmethod
    def _ensure_column(c, table: str, column: str, declaration: str):
        present = {row[1] for row in c.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in present:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")

    def init(self):
        with self.connect() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS snapshots (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
              spot REAL, nifty REAL, vix REAL, score REAL, decision TEXT,
              payload TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT 'RELIANCE'
            );
            CREATE TABLE IF NOT EXISTS news (
              id TEXT PRIMARY KEY, published_at TEXT, retrieved_at TEXT,
              title TEXT, summary TEXT, url TEXT, source TEXT, trust REAL,
              score REAL, sentiment TEXT, raw TEXT,
              symbol TEXT NOT NULL DEFAULT 'RELIANCE'
            );
            CREATE TABLE IF NOT EXISTS signals (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
              decision TEXT, score REAL, reasons TEXT, payload TEXT,
              symbol TEXT NOT NULL DEFAULT 'RELIANCE'
            );
            CREATE TABLE IF NOT EXISTS paper_trades (
              id INTEGER PRIMARY KEY AUTOINCREMENT, opened_at TEXT NOT NULL,
              closed_at TEXT, state TEXT NOT NULL, side TEXT NOT NULL,
              trading_symbol TEXT, instrument_key TEXT, expiry TEXT, strike REAL,
              option_type TEXT, lot_size INTEGER, quantity INTEGER,
              entry_price REAL, exit_price REAL, stop_price REAL, target_price REAL,
              gross_pnl REAL, net_pnl REAL, close_reason TEXT, payload TEXT,
              underlying_symbol TEXT NOT NULL DEFAULT 'RELIANCE'
            );
            CREATE TABLE IF NOT EXISTS market_bars (
              instrument_key TEXT NOT NULL, ts TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, volume REAL,
              PRIMARY KEY(instrument_key, ts)
            );
            CREATE TABLE IF NOT EXISTS option_quotes (
              ts TEXT NOT NULL, expiry TEXT, instrument_key TEXT NOT NULL, trading_symbol TEXT,
              option_type TEXT, strike REAL, ltp REAL, bid REAL, ask REAL, volume REAL, oi REAL,
              delta REAL, iv REAL, lot_size INTEGER,
              underlying_symbol TEXT NOT NULL DEFAULT 'RELIANCE',
              PRIMARY KEY(ts, instrument_key)
            );
            CREATE TABLE IF NOT EXISTS kv (
              key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            """)
            # Safe in-place migration: the user's existing RELIANCE records remain intact.
            self._ensure_column(c, "snapshots", "symbol", "TEXT NOT NULL DEFAULT 'RELIANCE'")
            self._ensure_column(c, "news", "symbol", "TEXT NOT NULL DEFAULT 'RELIANCE'")
            self._ensure_column(c, "signals", "symbol", "TEXT NOT NULL DEFAULT 'RELIANCE'")
            self._ensure_column(c, "paper_trades", "underlying_symbol", "TEXT NOT NULL DEFAULT 'RELIANCE'")
            self._ensure_column(c, "paper_trades", "net_pnl", "REAL")
            self._ensure_column(c, "option_quotes", "underlying_symbol", "TEXT NOT NULL DEFAULT 'RELIANCE'")
            c.executescript("""
            CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON snapshots(ts);
            CREATE INDEX IF NOT EXISTS idx_snapshots_symbol_id ON snapshots(symbol,id DESC);
            CREATE INDEX IF NOT EXISTS idx_signals_ts ON signals(ts);
            CREATE INDEX IF NOT EXISTS idx_signals_symbol_id ON signals(symbol,id DESC);
            CREATE INDEX IF NOT EXISTS idx_trades_state ON paper_trades(state);
            CREATE INDEX IF NOT EXISTS idx_trades_symbol_state ON paper_trades(underlying_symbol,state);
            CREATE INDEX IF NOT EXISTS idx_news_symbol_date ON news(symbol,published_at);
            """)

    def save_snapshot(self, payload: dict):
        symbol = str(payload.get("symbol") or "RELIANCE").upper()
        with self.connect() as c:
            c.execute("""INSERT INTO snapshots(ts,spot,nifty,vix,score,decision,payload,symbol)
                VALUES(?,?,?,?,?,?,?,?)""", (
                payload.get("ts", now_ist()), payload.get("spot"), payload.get("nifty"),
                payload.get("vix"), payload.get("score"), payload.get("decision"),
                json.dumps(payload, default=str), symbol))

    def latest_snapshot(self, symbol: str | None = None):
        with self.connect() as c:
            if symbol:
                r = c.execute("SELECT payload FROM snapshots WHERE symbol=? ORDER BY id DESC LIMIT 1",
                              (symbol.upper(),)).fetchone()
            else:
                r = c.execute("SELECT payload FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
            return json.loads(r[0]) if r else None

    def latest_snapshots(self, symbols: list[str] | None = None) -> dict[str, dict]:
        with self.connect() as c:
            if symbols:
                out = {}
                for symbol in symbols:
                    r = c.execute("SELECT payload FROM snapshots WHERE symbol=? ORDER BY id DESC LIMIT 1",
                                  (symbol.upper(),)).fetchone()
                    if r:
                        payload = json.loads(r[0])
                        out[symbol.upper()] = payload
                return out
            rows = c.execute("""SELECT s.symbol,s.payload FROM snapshots s
                JOIN (SELECT symbol,MAX(id) AS max_id FROM snapshots GROUP BY symbol) latest
                ON s.id=latest.max_id ORDER BY s.symbol""").fetchall()
            return {str(r[0]).upper(): json.loads(r[1]) for r in rows}

    def save_news(self, item: dict):
        symbol = str(item.get("symbol") or "RELIANCE").upper()
        with self.connect() as c:
            c.execute("""INSERT OR IGNORE INTO news
            (id,published_at,retrieved_at,title,summary,url,source,trust,score,sentiment,raw,symbol)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (
                item["id"], item.get("published_at"), item.get("retrieved_at", now_ist()),
                item.get("title"), item.get("summary"), item.get("url"), item.get("source"),
                item.get("trust", 0.5), item.get("score", 0), item.get("sentiment", "neutral"),
                json.dumps(item, default=str), symbol))

    def recent_news(self, limit: int = 80, symbol: str | None = None):
        with self.connect() as c:
            if symbol:
                rows = c.execute("""SELECT * FROM news WHERE symbol=?
                    ORDER BY COALESCE(published_at,retrieved_at) DESC LIMIT ?""",
                    (symbol.upper(), limit)).fetchall()
            else:
                rows = c.execute("SELECT * FROM news ORDER BY COALESCE(published_at,retrieved_at) DESC LIMIT ?",
                                  (limit,)).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                try:
                    raw = json.loads(item.get("raw") or "{}")
                    raw.update({k: item.get(k) for k in ("id", "published_at", "retrieved_at", "title", "summary", "url", "source", "trust", "score", "sentiment", "symbol")})
                    item = raw
                except Exception:
                    pass
                result.append(item)
            return result

    def save_signal(self, payload: dict):
        symbol = str(payload.get("symbol") or "RELIANCE").upper()
        with self.connect() as c:
            c.execute("INSERT INTO signals(ts,decision,score,reasons,payload,symbol) VALUES(?,?,?,?,?,?)", (
                payload.get("ts", now_ist()), payload.get("decision"), payload.get("score"),
                json.dumps(payload.get("reasons", [])), json.dumps(payload, default=str), symbol))

    def signals(self, limit=100, symbol: str | None = None):
        with self.connect() as c:
            if symbol:
                rows = c.execute("SELECT * FROM signals WHERE symbol=? ORDER BY id DESC LIMIT ?",
                                 (symbol.upper(), limit)).fetchall()
            else:
                rows = c.execute("SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def open_trade(self, symbol: str | None = None):
        with self.connect() as c:
            if symbol:
                r = c.execute("""SELECT * FROM paper_trades WHERE state='OPEN' AND underlying_symbol=?
                    ORDER BY id DESC LIMIT 1""", (symbol.upper(),)).fetchone()
            else:
                r = c.execute("SELECT * FROM paper_trades WHERE state='OPEN' ORDER BY id DESC LIMIT 1").fetchone()
            return dict(r) if r else None

    def open_trades(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM paper_trades WHERE state='OPEN' ORDER BY id DESC").fetchall()]

    def open_paper_trade(self, t: dict):
        with self.connect() as c:
            c.execute("""INSERT INTO paper_trades
            (opened_at,state,side,trading_symbol,instrument_key,expiry,strike,option_type,lot_size,quantity,
             entry_price,stop_price,target_price,payload,underlying_symbol)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                t["opened_at"], "OPEN", t["side"], t.get("trading_symbol"), t.get("instrument_key"),
                t.get("expiry"), t.get("strike"), t.get("option_type"), t.get("lot_size"),
                t.get("quantity"), t.get("entry_price"), t.get("stop_price"), t.get("target_price"),
                json.dumps(t, default=str), str(t.get("underlying_symbol") or "RELIANCE").upper()))

    def close_trade(self, trade_id: int, exit_price: float, reason: str, costs_per_side: float = 0):
        with self.connect() as c:
            r = c.execute("SELECT * FROM paper_trades WHERE id=? AND state='OPEN'", (trade_id,)).fetchone()
            if not r:
                return
            gross = (float(exit_price) - float(r["entry_price"])) * int(r["quantity"])
            cost = float(costs_per_side) * 2
            c.execute("""UPDATE paper_trades SET state='CLOSED',closed_at=?,exit_price=?,gross_pnl=?,net_pnl=?,
              close_reason=? WHERE id=?""", (now_ist(), exit_price, gross, gross - cost, reason, trade_id))

    def trades(self, limit=200, symbol: str | None = None):
        with self.connect() as c:
            if symbol:
                rows = c.execute("SELECT * FROM paper_trades WHERE underlying_symbol=? ORDER BY id DESC LIMIT ?",
                                 (symbol.upper(), limit)).fetchall()
            else:
                rows = c.execute("SELECT * FROM paper_trades ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def save_market_bars(self, instrument_key: str, rows: list):
        with self.connect() as c:
            for r in rows or []:
                if len(r) < 6:
                    continue
                c.execute("INSERT OR REPLACE INTO market_bars(instrument_key,ts,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?)", (
                    instrument_key, str(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5] or 0)))

    def save_option_quotes(self, ts: str, expiry: str, chain: list, symbol: str = "RELIANCE"):
        with self.connect() as c:
            for row in chain or []:
                strike = row.get("strike_price")
                for field, side in (("call_options", "CE"), ("put_options", "PE")):
                    opt = row.get(field) or {}
                    md = opt.get("market_data") or {}
                    gr = opt.get("option_greeks") or {}
                    key = opt.get("instrument_key")
                    if not key:
                        continue
                    def n(v):
                        try:
                            return float(v) if v is not None else None
                        except (TypeError, ValueError):
                            return None
                    c.execute("""INSERT OR REPLACE INTO option_quotes
                    (ts,expiry,instrument_key,trading_symbol,option_type,strike,ltp,bid,ask,volume,oi,delta,iv,lot_size,underlying_symbol)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                        ts, expiry, str(key), opt.get("trading_symbol"), side, n(strike), n(md.get("ltp")),
                        n(md.get("bid_price")), n(md.get("ask_price")), n(md.get("volume")), n(md.get("oi")),
                        n(gr.get("delta")), n(gr.get("iv")), opt.get("lot_size"), symbol.upper()))

    def load_bars(self, instrument_key: str):
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM market_bars WHERE instrument_key=? ORDER BY ts", (instrument_key,)).fetchall()]

    def option_archive_count(self, symbol: str | None = None):
        with self.connect() as c:
            if symbol:
                return int(c.execute("SELECT COUNT(*) FROM option_quotes WHERE underlying_symbol=?", (symbol.upper(),)).fetchone()[0])
            return int(c.execute("SELECT COUNT(*) FROM option_quotes").fetchone()[0])

    def set_value(self, key: str, value: dict):
        with self.connect() as c:
            c.execute("""INSERT INTO kv(key,value,updated_at) VALUES(?,?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
                (key, json.dumps(value, default=str), now_ist()))

    def get_value(self, key: str):
        with self.connect() as c:
            r = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            return json.loads(r[0]) if r else None
