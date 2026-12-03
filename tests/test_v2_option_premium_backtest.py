from __future__ import annotations

import unittest
import pandas as pd

from scripts.backtest_option_premiums_v2 import _simulate, _summary


class OptionPremiumGridTests(unittest.TestCase):
    def candidate(self):
        return {
            "signal_id": 1,
            "signal_at": "2026-12-03T03:45:00+00:00",
            "payload": {
                "symbol": "RELIANCE",
                "decision": "SETUP WATCH — NOT TRADE READY",
                "pattern": {"pattern_time": "2026-12-03T09:35:00+05:30"},
                "option": {
                    "instrument_key": "NSE_FO|TEST",
                    "trading_symbol": "RELIANCE26DEC1400CE",
                    "expiry": "2026-12-29",
                    "strike": 1400,
                    "option_type": "CE",
                    "lot_size": 500,
                    "live_feed_fresh": True
                }
            }
        }

    def quotes(self):
        return pd.DataFrame([
            {"observed_at":"2026-12-03T03:45:02Z","instrument_key":"NSE_FO|TEST",
             "bid":20.0,"ask":20.2,"bid_qty":1000,"ask_qty":1000,"delta":0.50,"volume":5000,"oi":20000},
            {"observed_at":"2026-12-03T03:50:00Z","instrument_key":"NSE_FO|TEST",
             "bid":24.5,"ask":24.8,"bid_qty":1000,"ask_qty":1000,"delta":0.52,"volume":6000,"oi":21000},
        ])

    def test_option_grid_buys_ask_and_exits_observed_bid(self):
        trade=_simulate(self.candidate(),self.quotes(),.15,.20,60,
            __import__("datetime").time(15,20),5.0)
        self.assertEqual(trade["status"],"CLOSED")
        self.assertEqual(trade["entry_ask"],20.2)
        self.assertEqual(trade["exit_bid"],24.5)
        self.assertEqual(trade["exit_reason"],"TARGET")
        self.assertAlmostEqual(trade["gross_pnl_inr"],2150.0,places=2)
        self.assertAlmostEqual(trade["estimated_costs_inr"],11.175,places=2)

    def test_missing_exit_bid_does_not_fabricate_pnl(self):
        q=self.quotes().iloc[:1].copy()
        trade=_simulate(self.candidate(),q,.15,.40,60,
            __import__("datetime").time(15,20),5.0)
        self.assertEqual(trade["status"],"UNRESOLVED")
        self.assertIsNone(trade.get("net_pnl_inr"))

    def test_summary_reports_unresolved_sample_size(self):
        trades=[
            {"status":"CLOSED","net_pnl_inr":100.0},
            {"status":"CLOSED","net_pnl_inr":-50.0},
            {"status":"UNRESOLVED"},
        ]
        result=_summary(trades,.20,.30)
        self.assertEqual(result["signals_considered"],3)
        self.assertEqual(result["closed_trades"],2)
        self.assertEqual(result["unresolved"],1)
        self.assertEqual(result["net_pnl_inr"],50.0)
        self.assertEqual(result["status"],"RESEARCH_ONLY_NOT_APPROVED")



    def test_stale_last_bid_is_not_used_for_time_exit(self):
        q=self.quotes().copy()
        q.loc[1,"bid"]=21.0
        q.loc[1,"ask"]=21.2
        trade=_simulate(self.candidate(),q,.15,.40,60,
            __import__("datetime").time(15,20),5.0)
        self.assertEqual(trade["status"],"UNRESOLVED")
        self.assertIn("stale",trade["reason"].lower())
        self.assertIsNone(trade.get("net_pnl_inr"))

if __name__=="__main__":
    unittest.main(verbosity=2)
