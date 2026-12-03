from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from v2.live_shadow import _completed, _news_evidence, run_shadow_scan
from v2.decision_summary import build_overview_row, build_overview

IST=ZoneInfo("Asia/Kolkata")


class FakeNewsApi:
    _v2_symbol_keys={"RELIANCE":"NSE_EQ|INE002A01018"}
    def __init__(self,items): self.items=items
    def market_news(self,key): return self.items


class LiveShadowTests(unittest.TestCase):
    def test_shadow_scan_closed_day_fails_closed_without_api(self):
        report=run_shadow_scan(now=datetime(2026,12,5,10,0,tzinfo=IST),settings={})
        self.assertEqual(report["market_state"],"CLOSED")
        self.assertFalse(report["paper_orders_sent"])
        self.assertEqual(report["symbols"],[])

    def test_shadow_scan_waits_until_0930(self):
        report=run_shadow_scan(now=datetime(2026,12,3,9,25,tzinfo=IST),settings={})
        self.assertEqual(report["market_state"],"OPENING_WAIT")
        self.assertFalse(report["paper_orders_sent"])

    def test_shadow_scan_closes_entry_window_at_1445(self):
        report=run_shadow_scan(now=datetime(2026,12,3,14,45,tzinfo=IST),settings={})
        self.assertEqual(report["market_state"],"ENTRY_WINDOW_CLOSED")
        self.assertFalse(report["paper_orders_sent"])

    def test_official_issuer_domain_is_not_misrepresented_as_fact_verified(self):
        now=datetime(2026,12,3,10,0,tzinfo=IST)
        api=FakeNewsApi([{"title":"Reliance Industries announces major contract order growth",
            "url":"https://www.ril.com/investor/resource-center/corporate-announcements/123",
            "published_at":"2026-12-03T09:30:00+05:30","source":"RIL"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertTrue(result["source_domain_approved"])
        self.assertFalse(result["verified"])
        self.assertGreater(result["score"],0)

    def test_unknown_news_domain_is_not_source_verified(self):
        now=datetime(2026,12,3,10,0,tzinfo=IST)
        api=FakeNewsApi([{"title":"Reliance Industries announces strong growth",
            "url":"https://random-blog.example/story",
            "published_at":"2026-12-03T09:30:00+05:30","source":"Blog"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertFalse(result["verified"])


    def test_overview_never_presents_watch_as_buy_instruction(self):
        row=build_overview_row({
            "symbol":"RELIANCE","decision":"SETUP WATCH — NOT TRADE READY",
            "directional_bias":"BULLISH","pattern":{"status":"CONFIRMED","pattern":"HAMMER","invalidation_level":1370},
            "option":{"trading_symbol":"RELIANCE 1400 CE","strike":1400,"option_type":"CE","expiry":"2026-12-29",
                "lot_size":500,"bid":20,"ask":20.5,"bid_qty":1000,"ask_qty":1000,
                "spread_pct":.024,"premium_per_lot_inr":10250,"quote_timestamp_basis":"REST local capture only"},
            "underlying":{"spot":1385,"last_trade_time":"2026-12-03T10:00:00+05:30"},
            "gates":{"pattern":True,"verified_news":False},"paper_entry_eligible":False,
            "reasons":["News gate blocked."],"entry_trigger":"Wait for approved live feed.",
        })
        self.assertEqual(row["Decision"],"SETUP WATCH — NOT APPROVED")
        self.assertEqual(row["Option SL"],"NOT VALIDATED")
        self.assertEqual(row["Option target"],"NOT VALIDATED")
        self.assertEqual(row["Gate status"],"BLOCKED")


    def test_overview_always_contains_all_five_watchlist_symbols(self):
        frame=build_overview([])
        self.assertEqual(list(frame["Stock"]),["RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB"])
        self.assertTrue((frame["Decision"]=="NO CURRENT SCAN").all())
\nif __name__=="__main__":
    unittest.main(verbosity=2)
