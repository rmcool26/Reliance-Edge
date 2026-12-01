from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from app.engine import MultiSymbolEngine


def main():
    desk = MultiSymbolEngine()
    try:
        reports = desk.cycle_all(allow_background=False)
        print("\n========== RELIANCE EDGE — V1 MULTI-STOCK REPORT ==========")
        for symbol, result in reports.items():
            strategy = result.get("strategy") or {}
            option = strategy.get("option") or {}
            news = result.get("news") or {}
            print(f"\n{symbol} — {result.get('company_name', symbol)}")
            print(f"  Time / status: {result.get('ts','—')} · {result.get('market_status','UNKNOWN')}")
            print(f"  Spot:           {result.get('spot','—')}")
            print(f"  Decision:       {result.get('decision','DATA ERROR / NO TRADE')}")
            print(f"  Bias / score:   {strategy.get('bias','—')} / {strategy.get('score','—')} (score is not a probability)")
            if option:
                print(f"  Contract:       {option.get('trading_symbol') or option.get('option_type')} · {option.get('expiry')} · strike {option.get('strike')}")
                print(f"  Bid / ask:      {option.get('bid')} / {option.get('ask')}")
            print(f"  News:           {news.get('status','—')} · {news.get('count',0)} current headlines")
            for reason in strategy.get("reasons", [])[:3]:
                print(f"    - {reason}")
            if result.get("error"):
                print(f"  Error:          {result['error']}")
        for symbol, error in desk.unavailable.items():
            print(f"\n{symbol}: UNAVAILABLE / NO TRADE — {error}")
        print("\nExecution: PAPER ONLY — no broker orders were sent.")
        print("Reports saved to the shared local SQLite archive.")
    finally:
        desk.shutdown()


if __name__ == "__main__":
    main()
