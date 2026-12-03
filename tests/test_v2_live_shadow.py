from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from v2.live_shadow import _completed, _news_evidence, _fresh_feed_quote, _load_completed_session_candles, _market_segment_status, _news_gate_passes, _recent_confirmed_events, run_shadow_scan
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
        api=FakeNewsApi([{"title":"Reliance Industries wins major contract order",
            "url":"https://www.ril.com/investor/resource-center/corporate-announcements/123",
            "published_at":"2026-12-03T09:30:00+05:30","source":"RIL"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertTrue(result["source_domain_approved"])
        self.assertTrue(result["primary_source_classified"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["score"],0.65)
        self.assertEqual(result["event_class"],"ORDER_WIN")
        self.assertEqual(result["source_class"],"ISSUER_PRIMARY_SOURCE")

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
            "directional_bias":"BULLISH","pattern":{"status":"CONFIRMED","direction":"BULLISH","pattern":"HAMMER","invalidation_level":1370},
            "option":{"trading_symbol":"RELIANCE 1400 CE","strike":1400,"option_type":"CE","expiry":"2026-12-29",
                "lot_size":500,"bid":20,"ask":20.5,"bid_qty":1000,"ask_qty":1000,
                "spread_pct":.024,"premium_per_lot_inr":10250,"quote_timestamp_basis":"REST local capture only"},
            "underlying":{"spot":1385,"last_trade_time":"2026-12-03T10:00:00+05:30"},
            "gates":{"pattern":True,"verified_news":False},"paper_entry_eligible":False,
            "reasons":["News gate blocked."],"entry_trigger":"Wait for approved live feed.",
        })
        self.assertEqual(row["Decision"],"SETUP WATCH")
        self.assertEqual(row["Option SL"],"NOT VALIDATED")
        self.assertEqual(row["Option target"],"NOT VALIDATED")
        self.assertEqual(row["Gate status"],"BLOCKED")


    def test_overview_always_contains_all_five_watchlist_symbols(self):
        frame=build_overview([])
        self.assertEqual(list(frame["Stock"]),["RELIANCE","HDFCBANK","TMPV","INFY","DIVISLAB"])
        self.assertTrue((frame["Decision"]=="NO CURRENT SCAN").all())


    def test_publisher_news_is_displayed_but_not_called_verified(self):
        now=datetime(2026,12,3,10,0,tzinfo=IST)
        api=FakeNewsApi([{"title":"Reliance related market update","url":"https://upstox.com/news/market/article-1/",
            "published_at":"2026-12-03T09:45:00+05:30","source":"Upstox"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertFalse(result["verified"])
        self.assertEqual(result["source_class"],"EXTERNAL_PUBLISHER_VIA_UPSTOX")
        self.assertIsNone(result["score"])

    def test_fresh_v3_feed_quote_passes_age_gate(self):
        import tempfile
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.save_market_feed_tick({"instrument_key":"NSE_EQ|TEST",
                "received_at":"2026-12-03T04:00:00+00:00",
                "current_ts":"2026-12-03T04:00:00+00:00","ltp":100})
            now=datetime(2026,12,3,9,30,3,tzinfo=IST)
            row,reason=_fresh_feed_quote(store,"NSE_EQ|TEST",now,5)
            self.assertIsNotNone(row)
            self.assertEqual(row["ltp"],100)

    def test_stale_v3_feed_quote_is_rejected(self):
        import tempfile
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.save_market_feed_tick({"instrument_key":"NSE_EQ|TEST",
                "received_at":"2026-12-03T03:59:00+00:00",
                "current_ts":"2026-12-03T03:59:00+00:00","ltp":100})
            now=datetime(2026,12,3,9,30,3,tzinfo=IST)
            row,reason=_fresh_feed_quote(store,"NSE_EQ|TEST",now,5)
            self.assertIsNone(row)
            self.assertIn("stale",reason.lower())

    def test_missing_v3_feed_quote_is_rejected(self):
        import tempfile
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            row,reason=_fresh_feed_quote(store,"NSE_EQ|MISSING",datetime(2026,12,3,9,30,tzinfo=IST),5)
            self.assertIsNone(row)
            self.assertIn("No V3",reason)


    def test_v3_option_feed_tick_is_archived_with_contract_metadata(self):
        import tempfile, sqlite3
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.register_feed_instruments([
                {"instrument_key":"NSE_EQ|TEST","symbol":"RELIANCE","instrument_role":"UNDERLYING"},
                {"instrument_key":"NSE_FO|TESTCE","symbol":"RELIANCE","instrument_role":"OPTION",
                 "trading_symbol":"RELIANCE26DEC1400CE","expiry":"2026-12-29","strike":1400,
                 "option_type":"CE","lot_size":500},
            ])
            store.save_market_feed_ticks([
                {"instrument_key":"NSE_EQ|TEST","received_at":"2026-12-03T04:00:00+00:00",
                 "current_ts":"2026-12-03T04:00:00+00:00","ltp":1385.0},
                {"instrument_key":"NSE_FO|TESTCE","received_at":"2026-12-03T04:00:00+00:00",
                 "current_ts":"2026-12-03T04:00:00+00:00","last_trade_time":"2026-12-03T04:00:00+00:00",
                 "ltp":22.0,"best_bid":21.8,"best_ask":22.0,"bid_qty":1000,"ask_qty":1000,
                 "volume":5000,"oi":20000,"delta":0.5,"iv":0.24}
            ])
            with store.connect() as con:
                row=con.execute("""SELECT symbol,instrument_key,expiry,strike,option_type,bid,ask,
                    underlying_price,session_status,quote_timestamp_basis
                    FROM forward_option_quotes""").fetchone()
            self.assertEqual(tuple(row),("RELIANCE","NSE_FO|TESTCE","2026-12-29",1400.0,"CE",
                21.8,22.0,1385.0,"REGULAR_SESSION","UPSTOX_V3_CURRENTTS"))


    def test_conflicting_primary_source_event_is_not_directionally_scored(self):
        now=datetime(2026,12,3,10,0,tzinfo=IST)
        api=FakeNewsApi([{"title":"Reliance wins order but faces regulatory penalty",
            "url":"https://www.ril.com/investor/resource-center/corporate-announcements/456",
            "published_at":"2026-12-03T09:30:00+05:30","source":"RIL"}])
        result=_news_evidence(api,"RELIANCE",now)
        self.assertTrue(result["source_domain_approved"])
        self.assertFalse(result["primary_source_classified"])
        self.assertIsNone(result["score"])
        self.assertEqual(result["event_class"],"UNVERIFIED_CONFLICTED")


    def test_market_segment_requires_current_session_market_info(self):
        import tempfile, json
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.save_market_feed_event("CONNECTED","socket opened","2026-12-03T04:00:00+00:00")
            store.save_market_feed_event("MARKET_INFO",json.dumps({
                "marketInfo":{"segmentStatus":{"NSE_FO":"NORMAL_OPEN"}}
            }),"2026-12-03T04:00:01+00:00")
            status,reason=_market_segment_status(store,datetime(2026,12,3,9,30,3,tzinfo=IST))
            self.assertEqual(status,"NORMAL_OPEN",reason)

    def test_market_segment_rejects_old_or_stopped_feed_state(self):
        import tempfile, json
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.save_market_feed_event("CONNECTED","old socket","2026-12-03T04:00:00+00:00")
            store.save_market_feed_event("MARKET_INFO",json.dumps({
                "marketInfo":{"segmentStatus":{"NSE_FO":"NORMAL_OPEN"}}
            }),"2026-12-03T04:00:01+00:00")
            store.save_market_feed_event("STOPPED","collector stopped","2026-12-03T04:00:02+00:00")
            status,reason=_market_segment_status(store,datetime(2026,12,3,9,30,3,tzinfo=IST))
            self.assertIsNone(status)
            self.assertIn("STOPPED",reason)


    def test_phrase_classified_primary_headline_does_not_pass_verified_news_gate(self):
        candidate={"verified":False,"primary_source_classified":True,"score":0.65}
        self.assertFalse(_news_gate_passes(candidate,"BULLISH"))

    def test_verified_catalyst_must_match_trade_direction(self):
        verified={"verified":True,"score":0.65}
        self.assertTrue(_news_gate_passes(verified,"BULLISH"))
        self.assertFalse(_news_gate_passes(verified,"BEARISH"))


    def test_overview_shows_completed_timeframe_context_without_pattern(self):
        row=build_overview_row({
            "symbol":"RELIANCE","decision":"NO TRADE","directional_bias":"NO CLEAR BIAS",
            "trend15_label":"Bullish: close > EMA20 > EMA50",
            "daily_trend_label":"Bearish: close < EMA20 < EMA50",
            "technical_context":{"latest_5m_close":1385.0,"latest_5m_close_time":"2026-12-03T09:50:00+05:30",
                "vwap":1381.5,"vwap_location":"ABOVE_VWAP","ema9":1384.0,"ema21":1382.0,
                "ema_momentum":"BULLISH","relative_volume":1.4},
        })
        self.assertIn("Bullish",row["15m / Daily"])
        self.assertIn("Bearish",row["15m / Daily"])
        self.assertIn("ABOVE_VWAP",row["VWAP / location"])
        self.assertIn("BULLISH",row["Momentum / RVOL"])
        self.assertIn("1385.0",row["5m close / time"])


    def test_five_minute_entry_pattern_requires_next_completed_bar_confirmation(self):
        import pandas as pd
        bars=pd.DataFrame([
            {"ts":"2026-12-03T03:45:00Z","open":100.0,"high":102.0,"low":99.0,"close":99.5,"volume":1000},
            {"ts":"2026-12-03T03:50:00Z","open":99.0,"high":103.0,"low":98.5,"close":102.5,"volume":1800},
            {"ts":"2026-12-03T03:55:00Z","open":102.5,"high":104.5,"low":102.0,"close":104.0,"volume":1600},
        ])
        now=datetime(2026,12,3,9,36,tzinfo=IST)
        confirmed=_recent_confirmed_events(bars,5,now,10)
        self.assertTrue(any(e.pattern=="BULLISH_ENGULFING" and e.direction=="BULLISH" for e,_ in confirmed))

    def test_fifteen_minute_analysis_and_identified_finding_are_visible(self):
        row=build_overview_row({
            "symbol":"RELIANCE","directional_bias":"BULLISH",
            "trend15_label":"Bullish: close > EMA20 > EMA50",
            "analysis_pattern":{"pattern":"BULLISH_ENGULFING","direction":"BULLISH","status":"CONFIRMED"},
            "pattern":{"pattern":"HAMMER","direction":"BULLISH","status":"CONFIRMED","confirmation_at":"2026-12-03T09:40:00+05:30"},
            "news":{"event_class":"UNVERIFIED_ORDER_WIN","title":"Reliance wins new order","verified":False},
            "identified_findings":["15m Bullish EMA trend","15m BULLISH_ENGULFING","5m HAMMER confirmed","News UNVERIFIED_ORDER_WIN"],
        })
        self.assertIn("BULLISH_ENGULFING",row["15m Analysis"])
        self.assertIn("HAMMER",row["5m Entry"])
        self.assertIn("UNVERIFIED_ORDER_WIN",row["Identified finding"])
        self.assertEqual(row["Decision"],"SETUP WATCH")


    def test_v3_feed_small_future_clock_skew_uses_receipt_age_not_negative_age(self):
        import tempfile
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.save_market_feed_tick({"instrument_key":"NSE_EQ|TEST",
                "received_at":"2026-12-03T04:00:00+00:00",
                "current_ts":"2026-12-03T04:00:04+00:00","ltp":100})
            now=datetime(2026,12,3,9,30,3,tzinfo=IST)
            row,reason=_fresh_feed_quote(store,"NSE_EQ|TEST",now,5,5)
            self.assertIsNotNone(row)
            self.assertEqual(row["feed_age_seconds"],3.0)
            self.assertEqual(row["feed_clock_skew_seconds"],4.0)
            self.assertGreaterEqual(row["feed_age_seconds"],0)

    def test_v3_feed_clock_skew_beyond_limit_is_rejected(self):
        import tempfile
        from pathlib import Path
        from v2.storage import ResearchStore
        with tempfile.TemporaryDirectory() as d:
            store=ResearchStore(str(Path(d)/"research.db"))
            store.save_market_feed_tick({"instrument_key":"NSE_EQ|TEST",
                "received_at":"2026-12-03T04:00:00+00:00",
                "current_ts":"2026-12-03T04:00:09+00:00","ltp":100})
            now=datetime(2026,12,3,9,30,3,tzinfo=IST)
            row,reason=_fresh_feed_quote(store,"NSE_EQ|TEST",now,5,5)
            self.assertIsNone(row)
            self.assertIn("source clock",reason.lower())

    def test_scanner_candle_loader_uses_intraday_v3_for_current_day(self):
        import pandas as pd
        from datetime import timedelta

        class FakeCandleApi:
            def __init__(self):
                self.historical_calls=[]
                self.intraday_calls=[]
            def candles_range(self,key,start,end,interval=5):
                self.historical_calls.append((start,end,interval))
                if interval==5:
                    ts=pd.date_range("2026-12-02 09:15",periods=60,freq="5min",tz=IST)
                else:
                    ts=pd.date_range("2026-12-01 09:15",periods=55,freq="15min",tz=IST)
                return [[x.isoformat(),100,101,99,100.5,1000,0] for x in ts]
            def intraday_candles(self,key,interval=5):
                self.intraday_calls.append(interval)
                freq=f"{interval}min"
                ts=pd.date_range("2026-12-03 09:15",periods=4,freq=freq,tz=IST)
                return [[x.isoformat(),100,101,99,100.5,500,0] for x in ts]
            def get(self,path):
                days=pd.bdate_range(end="2026-12-02",periods=60)
                candles=[[x.tz_localize(IST).isoformat(),100,101,99,100.5,10000,0] for x in days]
                return {"data":{"candles":candles}}

        api=FakeCandleApi()
        now=datetime(2026,12,3,9,31,tzinfo=IST)
        b5,b15,daily,today5,diag=_load_completed_session_candles(api,"NSE_EQ|TEST",now)
        self.assertEqual(api.intraday_calls,[5,15])
        self.assertTrue(all(call[1]==now.date()-timedelta(days=1) for call in api.historical_calls))
        self.assertEqual(len(today5),3)  # 09:30–09:35 is not complete at 09:31.
        self.assertGreaterEqual(len(b5),60)
        self.assertGreaterEqual(len(b15),55)
        self.assertEqual(len(daily),60)
        self.assertLess(pd.to_datetime(daily.ts.iloc[-1],utc=True).tz_convert(IST).date(),now.date())
        self.assertEqual(diag["today_completed_5m_rows"],3)

if __name__=="__main__":
    unittest.main(verbosity=2)
