from __future__ import annotations

import unittest

from scripts.collect_v2_market_feed import _parse_feed_message


class MarketFeedParserTests(unittest.TestCase):
    def test_full_feed_option_depth_and_greeks_are_normalised(self):
        message={
            "type":"live_feed","currentTs":"1796272200000",
            "feeds":{"NSE_FO|123":{"fullFeed":{"marketFF":{
                "ltpc":{"ltp":20.5,"ltt":"1796272199000","cp":19.0},
                "marketLevel":{"bidAskQuote":[{"bidP":20.4,"bidQ":"700","askP":20.6,"askQ":"800"}]},
                "optionGreeks":{"delta":0.51,"gamma":0.02,"theta":-3.1,"vega":1.7},
                "vtt":"12000","oi":45000,"iv":0.22
            }}}}
        }
        rows,current_ts,kind=_parse_feed_message(message)
        self.assertEqual(kind,"live_feed")
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(row["instrument_key"],"NSE_FO|123")
        self.assertEqual(row["ltp"],20.5)
        self.assertEqual(row["best_bid"],20.4)
        self.assertEqual(row["best_ask"],20.6)
        self.assertEqual(row["bid_qty"],700)
        self.assertEqual(row["ask_qty"],800)
        self.assertEqual(row["delta"],0.51)
        self.assertEqual(row["oi"],45000)

    def test_market_info_message_is_classified(self):
        rows,current_ts,kind=_parse_feed_message({
            "type":"market_info","currentTs":"1796272200000",
            "marketInfo":{"segmentStatus":{"NSE_FO":"NORMAL_OPEN"}}
        })
        self.assertEqual(kind,"market_info")
        self.assertEqual(rows,[])

    def test_missing_feed_payload_is_ignored(self):
        rows,_,kind=_parse_feed_message({"type":"live_feed","feeds":{}})
        self.assertEqual(rows,[])
        self.assertEqual(kind,"live_feed")


if __name__=="__main__":
    unittest.main(verbosity=2)
