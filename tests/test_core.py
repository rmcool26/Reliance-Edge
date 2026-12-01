import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from app.indicators import candles_to_frame, technical_agent
from app.news import news_agent
from app.agents import option_agent, data_quality_agent, risk_agent
from app.strategy import strategy_agent
from app.storage import Store
from app.upstox import UpstoxClient
from app.paper import paper_agent
from unittest.mock import patch
from app.engine import IntelligenceEngine

IST=ZoneInfo("Asia/Kolkata")


def settings():
    return {"strategy":{"weights":{"news":0.25,"technical":0.40,"market":0.20,"fundamentals":0.15},
        "signal_threshold":0.58,"minimum_data_quality":0.85,"minimum_news_score_abs":0.10,
        "require_news_for_entry":True,"no_entry_before":"09:30","no_new_entry_after":"14:45",
        "force_exit_at":"15:20","minimum_candles":25,"minimum_option_volume":100,
        "minimum_option_oi":1000,"maximum_spread_pct":0.025,"preferred_delta_min":0.35,
        "preferred_delta_max":0.65,"avoid_expiry_within_days":1},
        "paper":{"enabled":True,"max_open_positions":1,"max_entries_per_day":2,
        "stop_loss_pct":0.20,"target_pct":0.35,"assumed_lots":1,"max_lots":1,
        "max_premium_per_trade_inr":0,"transaction_cost_per_side_inr":0}}


class CoreTests(unittest.TestCase):
    def test_technical_agent_outputs_bullish_score_on_rising_series(self):
        now=datetime.now(IST).replace(hour=10,minute=0,second=0,microsecond=0)
        raw=[]
        base=1000.0
        for i in range(70):
            ts=now-timedelta(minutes=5*(69-i))
            p=base+i*1.4
            raw.append([ts.isoformat(),p-0.2,p+0.7,p-0.7,p,10000+i*20])
        df=candles_to_frame(raw)
        out=technical_agent(df)
        self.assertEqual(out["status"],"ok")
        self.assertGreater(out["score"],0)

    def test_news_agent_uses_recent_headline_scores(self):
        out=news_agent([{"age_hours":1,"retrieved_at":datetime.now(IST).isoformat(),"score":0.7,"sentiment":"positive","title":"RIL signs major partnership"}])
        self.assertEqual(out["status"],"ok")
        self.assertGreater(out["score"],0)

    def test_option_agent_selects_liquid_near_atm_ce(self):
        cfg=settings()
        chain=[{"strike_price":1400,
            "call_options":{"instrument_key":"NSE_FO|1","trading_symbol":"RELIANCE 1400 CE","lot_size":500,
                "market_data":{"ltp":30,"bid_price":29.8,"ask_price":30.1,"bid_qty":500,"ask_qty":600,"volume":5000,"oi":20000},
                "option_greeks":{"delta":0.52,"iv":0.25}},
            "put_options":{"instrument_key":"NSE_FO|2","trading_symbol":"RELIANCE 1400 PE","lot_size":500,
                "market_data":{"ltp":28,"bid_price":27.8,"ask_price":28.1,"bid_qty":400,"ask_qty":300,"volume":4000,"oi":15000},
                "option_greeks":{"delta":-0.48,"iv":0.26}}}]
        out=option_agent(chain,1400,"2026-12-29",cfg,None)
        self.assertEqual(out["status"],"ok")
        self.assertIn("CE",out["by_type"])
        self.assertIn("PE",out["by_type"])

    def test_news_gate_blocks_a_technical_setup_without_a_real_catalyst(self):
        now=datetime.now(IST).replace(hour=11,minute=0)
        agents={"news":{"status":"ok","score":0.02,"count":1},
            "technical":{"status":"ok","score":0.9,"reasons":["breakout"]},
            "market":{"status":"ok","score":0.8},"fundamentals":{"status":"ok","score":0.5},
            "data_quality":{"status":"ok","score":1},"options":{"status":"ok","by_type":{"CE":{"option_type":"CE"}}},
            "risk":{"by_type":{"CE":{"approved":True}}}}
        out=strategy_agent(agents,settings(),True,now)
        self.assertEqual(out["decision"],"NO TRADE")
        self.assertEqual(out["risk_state"],"NEWS_GATE")

    def test_risk_agent_calculates_one_lot_premium_and_stop_amount(self):
        cfg=settings()
        out=risk_agent({"by_type":{"CE":{"ask":30.0,"lot_size":500}}},cfg)
        ce=out["by_type"]["CE"]
        self.assertTrue(ce["approved"])
        self.assertEqual(ce["premium_exposure_inr"],15000.0)
        self.assertEqual(ce["planned_stop_loss_inr"],3000.0)

    def test_data_quality_parses_epoch_millisecond_timestamp(self):
        from datetime import timezone
        now=datetime(2026,12,1,10,0,tzinfo=IST)
        epoch=int(now.astimezone(timezone.utc).timestamp()*1000)
        candles=[[ (now-timedelta(minutes=5*(24-i))).isoformat(), 1400,1401,1399,1400,1000] for i in range(25)]
        out=data_quality_agent({"last_price":1400,"last_trade_time":epoch},candles,[{}],now)
        self.assertTrue(out["checks"]["spot_timestamp_fresh"])
        self.assertTrue(out["checks"]["latest_candle_fresh"])

    def test_strategy_never_enters_when_market_closed(self):
        agents={"news":{"status":"ok","score":0.8},"technical":{"status":"ok","score":0.9},
            "market":{"status":"ok","score":0.8},"fundamentals":{"status":"ok","score":0.4},
            "data_quality":{"status":"ok","score":1},"options":{"status":"ok","by_type":{"CE":{"option_type":"CE"}}}}
        out=strategy_agent(agents,settings(),False,datetime.now(IST))
        self.assertEqual(out["decision"],"PRE-MARKET SCENARIO")
        self.assertFalse(out["entry_allowed"])

    def test_strategy_allows_only_when_gates_pass(self):
        now=datetime.now(IST).replace(hour=11,minute=0)
        agents={"news":{"status":"ok","score":0.9,"count":2},
            "technical":{"status":"ok","score":0.9,"reasons":["breakout"]},
            "market":{"status":"ok","score":0.8,"reasons":["market positive"]},
            "fundamentals":{"status":"ok","score":0.5,"reasons":["earnings growth"]},
            "data_quality":{"status":"ok","score":1},
            "options":{"status":"ok","by_type":{"CE":{"option_type":"CE","ask":20}}},
            "risk":{"by_type":{"CE":{"approved":True,"premium_exposure_inr":10000,"planned_stop_loss_inr":2000}}}}
        out=strategy_agent(agents,settings(),True,now)
        self.assertEqual(out["decision"],"BUY CE")
        self.assertTrue(out["entry_allowed"])


    def test_upstox_news_response_is_flattened_and_normalised(self):
        client=UpstoxClient.__new__(UpstoxClient)
        client.get=lambda path,params=None:{"data":{"NSE_EQ|INE002A01018":[
            {"heading":"Reliance announces a partnership","summary":"A new venture was announced.",
             "article_link":"https://example.com/story","published_time":1796100000000}]}}
        rows=client.market_news("NSE_EQ|INE002A01018")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["title"],"Reliance announces a partnership")
        self.assertEqual(rows[0]["url"],"https://example.com/story")
        self.assertEqual(rows[0]["published_at"],1796100000000)


    def test_paper_trade_enters_at_ask_and_exits_at_bid_stop(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(str(Path(d)/"paper.db"))
            cfg=settings()
            now=datetime.now(IST).replace(hour=10,minute=30,second=0,microsecond=0)
            candidate={"option_type":"CE","instrument_key":"NSE_FO|PAPER1","trading_symbol":"RELIANCE TEST CE",
                "expiry":"2026-12-29","strike":1400,"ask":20.0,"bid":19.8,"lot_size":10}
            opened=paper_agent(store,{"decision":"BUY CE","entry_allowed":True,"option":candidate},[],cfg,now,True)
            self.assertEqual(opened["status"],"opened")
            self.assertEqual(store.open_trade()["entry_price"],20.0)
            chain=[{"call_options":{"instrument_key":"NSE_FO|PAPER1","market_data":{"bid_price":15.5,"ltp":17.0}}}]
            closed=paper_agent(store,{"decision":"NO TRADE","entry_allowed":False},chain,cfg,now.replace(minute=40),True)
            self.assertEqual(closed["status"],"closed")
            self.assertEqual(closed["exit_price"],15.5)
            self.assertEqual(store.trades(1)[0]["state"],"CLOSED")


    def test_paper_trade_exits_when_opposite_option_signal_appears(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(str(Path(d)/"paper.db"))
            cfg=settings()
            now=datetime.now(IST).replace(hour=10,minute=30,second=0,microsecond=0)
            candidate={"option_type":"CE","instrument_key":"NSE_FO|PAPER3","trading_symbol":"RELIANCE TEST CE",
                "expiry":"2026-12-29","strike":1400,"ask":20.0,"bid":19.8,"lot_size":10}
            paper_agent(store,{"decision":"BUY CE","entry_allowed":True,"option":candidate},[],cfg,now,True)
            chain=[{"call_options":{"instrument_key":"NSE_FO|PAPER3","market_data":{"bid_price":21.0}}}]
            state=paper_agent(store,{"decision":"BUY PE","entry_allowed":False},chain,cfg,now.replace(minute=40),True)
            self.assertEqual(state["status"],"closed")
            self.assertEqual(state["reason"],"OPPOSITE_SIGNAL")

    def test_paper_trade_does_not_fabricate_exit_when_bid_missing(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(str(Path(d)/"paper.db"))
            cfg=settings()
            now=datetime.now(IST).replace(hour=10,minute=30,second=0,microsecond=0)
            candidate={"option_type":"PE","instrument_key":"NSE_FO|PAPER2","trading_symbol":"RELIANCE TEST PE",
                "expiry":"2026-12-29","strike":1400,"ask":20.0,"bid":19.8,"lot_size":10}
            paper_agent(store,{"decision":"BUY PE","entry_allowed":True,"option":candidate},[],cfg,now,True)
            chain=[{"put_options":{"instrument_key":"NSE_FO|PAPER2","market_data":{"bid_price":None,"ltp":10.0}}}]
            state=paper_agent(store,{"decision":"NO TRADE","entry_allowed":False},chain,cfg,now.replace(minute=40),True)
            self.assertEqual(state["status"],"open_quote_missing")
            self.assertEqual(store.open_trade()["state"],"OPEN")


    def test_engine_generates_a_single_pre_market_report_with_mock_upstox(self):
        from datetime import date
        class FakeApi:
            def __init__(self, token): pass
            def quote(self, key):
                price=1400.0 if "INE002A01018" in key else 25000.0 if "Nifty 50" in key else 14.0
                return {"last_price":price,"timestamp":datetime.now(IST).isoformat(),"ohlc":{"close":price*0.998}}
            def candles(self, key, interval=5, days=12):
                now=datetime.now(IST).replace(second=0,microsecond=0)
                return [[(now-timedelta(minutes=5*(69-i))).isoformat(),1000+i,1002+i,999+i,1001+i,10000] for i in range(70)]
            def intraday_candles(self, key, interval=5): return []
            def option_contracts(self, key):
                expiry=(date.today()+timedelta(days=28)).isoformat()
                return [{"instrument_key":"NSE_FO|MOCKCE","expiry":expiry,"lot_size":500,"trading_symbol":"RELIANCE MOCK CE"},
                        {"instrument_key":"NSE_FO|MOCKPE","expiry":expiry,"lot_size":500,"trading_symbol":"RELIANCE MOCK PE"}]
            def option_chain(self, key, expiry):
                def option(inst,delta):
                    return {"instrument_key":inst,"market_data":{"ltp":30,"bid_price":29.8,"ask_price":30.1,"bid_qty":500,"ask_qty":600,"volume":5000,"oi":20000},"option_greeks":{"delta":delta,"iv":0.25}}
                return [{"strike_price":1400,"call_options":option("NSE_FO|MOCKCE",0.52),"put_options":option("NSE_FO|MOCKPE",-0.48)}]
            def get(self,path,params=None): return {"data":{"status":"NORMAL_CLOSE"}}
            def income_statement(self,isin): return {"data":{}}
            def key_ratios(self,isin): return []
            def market_news(self,key): return []
        class FakeNews:
            def __init__(self,cfg,api): pass
            def collect(self): return []
        with tempfile.TemporaryDirectory() as d:
            cfg={"token":"mock","db_path_abs":str(Path(d)/"engine.db"),
                "app":{"underlying_key":"NSE_EQ|INE002A01018","nifty_key":"NSE_INDEX|Nifty 50",
                       "india_vix_key":"NSE_INDEX|India VIX","isin":"INE002A01018"},
                "polling":{"quote_seconds":10,"candles_seconds":30,"option_chain_seconds":15,
                           "news_seconds":180,"fundamentals_hours":24},
                "strategy":settings()["strategy"],"paper":settings()["paper"],
                "news":{"max_age_hours":36,"rss_feeds":[]}}
            with patch("app.engine.UpstoxClient",FakeApi), patch("app.engine.NewsCollector",FakeNews):
                engine=IntelligenceEngine(cfg)
                try:
                    result=engine.cycle()
                finally:
                    engine.executor.shutdown(wait=True)
            self.assertEqual(result["decision"],"PRE-MARKET SCENARIO")
            self.assertFalse(result["strategy"]["entry_allowed"])
            self.assertEqual(result["execution_mode"],"PAPER_ONLY")
            self.assertEqual(result["paper"]["status"],"flat")

    def test_store_persists_trade_and_calculates_gross_result(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(str(Path(d)/"test.db"))
            store.open_paper_trade({"opened_at":"2026-12-01T10:00:00+05:30","side":"BUY CE",
                "trading_symbol":"TEST CE","instrument_key":"NSE_FO|1","expiry":"2026-12-29",
                "strike":1400,"option_type":"CE","lot_size":500,"quantity":500,
                "entry_price":20,"stop_price":16,"target_price":27})
            trade=store.open_trade()
            store.close_trade(trade["id"],25,"TEST")
            done=store.trades(1)[0]
            self.assertEqual(done["state"],"CLOSED")
            self.assertEqual(done["gross_pnl"],2500)
            self.assertEqual(done["net_pnl"],2500)


    def test_data_quality_fails_closed_when_spot_timestamp_is_missing(self):
        now=datetime(2026,12,1,10,0,tzinfo=IST)
        out=data_quality_agent({"last_price":1400},[[] for _ in range(25)],[{}],now)
        self.assertFalse(out["checks"]["spot_timestamp_fresh"])
        self.assertEqual(out["status"],"degraded")

    def test_options_agent_rejects_crossed_or_empty_top_of_book(self):
        cfg=settings()
        row={"strike_price":1400,
             "call_options":{"instrument_key":"NSE_FO|BAD","market_data":{"ltp":10,"bid_price":10.2,"ask_price":10.0,"bid_qty":10,"ask_qty":10,"volume":5000,"oi":20000},"option_greeks":{"delta":0.5}},
             "put_options":{"instrument_key":"NSE_FO|EMPTY","market_data":{"ltp":10,"bid_price":9.9,"ask_price":10,"bid_qty":0,"ask_qty":10,"volume":5000,"oi":20000},"option_greeks":{"delta":-0.5}}}
        out=option_agent([row],1400,"2026-12-29",cfg)
        self.assertEqual(out["status"],"no_eligible_contract")

    def test_paper_trade_does_not_close_on_zero_bid(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(str(Path(d)/"paper.db"))
            cfg=settings()
            now=datetime.now(IST).replace(hour=10,minute=30,second=0,microsecond=0)
            candidate={"option_type":"CE","instrument_key":"NSE_FO|PAPER4","trading_symbol":"RELIANCE TEST CE",
                "expiry":"2026-12-29","strike":1400,"ask":20.0,"bid":19.8,"lot_size":10}
            paper_agent(store,{"decision":"BUY CE","entry_allowed":True,"option":candidate},[],cfg,now,True)
            chain=[{"call_options":{"instrument_key":"NSE_FO|PAPER4","market_data":{"bid_price":0,"ltp":1.0}}}]
            state=paper_agent(store,{"decision":"NO TRADE","entry_allowed":False},chain,cfg,now.replace(minute=40),True)
            self.assertEqual(state["status"],"open_quote_missing")
            self.assertEqual(store.open_trade()["state"],"OPEN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
