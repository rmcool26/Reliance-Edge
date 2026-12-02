from __future__ import annotations
from dataclasses import dataclass
import pandas as pd

@dataclass(frozen=True)
class OptionReplay:
    status: str
    symbol: str
    instrument_key: str
    entry_at: str | None
    exit_at: str | None
    entry_ask: float | None
    exit_bid: float | None
    quantity: int
    gross_pnl: float | None
    costs: float | None
    net_pnl: float | None
    reason: str


def replay_long_option(quotes: pd.DataFrame, *, symbol: str, instrument_key: str,
                       signal_time, exit_time, quantity: int, cost_per_side_inr: float=0.0,
                       max_entry_delay_seconds: int=30, max_exit_quote_age_seconds: int=30) -> OptionReplay:
    """Replay observed quotes only: buy at ask and exit at bid; never fabricate a missing quote."""
    required={"observed_at","instrument_key","bid","ask"}
    missing=required-set(quotes.columns)
    if missing: raise ValueError(f"Missing option quote columns: {sorted(missing)}")
    if int(quantity)<=0: raise ValueError("quantity must be positive")
    x=quotes[quotes.instrument_key.astype(str)==str(instrument_key)].copy()
    if x.empty:
        return OptionReplay("UNRESOLVED",symbol.upper(),str(instrument_key),None,None,None,None,int(quantity),None,None,None,"No observed quotes for contract.")
    x["observed_at"]=pd.to_datetime(x.observed_at,utc=True,errors="coerce")
    x["bid"]=pd.to_numeric(x.bid,errors="coerce"); x["ask"]=pd.to_numeric(x.ask,errors="coerce")
    x=x.dropna(subset=["observed_at"]).sort_values("observed_at")
    entry_target=pd.to_datetime(signal_time,utc=True); exit_target=pd.to_datetime(exit_time,utc=True)
    entry_candidates=x[(x.observed_at>=entry_target)&(x.observed_at<=entry_target+pd.Timedelta(seconds=max_entry_delay_seconds))]
    entry_candidates=entry_candidates[(entry_candidates.ask>0)&(entry_candidates.bid>0)&(entry_candidates.ask>=entry_candidates.bid)]
    if entry_candidates.empty:
        return OptionReplay("UNRESOLVED",symbol.upper(),str(instrument_key),None,None,None,None,int(quantity),None,None,None,"No valid two-sided quote within entry delay.")
    entry=entry_candidates.iloc[0]
    exits=x[(x.observed_at<=exit_target)&(x.observed_at>=exit_target-pd.Timedelta(seconds=max_exit_quote_age_seconds))]
    exits=exits[exits.bid>0]
    if exits.empty:
        return OptionReplay("UNRESOLVED",symbol.upper(),str(instrument_key),str(entry.observed_at),None,float(entry.ask),None,int(quantity),None,None,None,"No positive recent bid; exit price not fabricated.")
    exit_row=exits.iloc[-1]
    gross=(float(exit_row.bid)-float(entry.ask))*int(quantity); costs=float(cost_per_side_inr)*2
    return OptionReplay("CLOSED",symbol.upper(),str(instrument_key),str(entry.observed_at),str(exit_row.observed_at),
        float(entry.ask),float(exit_row.bid),int(quantity),round(gross,2),round(costs,2),round(gross-costs,2),
        "Observed ask-side entry and bid-side exit; costs applied.")
