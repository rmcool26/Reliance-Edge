from __future__ import annotations
from dataclasses import dataclass
from .patterns import PatternEvent

@dataclass(frozen=True)
class ResearchDecision:
    model: str
    decision: str
    score: float
    entry_allowed: bool
    reasons: tuple[str,...]
    pattern: str|None=None

WEIGHTS={"news":15,"trend15":20,"price_location":15,"pattern":20,"vwap_momentum":10,"relative_volume":10,"market_sector":10}


def model_signal(model:str,*,direction:str,pattern:PatternEvent|None,trend15:float,price_location:float,
                 vwap_momentum:float,relative_volume:float,market_sector:float,news_score:float|None,
                 news_verified:bool,option_eligible:bool=True,risk_approved:bool=True)->ResearchDecision:
    side=direction.upper()
    if side not in ("BULLISH","BEARISH"):
        return ResearchDecision(model,"NO TRADE",0.0,False,("No directional setup supplied.",))
    sign=1 if side=="BULLISH" else -1
    pattern_ok=bool(pattern and pattern.status=="CONFIRMED" and pattern.direction==side)
    vals={"news":sign*max(-1,min(1,float(news_score))) if news_score is not None and news_verified else 0.0,
          "trend15":sign*max(-1,min(1,trend15)),"price_location":sign*max(-1,min(1,price_location)),
          "pattern":1.0 if pattern_ok else -1.0,"vwap_momentum":sign*max(-1,min(1,vwap_momentum)),
          "relative_volume":max(0,min(1,relative_volume)),"market_sector":sign*max(-1,min(1,market_sector))}
    score=sum(WEIGHTS[k]*max(-1,min(1,v)) for k,v in vals.items())
    reasons=[f"Research score {score:.1f}/100; not a probability or production signal."]
    if not news_verified or news_score is None: reasons.append("Hybrid news gate failed: no verified timestamp-eligible catalyst.")
    if not pattern_ok: reasons.append("Pattern was not confirmed by the immediately following completed 5m candle.")
    if sign*trend15<=0: reasons.append("15m trend does not support proposed direction.")
    if not option_eligible: reasons.append("No eligible liquid option contract.")
    if not risk_approved: reasons.append("Risk approval failed.")
    gates=news_verified and news_score is not None and pattern_ok and sign*trend15>0 and option_eligible and risk_approved
    allowed=gates and score>=70
    decision=("BUY CE" if side=="BULLISH" else "BUY PE") if allowed else "NO TRADE"
    return ResearchDecision(model,decision,round(score,2),allowed,tuple(reasons),pattern.pattern if pattern else None)
