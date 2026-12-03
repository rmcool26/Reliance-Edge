from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from v2.fundamentals import load_fundamentals

IST=ZoneInfo("Asia/Kolkata")


class FakeFundamentalsApi:
    def __init__(self):
        self.income_calls=0
        self.ratio_calls=0

    def income_statement(self,isin):
        self.income_calls+=1
        return {"status":"success","data":{"income_statement":[
            {"category":"revenue","history":[{"period":"Sep 2026","value":1000,"change":"+12.0%"}]},
            {"category":"operating_profit","history":[{"period":"Sep 2026","value":200,"change":"+8.0%"}]},
            {"category":"net_profit","history":[{"period":"Sep 2026","value":100,"change":"-2.0%"}]},
        ]}}

    def key_ratios(self,isin):
        self.ratio_calls+=1
        return [{"name":"P/E","company_value":"20","sector_value":"18"},
                {"name":"ROE","company_value":"15%","sector_value":"13%"}]


class FundamentalsTests(unittest.TestCase):
    def test_extracts_quarterly_financial_context(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeFundamentalsApi()
            result=load_fundamentals(api,"RELIANCE","INE002A01018",
                datetime(2026,12,3,10,0,tzinfo=IST),Path(d)/"fundamentals.json")
            self.assertEqual(result["status"],"AVAILABLE")
            self.assertEqual(result["bias"],"MIXED_FUNDAMENTALS")
            self.assertEqual(result["income_statement"]["revenue"]["change_pct"],12.0)
            self.assertEqual(result["key_ratios"][0]["name"],"P/E")
            self.assertFalse(result["intraday_gate"])

    def test_fundamentals_are_cached_for_24_hours(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeFundamentalsApi()
            path=Path(d)/"fundamentals.json"
            first=load_fundamentals(api,"RELIANCE","INE002A01018",
                datetime(2026,12,3,10,0,tzinfo=IST),path)
            second=load_fundamentals(api,"RELIANCE","INE002A01018",
                datetime(2026,12,3,11,0,tzinfo=IST),path)
            self.assertFalse(first["cache_hit"])
            self.assertTrue(second["cache_hit"])
            self.assertEqual(api.income_calls,1)
            self.assertEqual(api.ratio_calls,1)

    def test_missing_isin_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            result=load_fundamentals(FakeFundamentalsApi(),"INFY",None,
                datetime(2026,12,3,10,0,tzinfo=IST),Path(d)/"fundamentals.json")
            self.assertEqual(result["status"],"UNAVAILABLE")
            self.assertFalse(result["intraday_gate"])


if __name__=="__main__":
    unittest.main(verbosity=2)
