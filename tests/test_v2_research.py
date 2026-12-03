from __future__ import annotations
import sys, unittest, tempfile, sqlite3
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from v2.patterns import detect_patterns
from v2.features import enrich_ohlcv, align_timeframes
from v2.backtest import run_backtest
from v2.option_execution import replay_long_option
from v2.research_strategy import model_signal
from v2.storage import ResearchStore

class PatternTests(unittest.TestCase):
    def frame(self,rows):
        return pd.DataFrame(rows,columns=["open","high","low","close","volume"]).assign(ts=lambda x:pd.date_range("2026-01-01",periods=len(x),freq="5min",tz="UTC"))
    def test_hammer_next_bar_confirmed(self):
        df=self.frame([(100,101,99,99.5,1000),(99.5,100,95,99.4,1500),(99.5,103,99.4,102.5,1800)])
        events=[e for e in detect_patterns(df) if e.pattern=="HAMMER"]
        self.assertTrue(events); self.assertEqual(events[0].status,"CONFIRMED")
        self.assertEqual(events[0].confirmation_index,events[0].pattern_index+1)
    def test_last_pattern_remains_pending(self):
        events=[e for e in detect_patterns(self.frame([(100,101,99,99.5,1000),(99.5,100,95,99.4,1500)])) if e.pattern=="HAMMER"]
        self.assertTrue(events); self.assertEqual(events[-1].status,"PENDING_NEXT_BAR")
    def test_doji_context_only(self):
        ev=[e for e in detect_patterns(self.frame([(100,101,99,99.9,1000),(100,101,99,100.05,1000)])) if e.pattern=="DOJI_CONTEXT"]
        self.assertTrue(ev); self.assertTrue(all(x.direction=="CONTEXT" for x in ev))
    def test_invalid_ohlc_raises(self):
        with self.assertRaises(ValueError): detect_patterns(self.frame([(100,99,98,100.5,1000)]))

    def test_pattern_formation_does_not_span_sessions(self):
        df=pd.DataFrame({"ts":["2026-01-01T09:25:00+05:30","2026-01-02T09:15:00+05:30","2026-01-02T09:20:00+05:30"],
            "open":[10,8.5,10.5],"high":[11,11,12],"low":[8,8,10],"close":[9,10.5,11.8],
            "volume":[1000,1200,1400]})
        events=[e for e in detect_patterns(df) if e.pattern=="BULLISH_ENGULFING"]
        self.assertEqual(events,[])


class FeatureTests(unittest.TestCase):
    def test_enrich_rejects_malformed_ohlc(self):
        bad = pd.DataFrame({"ts":["2024-06-25T03:45:00Z"],"open":[835.6],"high":[843.8],
            "low":[837.4],"close":[843.8],"volume":[1000]})
        with self.assertRaisesRegex(ValueError,"Malformed OHLC"):
            enrich_ohlcv(bad)

    def test_enrich_calculates_expected_indicators(self):
        df=pd.DataFrame({"ts":pd.date_range("2026-01-01",periods=80,freq="5min",tz="UTC"),
            "open":range(100,180),"high":range(101,181),"low":range(99,179),"close":range(100,180),"volume":[1000]*80})
        out=enrich_ohlcv(df)
        for c in ("ema9","ema21","ema20","ema50","rsi14","atr14","vwap","relative_volume"): self.assertIn(c,out.columns)


    def test_higher_timeframe_bars_are_not_visible_before_close(self):
        five = pd.DataFrame({
            "ts": ["2026-01-01T03:15:00Z", "2026-01-01T03:20:00Z", "2026-01-01T03:25:00Z"],
            "open": [100,101,102], "high": [101,102,103], "low": [99,100,101],
            "close": [100.5,101.5,102.5], "volume": [1000,1000,1000],
        })
        fifteen = pd.DataFrame({
            "ts": ["2026-01-01T03:15:00Z"], "open": [99], "high": [103],
            "low": [98], "close": [102], "volume": [3000],
        })
        daily = pd.DataFrame({
            "ts": ["2025-12-30T18:30:00Z", "2025-12-31T18:30:00Z"],
            "open": [90,100], "high": [101,111], "low": [89,99],
            "close": [100,110], "volume": [10000,12000],
        })
        aligned = align_timeframes(five, fifteen, daily)
        # 09:15 and 09:20 5m bars close before the 15m bar completes at 09:30 IST.
        self.assertTrue(aligned["m15_close"].iloc[:2].isna().all())
        self.assertEqual(aligned["m15_close"].iloc[2], 102.0)
        # Prior day's completed daily bar is known; current day's close is not known intraday.
        self.assertTrue((aligned["d1_close"] == 100).all())

class BacktestTests(unittest.TestCase):
    def fixture(self):
        n=260; close=[100+i*.15+((i%13)-6)*.15 for i in range(n)]
        five=pd.DataFrame({"ts":pd.date_range("2026-01-01",periods=n,freq="5min",tz="UTC"),
            "open":[x-.05 for x in close],"high":[x+.2 for x in close],"low":[x-.2 for x in close],"close":close,"volume":[1000+(i%7)*100 for i in range(n)]})
        mc=[100+i*.5 for i in range(100)]
        m15=pd.DataFrame({"ts":pd.date_range("2026-01-01",periods=100,freq="15min",tz="UTC"),
            "open":[x-.1 for x in mc],"high":[x+.3 for x in mc],"low":[x-.3 for x in mc],"close":mc,"volume":[5000]*100})
        dc=[80+i*1.5 for i in range(30)]
        daily=pd.DataFrame({"ts":pd.date_range("2025-12-01",periods=30,freq="1D",tz="Asia/Kolkata"),
            "open":[x-.3 for x in dc],"high":[x+.5 for x in dc],"low":[x-.5 for x in dc],"close":dc,"volume":[50000]*30})
        return five,m15,daily
    def test_models_a_to_d_run_with_required_inputs(self):
        five,m15,daily=self.fixture()
        news=pd.DataFrame({"published_at":["2025-12-31T23:00:00Z"],"score":[.8],"verified":[True]})
        for model in "ABCD":
            trades,metrics=run_backtest(five,model,bars_15m=m15 if model in "CD" else None,
                bars_daily=daily if model in "CD" else None,news_events=news if model=="D" else None)
            self.assertEqual(metrics["model"],model); self.assertIn("Underlying-direction proxy",metrics["label"])
            self.assertIsInstance(trades,pd.DataFrame)
    def test_models_c_d_refuse_missing_timeframes(self):
        five,_,_=self.fixture()
        with self.assertRaisesRegex(ValueError,"15-minute"): run_backtest(five,"C")
        with self.assertRaisesRegex(ValueError,"15-minute"): run_backtest(five,"D")
    def test_too_short_history_rejected(self):
        df=pd.DataFrame({"open":[1]*20,"high":[2]*20,"low":[.5]*20,"close":[1]*20,"volume":[100]*20})
        with self.assertRaises(ValueError): run_backtest(df,"A")

class OptionReplayTests(unittest.TestCase):
    def test_ask_entry_bid_exit_costs(self):
        q=pd.DataFrame({"observed_at":["2026-01-01T03:45:00Z","2026-01-01T03:50:00Z"],
            "instrument_key":["NSE_FO|TEST"]*2,"bid":[19.8,24.5],"ask":[20,24.8]})
        r=replay_long_option(q,symbol="RELIANCE",instrument_key="NSE_FO|TEST",signal_time="2026-01-01T03:45:00Z",
            exit_time="2026-01-01T03:50:00Z",quantity=500,cost_per_side_inr=10)
        self.assertEqual(r.status,"CLOSED"); self.assertEqual(r.entry_ask,20); self.assertEqual(r.exit_bid,24.5)
        self.assertEqual(r.net_pnl,2230)
    def test_missing_exit_bid_unresolved(self):
        q=pd.DataFrame({"observed_at":["2026-01-01T03:45:00Z","2026-01-01T03:50:00Z"],
            "instrument_key":["NSE_FO|TEST"]*2,"bid":[19.8,0],"ask":[20,20.2]})
        r=replay_long_option(q,symbol="RELIANCE",instrument_key="NSE_FO|TEST",signal_time="2026-01-01T03:45:00Z",
            exit_time="2026-01-01T03:50:00Z",quantity=500)
        self.assertEqual(r.status,"UNRESOLVED"); self.assertIsNone(r.exit_bid); self.assertIsNone(r.net_pnl)

    def test_session_boundary_does_not_confirm_pattern(self):
        df = pd.DataFrame({
            "ts": ["2026-01-01T09:25:00+05:30", "2026-01-02T09:15:00+05:30"],
            "open": [99.5, 99.5], "high": [100, 103], "low": [95, 99.4],
            "close": [99.4, 102.5], "volume": [1500, 1800],
        })
        events = [e for e in detect_patterns(df) if e.pattern == "HAMMER"]
        self.assertTrue(events)
        self.assertEqual(events[0].status, "EXPIRED_SESSION_BOUNDARY")

    def test_research_score_news_sign_matches_trade_direction(self):
        from v2.patterns import PatternEvent
        pattern = PatternEvent("HAMMER", "BULLISH", 1, "t", 10, 8, 9.8, 2, "t2", 10.2, "CONFIRMED", 8)
        bull = model_signal("D", direction="BULLISH", pattern=pattern, trend15=1, price_location=1,
            vwap_momentum=1, relative_volume=1, market_sector=1, news_score=0.8, news_verified=True)
        bear = model_signal("D", direction="BEARISH", pattern=pattern, trend15=-1, price_location=-1,
            vwap_momentum=-1, relative_volume=1, market_sector=-1, news_score=0.8, news_verified=True)
        self.assertGreater(bull.score, bear.score)
        self.assertFalse(bear.entry_allowed)

    def test_legacy_option_rows_get_bid_ask_quality_backfilled(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"legacy.db"
            con=sqlite3.connect(path)
            con.execute("""CREATE TABLE forward_option_quotes(
                id INTEGER PRIMARY KEY AUTOINCREMENT,observed_at TEXT NOT NULL,symbol TEXT NOT NULL,
                instrument_key TEXT NOT NULL,trading_symbol TEXT,expiry TEXT,strike REAL,option_type TEXT,
                bid REAL,ask REAL,bid_qty REAL,ask_qty REAL,ltp REAL,volume REAL,oi REAL,delta REAL,
                gamma REAL,theta REAL,vega REAL,iv REAL,underlying_price REAL,source TEXT,payload TEXT)""")
            con.execute("INSERT INTO forward_option_quotes(observed_at,symbol,instrument_key,bid,ask) VALUES(?,?,?,?,?)",
                ("2026-12-03T07:37:58+05:30","RELIANCE","NSE_FO|GOOD",20.0,20.2))
            con.execute("INSERT INTO forward_option_quotes(observed_at,symbol,instrument_key,bid,ask) VALUES(?,?,?,?,?)",
                ("2026-12-03T07:37:58+05:30","DIVISLAB","NSE_FO|BAD",0.0,20.2))
            con.commit(); con.close()
            ResearchStore(str(path))
            # sqlite3.Connection.__exit__ commits/rolls back but does not close the handle.
            # Close explicitly so Windows can remove the TemporaryDirectory database file.
            check=sqlite3.connect(path)
            try:
                rows=check.execute("SELECT bid_ask_status,session_status FROM forward_option_quotes ORDER BY id").fetchall()
            finally:
                check.close()
            self.assertEqual(rows[0],("TWO_SIDED_VALID","PREMARKET_LEGACY"))
            self.assertEqual(rows[1],("MISSING_OR_ZERO_BID","PREMARKET_LEGACY"))

    def test_research_option_archive_persists_bid_ask_greeks(self):
        with tempfile.TemporaryDirectory() as d:
            store = ResearchStore(str(Path(d) / "research.db"))
            chain = [{"expiry": "2026-12-29", "strike_price": 1400,
                "call_options": {"instrument_key": "NSE_FO|TEST", "trading_symbol": "TEST CE",
                    "market_data": {"bid_price": 20, "ask_price": 20.2, "bid_qty": 100, "ask_qty": 90, "ltp": 20.1, "volume": 3000, "oi": 10000},
                    "option_greeks": {"delta": .5, "gamma": .01, "theta": -.2, "vega": .1, "iv": .25}}}]
            self.assertEqual(store.save_option_quotes("RELIANCE", "2026-12-01T10:00:00+05:30", chain, 1400), 1)
            with store.connect() as con:
                row = con.execute("SELECT bid,ask,delta,theta,iv,bid_ask_status,quote_timestamp_basis FROM forward_option_quotes").fetchone()
            self.assertEqual(tuple(row), (20.0, 20.2, .5, -.2, .25, "TWO_SIDED_VALID", "LOCAL_CAPTURE_ONLY"))

if __name__=="__main__": unittest.main(verbosity=2)
