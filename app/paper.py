from __future__ import annotations
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def paper_agent(store, strategy: dict, option_chain: list[dict], cfg: dict, now=None, market_open: bool = True,
                symbol: str = "RELIANCE") -> dict:
    now = now or datetime.now(IST)
    p = cfg["paper"]
    if not p.get("enabled", True):
        return {"name":"Paper Trading Agent","status":"disabled"}
    symbol = str(symbol or "RELIANCE").upper()
    active = store.open_trade(symbol)
    # Mark/exit an existing paper trade using the contract's current BID (realistic exit-side proxy).
    if active:
        if not market_open:
            return {"name":"Paper Trading Agent","status":"open_market_closed","trade_id":active["id"],
                    "note":"No stale/closed-market option quote is used to simulate an exit."}
        current = None
        for row in option_chain or []:
            for k in ("call_options","put_options"):
                opt = row.get(k) or {}
                if opt.get("instrument_key") == active.get("instrument_key"):
                    md = opt.get("market_data") or {}
                    current = md.get("bid_price")
                    break
            if current is not None: break
        if current is not None and float(current) > 0:
            current=float(current)
            reason=None
            opposite = "BUY PE" if active.get("side") == "BUY CE" else "BUY CE"
            if current <= float(active["stop_price"]): reason="STOP_LOSS"
            elif current >= float(active["target_price"]): reason="TARGET"
            elif strategy.get("decision") == opposite: reason="OPPOSITE_SIGNAL"
            elif now.strftime("%H:%M") >= cfg["strategy"].get("force_exit_at","15:20"): reason="TIME_EXIT"
            if reason:
                store.close_trade(int(active["id"]), current, reason, float(p.get("transaction_cost_per_side_inr",0)))
                return {"name":"Paper Trading Agent","status":"closed","trade_id":active["id"],"exit_price":current,"reason":reason}
            return {"name":"Paper Trading Agent","status":"open","trade_id":active["id"],"mark_bid":current,
                    "unrealized_gross_pnl":(current-float(active["entry_price"]))*int(active["quantity"])}
        return {"name":"Paper Trading Agent","status":"open_quote_missing","trade_id":active["id"]}

    if not strategy.get("entry_allowed") or strategy.get("decision") not in ("BUY CE","BUY PE"):
        return {"name":"Paper Trading Agent","status":"flat"}
    day = now.date().isoformat()
    todays = [t for t in store.trades(500) if str(t.get("opened_at", "")).startswith(day)]
    if len(todays) >= int(p.get("max_entries_per_day",2)):
        return {"name":"Paper Trading Agent","status":"daily_limit_reached"}
    open_positions = store.open_trades()
    if len(open_positions) >= int(p.get("max_open_positions", 1)):
        return {"name":"Paper Trading Agent","status":"portfolio_position_limit_reached",
                "note":"The portfolio-level paper position limit is already occupied by another symbol."}
    c = strategy.get("option") or {}
    ask = float(c.get("ask") or 0)
    lot = int(c.get("lot_size") or 0)
    if ask <= 0 or lot <= 0:
        return {"name":"Paper Trading Agent","status":"rejected_missing_ask_or_lot"}
    stop = round(ask*(1-float(p.get("stop_loss_pct",0.20))),2)
    target = round(ask*(1+float(p.get("target_pct",0.35))),2)
    quantity = lot * int(p.get("assumed_lots",1))
    trade = {"opened_at":now.isoformat(timespec="seconds"),"underlying_symbol":symbol,"side":strategy["decision"],
        "trading_symbol":c.get("trading_symbol"),"instrument_key":c.get("instrument_key"),
        "expiry":c.get("expiry"),"strike":c.get("strike"),"option_type":c.get("option_type"),
        "lot_size":lot,"quantity":quantity,"entry_price":ask,"stop_price":stop,"target_price":target,
        "entry_basis":"ASK price to simulate a buyer; exits use BID when available",
        "assumption":"One paper lot by default; percentage stop/target are unvalidated starter settings."}
    store.open_paper_trade(trade)
    return {"name":"Paper Trading Agent","status":"opened","paper_trade":trade}
