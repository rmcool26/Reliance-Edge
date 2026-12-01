from __future__ import annotations

import time
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date
from zoneinfo import ZoneInfo

from app.config import load_settings
from app.upstox import UpstoxClient, UpstoxError
from app.storage import Store, now_ist
from app.news import NewsCollector, news_agent
from app.indicators import candles_to_frame, technical_agent
from app.agents import market_agent, fundamentals_agent, option_agent, data_quality_agent, risk_agent
from app.strategy import strategy_agent
from app.paper import paper_agent
from app.cloud_sync import publish_snapshots

IST = ZoneInfo("Asia/Kolkata")


def _latest_close_quote(candles: list) -> float | None:
    try: return float(candles[-1][4])
    except Exception: return None


class IntelligenceEngine:
    def __init__(self, cfg=None, store: Store | None = None, api: UpstoxClient | None = None):
        self.cfg = cfg or load_settings()
        self.symbol = str(self.cfg.get("app", {}).get("symbol", "RELIANCE")).upper()
        self.name = str(self.cfg.get("app", {}).get("name_for_symbol") or self.symbol)
        self.api = api or UpstoxClient(self.cfg["token"])
        # Separate sessions keep slow news/fundamentals I/O off the quote path.
        self.news_api = UpstoxClient(self.cfg["token"])
        self.fundamentals_api = UpstoxClient(self.cfg["token"])
        self.store = store or Store(self.cfg["db_path_abs"])
        self.news_collector = NewsCollector(self.cfg, self.news_api)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"edge-{self.symbol.lower()}-feed")
        self.futures = {"news":None,"fundamentals":None}
        self.last = {"candles":0,"chain":0,"news":0,"fundamentals":0,"status":0}
        saved_fundamentals=self.store.get_value(f"fundamentals:{self.symbol}") or {}
        if self.symbol == "RELIANCE" and not saved_fundamentals:
            saved_fundamentals=self.store.get_value("fundamentals") or {}
        self.cache = {"candles":[],"history_candles":[],"intraday_candles":[],"chain":[],
            "news":self.store.recent_news(100, self.symbol),"income":saved_fundamentals.get("income"),
            "ratios":saved_fundamentals.get("ratios",[]),"contracts":[],"expiry":None,"contracts_fetched_date":None}

    def _collect_fundamentals(self):
        isin = self.cfg["app"]["isin"]
        return {"income":self.fundamentals_api.income_statement(isin),"ratios":self.fundamentals_api.key_ratios(isin)}

    def _poll_background_tasks(self, allow_new: bool = True):
        """Fetch slow news/fundamental endpoints off the market-snapshot critical path."""
        now=time.time()
        for name, future in list(self.futures.items()):
            if future is not None and future.done():
                try:
                    result=future.result()
                    if name == "news":
                        for item in result or []: self.store.save_news(item)
                        self.cache["news"]=self.store.recent_news(100, self.symbol)
                    else:
                        self.cache["income"], self.cache["ratios"] = result.get("income"), result.get("ratios",[])
                        self.store.set_value(f"fundamentals:{self.symbol}", {**result,"fetched_at":now_ist()})
                        if self.symbol == "RELIANCE":
                            self.store.set_value("fundamentals", {**result,"fetched_at":now_ist()})
                except Exception as exc:
                    print(f"[{name}] {type(exc).__name__}: {exc}")
                self.futures[name]=None
                self.last[name]=now
        news_due=now-self.last["news"] >= float(self.cfg["polling"].get("news_seconds",180))
        fundamentals_due=now-self.last["fundamentals"] >= float(self.cfg["polling"].get("fundamentals_hours",24))*3600
        if allow_new and self.futures["news"] is None and news_due:
            self.futures["news"]=self.executor.submit(self.news_collector.collect)
            self.last["news"]=now
        if allow_new and self.futures["fundamentals"] is None and fundamentals_due:
            self.futures["fundamentals"]=self.executor.submit(self._collect_fundamentals)
            self.last["fundamentals"]=now

    def _refresh_candles(self):
        key=self.cfg["app"]["underlying_key"]
        if not self.cache["history_candles"]:
            self.cache["history_candles"]=self.api.candles(key, interval=5, days=12)
            self.store.save_market_bars(key,self.cache["history_candles"])
        self.cache["intraday_candles"]=self.api.intraday_candles(key, interval=5)
        self.store.save_market_bars(key,self.cache["intraday_candles"])
        by_ts={str(x[0]):x for x in self.cache["history_candles"] if x and len(x)>=6}
        for x in self.cache["intraday_candles"]:
            if x and len(x)>=6: by_ts[str(x[0])]=x
        rows=list(by_ts.values())
        rows.sort(key=lambda x:str(x[0]))
        self.cache["candles"]=rows
        self.last["candles"]=time.time()

    def _refresh_chain(self):
        underlying=self.cfg["app"]["underlying_key"]
        today=datetime.now(IST).date()
        if not self.cache["contracts"] or self.cache.get("contracts_fetched_date") != today.isoformat():
            self.cache["contracts"]=self.api.option_contracts(underlying)
            self.cache["contracts_fetched_date"]=today.isoformat()
        expiries=sorted({str(x.get("expiry")) for x in self.cache["contracts"] if x.get("expiry") and str(x.get("expiry"))>=today.isoformat()})
        min_days=int(self.cfg["strategy"].get("avoid_expiry_within_days",1))
        eligible=[]
        for e in expiries:
            try:
                if (date.fromisoformat(e)-today).days>min_days: eligible.append(e)
            except ValueError: pass
        if not eligible:
            raise UpstoxError(f"No {self.symbol} option expiry beyond the configured expiry-avoidance window.")
        expiry=eligible[0]
        if self.cache.get("expiry") != expiry:
            self.cache["expiry"]=expiry
        self.cache["chain"]=self.api.option_chain(underlying, expiry)
        by_key={str(x.get("instrument_key")):x for x in self.cache["contracts"] if x.get("instrument_key")}
        for row in self.cache["chain"]:
            for field in ("call_options","put_options"):
                opt=row.get(field) or {}
                meta=by_key.get(str(opt.get("instrument_key")), {})
                for name in ("lot_size","trading_symbol","expiry"):
                    if meta.get(name) is not None and opt.get(name) is None:
                        opt[name]=meta.get(name)
        self.store.save_option_quotes(now_ist(), expiry, self.cache["chain"], self.symbol)
        self.last["chain"]=time.time()

    def _market_status(self) -> str:
        payload=self.api.get("/v2/market/status/NFO")
        return str((payload.get("data") or {}).get("status","UNKNOWN"))

    def cycle(self, allow_background: bool = True, shared_context: dict | None = None) -> dict:
        now=datetime.now(IST)
        poll=self.cfg["polling"]
        try:
            key=self.cfg["app"]["underlying_key"]
            spot=self.api.quote(key)
            if shared_context is None:
                nifty=self.api.quote(self.cfg["app"]["nifty_key"])
                vix=self.api.quote(self.cfg["app"]["india_vix_key"])
                market_status=self._market_status()
            else:
                nifty=shared_context.get("nifty") or {}
                vix=shared_context.get("vix") or {}
                market_status=str(shared_context.get("market_status") or "UNKNOWN")
            self._poll_background_tasks(allow_new=allow_background)
            if time.time()-self.last["candles"]>=float(poll.get("candles_seconds",30)): self._refresh_candles()
            if time.time()-self.last["chain"]>=float(poll.get("option_chain_seconds",45)): self._refresh_chain()
            if shared_context is not None:
                self.last["status"]=time.time()
            elif time.time()-self.last["status"]>=30:
                market_status=self._market_status(); self.last["status"]=time.time()
            else:
                market_status=(self.store.latest_snapshot(self.symbol) or {}).get("market_status","UNKNOWN")
            market_open=market_status in ("NORMAL_OPEN","OPEN")
            df=candles_to_frame(self.cache["candles"])
            tech=technical_agent(df)
            n_agent=news_agent(self.cache["news"])
            m_agent=market_agent(nifty,vix)
            f_agent=fundamentals_agent(self.cache["income"],self.cache["ratios"])
            quality=data_quality_agent(spot,self.cache["candles"],self.cache["chain"],now)
            # Spot timestamp fields vary by quote endpoint; record request time separately and gate on exchange status.
            quality["checks"]["nfo_market_open"]=market_open
            if not market_open: quality["status"]="degraded"
            quality["score"]=sum(bool(v) for v in quality["checks"].values())/max(1,len(quality["checks"]))
            agents={"news":n_agent,"technical":tech,"market":m_agent,"fundamentals":f_agent,"data_quality":quality}
            option=option_agent(self.cache["chain"],float(spot.get("last_price") or 0),self.cache.get("expiry") or "",self.cfg,None)
            agents["options"]=option
            agents["risk"]=risk_agent(option,self.cfg)
            final=strategy_agent(agents,self.cfg,market_open,now)
            paper=paper_agent(self.store,final,self.cache["chain"],self.cfg,now,market_open=market_open,symbol=self.symbol)
            # Report the position state, not a fresh entry signal, while a paper trade is open.
            if paper.get("status") == "closed":
                final = {**final, "decision":"EXIT", "entry_allowed":False,
                         "exit_reason":paper.get("reason"),
                         "reasons":list(final.get("reasons", [])) + [f"Paper position exited: {paper.get('reason')} at ₹{paper.get('exit_price')}."]}
            elif paper.get("status") in ("open", "open_market_closed", "open_quote_missing"):
                final = {**final, "decision":"HOLD", "entry_allowed":False,
                         "reasons":list(final.get("reasons", [])) + ["An existing paper position is being monitored; no additional entry is allowed."]}
            elif paper.get("status") in ("daily_limit_reached", "portfolio_position_limit_reached", "rejected_missing_ask_or_lot", "disabled") and final.get("entry_allowed"):
                final = {**final, "decision":"NO TRADE", "entry_allowed":False,
                         "risk_state":"PAPER_GUARD_REJECTED",
                         "reasons":list(final.get("reasons", [])) + [f"Paper execution guard rejected the new entry: {paper.get('status')}."]}
            snapshot={"ts":now.isoformat(timespec="seconds"),"symbol":self.symbol,"company_name":self.name,"market_status":market_status,
                "market_open":market_open,"spot":spot.get("last_price"),"nifty":nifty.get("last_price"),"vix":vix.get("last_price"),
                "spot_quote":spot,"nifty_quote":nifty,"vix_quote":vix,"expiry":self.cache.get("expiry"),
                "news":n_agent,"technical":tech,"market":m_agent,"fundamentals":f_agent,
                "options":option,"risk":agents["risk"],"data_quality":quality,"strategy":final,"paper":paper,
                "decision":final.get("decision"),"score":final.get("score"),
                "source":"Upstox Analytics API + free RSS sources","execution_mode":"PAPER_ONLY",
                "background_fetch":{"news":"fetching" if self.futures["news"] is not None else "idle",
                    "fundamentals":"fetching" if self.futures["fundamentals"] is not None else "idle"}}
            self.store.save_snapshot(snapshot)
            # Journal signal only when material state changes (avoid a row every 10 seconds).
            signal_key=f"last_signal:{self.symbol}"
            previous=self.store.get_value(signal_key) or {}
            state=(final.get("decision"),round(float(final.get("score",0)),1), (final.get("option") or {}).get("instrument_key"))
            if previous.get("state") != list(state):
                self.store.save_signal({"ts":snapshot["ts"],"symbol":self.symbol,"decision":final.get("decision"),"score":final.get("score"),
                    "reasons":final.get("reasons",[]),"payload":snapshot})
                self.store.set_value(signal_key,{"state":list(state),"updated_at":snapshot["ts"]})
            return snapshot
        except Exception as exc:
            failure={"ts":now.isoformat(timespec="seconds"),"symbol":self.symbol,"company_name":self.name,"decision":"DATA ERROR / NO TRADE",
                     "market_status":"UNKNOWN","error":f"{type(exc).__name__}: {exc}","execution_mode":"PAPER_ONLY"}
            self.store.save_snapshot(failure)
            print(f"[engine] {failure['error']}")
            return failure

    def run_forever(self):
        print("RELIANCE Edge engine started. Read-only Upstox connection; paper mode only.")
        while True:
            started=time.time()
            snapshot=self.cycle()
            print(f"[{snapshot.get('ts')}] {snapshot.get('decision')} | score={snapshot.get('score')} | market={snapshot.get('market_status')} | spot={snapshot.get('spot')}")
            elapsed=time.time()-started
            time.sleep(max(1.0,float(self.cfg["polling"].get("quote_seconds",10))-elapsed))


class MultiSymbolEngine:
    """Runs the same deterministic analysis pipeline for each enabled stock symbol."""

    def __init__(self, cfg=None):
        self.cfg = cfg or load_settings()
        self.store = Store(self.cfg["db_path_abs"])
        self.resolver = UpstoxClient(self.cfg["token"])
        self.engines: dict[str, IntelligenceEngine] = {}
        self.unavailable: dict[str, str] = {}
        universe = self.cfg.get("universe") or [{
            "symbol": self.cfg.get("app", {}).get("symbol", "RELIANCE"),
            "name": "Reliance Industries",
            "news_aliases": ["Reliance Industries", "RIL", "Jio"],
            "news_query": '"Reliance Industries" OR RIL',
        }]
        today = datetime.now(IST).date().isoformat()
        for item in universe:
            symbol = str(item.get("symbol", "")).upper().strip()
            if not symbol:
                continue
            try:
                rows = self.resolver.search_instrument(symbol, exchanges="NSE", segments="EQ", records=30)
                equity = next((r for r in rows if str(r.get("segment", "")).upper() == "NSE_EQ"
                               and str(r.get("trading_symbol", "")).upper() == symbol), None)
                if not equity or not equity.get("instrument_key") or not equity.get("isin"):
                    raise UpstoxError(f"Upstox could not resolve an exact NSE equity instrument for {symbol}.")
                contracts = self.resolver.option_contracts(equity["instrument_key"])
                if not contracts:
                    raise UpstoxError(f"{symbol} has no current NSE stock-option contracts in the Upstox instrument master.")
                symbol_cfg = copy.deepcopy(self.cfg)
                symbol_cfg["app"]["symbol"] = symbol
                symbol_cfg["app"]["name_for_symbol"] = item.get("name", symbol)
                symbol_cfg["app"]["underlying_key"] = equity["instrument_key"]
                symbol_cfg["app"]["isin"] = equity["isin"]
                symbol_cfg["news"]["entity_terms"] = item.get("news_aliases", [item.get("name", symbol), symbol])
                symbol_cfg["news"]["google_news_query"] = item.get("news_query", f'"{symbol}" when:1d')
                if item.get("official_url"):
                    symbol_cfg["news"]["official_url"] = item["official_url"]
                else:
                    symbol_cfg["news"].pop("official_url", None)
                    symbol_cfg["news"].pop("official_ril_url", None)
                engine = IntelligenceEngine(symbol_cfg, store=self.store)
                engine.cache["contracts"] = contracts
                engine.cache["contracts_fetched_date"] = today
                self.engines[symbol] = engine
                print(f"[universe] {symbol}: resolved {equity['instrument_key']} · {len(contracts)} option contracts")
            except Exception as exc:
                self.unavailable[symbol] = f"{type(exc).__name__}: {exc}"
                failure = {"ts": now_ist(), "symbol": symbol, "company_name": item.get("name", symbol),
                           "market_status": "UNKNOWN", "decision": "UNAVAILABLE / NO TRADE",
                           "error": self.unavailable[symbol], "execution_mode": "PAPER_ONLY"}
                self.store.save_snapshot(failure)
                print(f"[universe] {symbol}: disabled for this run · {self.unavailable[symbol]}")
        if not self.engines:
            raise UpstoxError("No configured V1 symbols could be resolved with stock-option contracts. Check Upstox token, instrument search and F&O availability.")

    def cycle_all(self, allow_background: bool = True) -> dict[str, dict]:
        first = next(iter(self.engines.values()))
        shared_context = {}
        try:
            shared_context["nifty"] = first.api.quote(self.cfg["app"]["nifty_key"])
            shared_context["vix"] = first.api.quote(self.cfg["app"]["india_vix_key"])
            shared_context["market_status"] = first._market_status()
        except Exception as exc:
            shared_context["market_status"] = "UNKNOWN"
            shared_context["context_error"] = f"{type(exc).__name__}: {exc}"
            print(f"[market-context] {shared_context['context_error']}")
        results = {}
        for symbol, engine in self.engines.items():
            results[symbol] = engine.cycle(allow_background=allow_background, shared_context=shared_context)
        # Optional remote mirror. Local analysis and paper trading remain independent of cloud availability.
        ok, detail = publish_snapshots(results)
        if ok:
            print(f"[cloud-sync] {detail}")
        elif detail != "cloud sync not configured":
            print(f"[cloud-sync] not updated: {detail}")
        return results

    def run_forever(self):
        print("RELIANCE Edge multi-stock engine started. Read-only Upstox data; paper mode only.")
        print("Universe: " + ", ".join(self.engines.keys()))
        while True:
            started = time.time()
            results = self.cycle_all(allow_background=True)
            for symbol, snapshot in results.items():
                print(f"[{snapshot.get('ts')}] {symbol:<10} {snapshot.get('decision')} | score={snapshot.get('score')} | market={snapshot.get('market_status')} | spot={snapshot.get('spot')}")
            elapsed = time.time() - started
            time.sleep(max(2.0, float(self.cfg["polling"].get("quote_seconds", 10)) - elapsed))

    def shutdown(self):
        for engine in self.engines.values():
            engine.executor.shutdown(wait=True, cancel_futures=True)
