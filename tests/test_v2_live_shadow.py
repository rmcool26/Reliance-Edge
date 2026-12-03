from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from v2.live_shadow import _completed, _news_evidence, run_shadow_scan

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

    def test_recent_official_issuer_news_is_source_verified(self):
        now=datetime(2026,12,3,10,0,tzinfo=IST)
        api=FakeNewsApi([{"title":"Reliance Industries announces major contract order growth",
            "url":"https://www.ril.com/investor/resource-center/corporate-announcements/123",
            "published_at":"2026-12-03T09:30:00+05:30","source":"RIL"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertTrue(result["verified"])
        self.assertGreater(result["score"],0)

    def test_unknown_news_domain_is_not_source_verified(self):
        now=datetime(2026,12,3,10,0,tzinfo=IST)
        api=FakeNewsApi([{"title":"Reliance Industries announces strong growth",
            "url":"https://random-blog.example/story",
            "published_at":"2026-12-03T09:30:00+05:30","source":"Blog"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertFalse(result["verified"])

if __name__=="__main__":
    unittest.main(verbosity=2)
