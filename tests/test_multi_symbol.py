import tempfile
import unittest
from pathlib import Path
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

from app.storage import Store
from app.engine import MultiSymbolEngine
from app.paper import paper_agent
from app.news import NewsCollector
import sqlite3


def base_cfg(db_path):
    return {
        "token": "mock-token",
        "db_path_abs": str(db_path),
        "app": {
            "symbol": "RELIANCE",
            "underlying_key": "NSE_EQ|INE002A01018",
            "nifty_key": "NSE_INDEX|Nifty 50",
            "india_vix_key": "NSE_INDEX|India VIX",
            "isin": "INE002A01018",
        },
        "polling": {"quote_seconds": 10, "candles_seconds": 30,
                    "option_chain_seconds": 30, "news_seconds": 300,
                    "fundamentals_hours": 24},
        "strategy": {
            "weights": {"news": .25, "technical": .4, "market": .2, "fundamentals": .15},
            "signal_threshold": .58, "minimum_data_quality": .85,
            "minimum_news_score_abs": .1, "require_news_for_entry": True,
            "no_entry_before": "09:30", "no_new_entry_after": "14:45",
            "force_exit_at": "15:20", "minimum_candles": 25,
            "minimum_option_volume": 100, "minimum_option_oi": 1000,
            "maximum_spread_pct": .025, "preferred_delta_min": .35,
            "preferred_delta_max": .65, "avoid_expiry_within_days": 1,
        },
        "paper": {"enabled": True, "max_open_positions": 1,
                  "max_entries_per_day": 2, "stop_loss_pct": .20,
                  "target_pct": .35, "assumed_lots": 1, "max_lots": 1,
                  "max_premium_per_trade_inr": 0, "transaction_cost_per_side_inr": 0},
        "news": {"max_age_hours": 36, "rss_feeds": []},
        "universe": [
            {"symbol": "RELIANCE", "name": "Reliance Industries", "news_aliases": ["Reliance Industries", "RIL"]},
            {"symbol": "HDFCBANK", "name": "HDFC Bank", "news_aliases": ["HDFC Bank"]},
            {"symbol": "TMPV", "name": "Tata Motors Passenger Vehicles", "news_aliases": ["Tata Motors Passenger Vehicles"]},
            {"symbol": "INFY", "name": "Infosys", "news_aliases": ["Infosys"]},
            {"symbol": "DIVISLAB", "name": "Divi's Laboratories", "news_aliases": ["Divi's Laboratories"]},
        ],
    }


class MultiSymbolTests(unittest.TestCase):
    def test_store_reads_latest_snapshot_per_symbol(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(str(Path(d) / "multi.db"))
            store.save_snapshot({"symbol": "RELIANCE", "ts": "2026-12-01T10:00:00+05:30", "decision": "NO TRADE"})
            store.save_snapshot({"symbol": "INFY", "ts": "2026-12-01T10:00:01+05:30", "decision": "BUY CE"})
            store.save_snapshot({"symbol": "RELIANCE", "ts": "2026-12-01T10:00:02+05:30", "decision": "WAIT"})
            latest = store.latest_snapshots(["RELIANCE", "INFY"])
            self.assertEqual(latest["RELIANCE"]["decision"], "WAIT")
            self.assertEqual(latest["INFY"]["decision"], "BUY CE")

    def test_portfolio_paper_position_cap_applies_across_symbols(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(str(Path(d) / "multi.db"))
            store.open_paper_trade({
                "opened_at": "2026-12-01T10:00:00+05:30", "underlying_symbol": "RELIANCE",
                "side": "BUY CE", "trading_symbol": "RELIANCE TEST CE",
                "instrument_key": "NSE_FO|REL1", "expiry": "2026-12-29",
                "strike": 1400, "option_type": "CE", "lot_size": 500,
                "quantity": 500, "entry_price": 20, "stop_price": 16, "target_price": 27,
            })
            cfg = base_cfg(Path(d) / "unused.db")
            candidate = {"option_type": "CE", "instrument_key": "NSE_FO|INFY1",
                         "trading_symbol": "INFY TEST CE", "expiry": "2026-12-29",
                         "strike": 1200, "ask": 15, "bid": 14.8, "lot_size": 400}
            result = paper_agent(store, {"decision": "BUY CE", "entry_allowed": True,
                                         "option": candidate}, [], cfg, market_open=True, symbol="INFY")
            self.assertEqual(result["status"], "portfolio_position_limit_reached")
            self.assertEqual(len(store.open_trades()), 1)

    def test_multi_engine_resolves_only_exact_nse_equity_with_stock_options(self):
        class FakeApi:
            def __init__(self, token):
                self.token = token
            def search_instrument(self, query, exchanges="NSE", segments="EQ", records=30):
                return [{"segment": "NSE_EQ", "trading_symbol": query,
                         "instrument_key": f"NSE_EQ|{query}", "isin": f"ISIN-{query}"}]
            def option_contracts(self, key):
                expiry = (date.today() + timedelta(days=28)).isoformat()
                return [{"instrument_key": f"NSE_FO|{key.split('|')[-1]}CE", "expiry": expiry,
                         "lot_size": 100, "trading_symbol": f"{key.split('|')[-1]} CE"}]

        with tempfile.TemporaryDirectory() as d:
            cfg = base_cfg(Path(d) / "multi.db")
            with patch("app.engine.UpstoxClient", FakeApi):
                desk = MultiSymbolEngine(cfg)
                try:
                    self.assertEqual(set(desk.engines), {"RELIANCE", "HDFCBANK", "TMPV", "INFY", "DIVISLAB"})
                    self.assertFalse(desk.unavailable)
                    self.assertEqual(desk.engines["INFY"].cfg["app"]["isin"], "ISIN-INFY")
                finally:
                    desk.shutdown()

    def test_multi_engine_cycle_saves_one_report_for_each_stock(self):
        class FakeApi:
            def __init__(self, token):
                self.token = token
            def search_instrument(self, query, exchanges="NSE", segments="EQ", records=30):
                return [{"segment": "NSE_EQ", "trading_symbol": query,
                         "instrument_key": f"NSE_EQ|{query}", "isin": f"ISIN-{query}"}]
            def option_contracts(self, key):
                expiry = (date.today() + timedelta(days=28)).isoformat()
                return [{"instrument_key": f"NSE_FO|{key.split('|')[-1]}CE", "expiry": expiry,
                         "lot_size": 100, "trading_symbol": f"{key.split('|')[-1]} CE"},
                        {"instrument_key": f"NSE_FO|{key.split('|')[-1]}PE", "expiry": expiry,
                         "lot_size": 100, "trading_symbol": f"{key.split('|')[-1]} PE"}]
            def quote(self, key):
                if "Nifty 50" in key:
                    price = 26000.0
                elif "India VIX" in key:
                    price = 16.0
                else:
                    price = 1000.0
                return {"last_price": price, "timestamp": int(datetime.now(ZoneInfo("Asia/Kolkata")).timestamp()*1000),
                        "ohlc": {"close": price*0.998}}
            def get(self, path, params=None):
                return {"data": {"status": "NORMAL_CLOSE"}}
            def candles(self, key, interval=5, days=12):
                now = datetime.now(ZoneInfo("Asia/Kolkata"))
                return [[(now-timedelta(minutes=5*(24-i))).isoformat(), 990+i*.4, 992+i*.4, 989+i*.4, 991+i*.4, 1000] for i in range(25)]
            def intraday_candles(self, key, interval=5):
                return self.candles(key, interval)
            def option_chain(self, key, expiry):
                base = key.split("|")[-1]
                return [{"strike_price": 1000,
                    "call_options": {"instrument_key": f"NSE_FO|{base}CE",
                        "market_data": {"ltp": 20, "bid_price": 19.8, "ask_price": 20.1,
                            "bid_qty": 100, "ask_qty": 100, "volume": 5000, "oi": 12000},
                        "option_greeks": {"delta": .5, "iv": .25}},
                    "put_options": {"instrument_key": f"NSE_FO|{base}PE",
                        "market_data": {"ltp": 19, "bid_price": 18.8, "ask_price": 19.1,
                            "bid_qty": 100, "ask_qty": 100, "volume": 4000, "oi": 10000},
                        "option_greeks": {"delta": -.5, "iv": .26}}}]

        with tempfile.TemporaryDirectory() as d:
            cfg = base_cfg(Path(d) / "multi-cycle.db")
            with patch("app.engine.UpstoxClient", FakeApi):
                desk = MultiSymbolEngine(cfg)
                try:
                    results = desk.cycle_all(allow_background=False)
                    self.assertEqual(set(results), {"RELIANCE", "HDFCBANK", "TMPV", "INFY", "DIVISLAB"})
                    saved = desk.store.latest_snapshots(list(results))
                    self.assertEqual(set(saved), set(results))
                    for symbol, report in saved.items():
                        self.assertEqual(report["symbol"], symbol)
                        self.assertEqual(report["decision"], "PRE-MARKET SCENARIO")
                        self.assertEqual(report["execution_mode"], "PAPER_ONLY")
                finally:
                    desk.shutdown()


    def test_news_collector_uses_symbol_specific_aliases(self):
        cfg = base_cfg(Path("unused.db"))
        cfg["app"]["symbol"] = "INFY"
        cfg["news"]["entity_terms"] = ["infosys", "infy"]
        collector = NewsCollector(cfg)
        self.assertTrue(collector._matches_entity("Infosys announces a new deal"))
        self.assertTrue(collector._matches_entity("INFY shares move higher"))
        self.assertFalse(collector._matches_entity("Reliance Industries announces a deal"))

    def test_store_migrates_legacy_single_symbol_schema(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "legacy.db"
            con = sqlite3.connect(db)
            con.executescript("""
                CREATE TABLE snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
                  spot REAL, nifty REAL, vix REAL, score REAL, decision TEXT, payload TEXT NOT NULL);
                CREATE TABLE news (id TEXT PRIMARY KEY, published_at TEXT, retrieved_at TEXT,
                  title TEXT, summary TEXT, url TEXT, source TEXT, trust REAL, score REAL, sentiment TEXT, raw TEXT);
                CREATE TABLE signals (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
                  decision TEXT, score REAL, reasons TEXT, payload TEXT);
                CREATE TABLE paper_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, opened_at TEXT NOT NULL,
                  closed_at TEXT, state TEXT NOT NULL, side TEXT NOT NULL, trading_symbol TEXT, instrument_key TEXT,
                  expiry TEXT, strike REAL, option_type TEXT, lot_size INTEGER, quantity INTEGER, entry_price REAL,
                  exit_price REAL, stop_price REAL, target_price REAL, gross_pnl REAL, close_reason TEXT, payload TEXT);
                CREATE TABLE option_quotes (ts TEXT NOT NULL, expiry TEXT, instrument_key TEXT NOT NULL,
                  trading_symbol TEXT, option_type TEXT, strike REAL, ltp REAL, bid REAL, ask REAL, volume REAL,
                  oi REAL, delta REAL, iv REAL, lot_size INTEGER, PRIMARY KEY(ts,instrument_key));
                INSERT INTO snapshots(ts, payload) VALUES('2026-12-01T09:00:00+05:30','{\"decision\":\"NO TRADE\"}');
            """)
            con.commit()
            con.close()
            store = Store(str(db))
            with store.connect() as migrated:
                for table, column in (("snapshots", "symbol"), ("news", "symbol"),
                                      ("signals", "symbol"), ("paper_trades", "underlying_symbol"),
                                      ("paper_trades", "net_pnl"), ("option_quotes", "underlying_symbol")):
                    names = {row[1] for row in migrated.execute(f"PRAGMA table_info({table})").fetchall()}
                    self.assertIn(column, names)
            self.assertEqual(store.latest_snapshot()["decision"], "NO TRADE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
