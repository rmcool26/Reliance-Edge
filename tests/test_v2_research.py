from __future__ import annotations
import sys, unittest
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from v2.patterns import detect_patterns
from v2.features import enrich_ohlcv
from v2.backtest import run_backtest
from v2.option_execution import replay_long_option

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

class FeatureTests(unittest.TestCase):
    def test_enrich_calculates_expected_indicators(self):
        df=pd.DataFrame({"ts":pd.date_range("2026-01-01",periods=80,freq="5min",tz="UTC"),
            "open":range(100,180),"high":range(101,181),"low":range(99,179),"close":range(100,180),"volume":[1000]*80})
        out=enrich_ohlcv(df)
        for c in ("ema9","ema21","ema20","ema50","rsi14","atr14","vwap","relative_volume"): self.assertIn(c,out.columns)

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

if __name__=="__main__": unittest.main(verbosity=2)
