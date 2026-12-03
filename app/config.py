from __future__ import annotations

from pathlib import Path
import os
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def load_settings() -> dict:
    path = ROOT / "config" / "settings.yaml"
    with path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    cfg["root"] = str(ROOT)
    cfg["token"] = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
    db = Path(cfg["app"].get("db_path", "data/reliance_edge.db"))
    cfg["db_path_abs"] = str((ROOT / db).resolve())
    return cfg


def load_v2_settings() -> dict:
    """Load V1 connection/universe settings plus isolated V2 research gates and budgets."""
    cfg = load_settings()
    v2_path = ROOT / "config" / "v2_research.yaml"
    with v2_path.open("r", encoding="utf-8") as f:
        v2 = yaml.safe_load(f) or {}
    cfg["v2"] = v2
    cfg["trading"] = v2.get("trading", {})
    cfg["release"] = v2.get("release", {})
    cfg["risk"] = v2.get("risk", {})
    cfg["v2_research_score"] = v2.get("research_score", {})
    cfg["v2_option_filters"] = v2.get("option_filters", {})
    # Keep V1 settings read-only for Upstox connection and instrument aliases;
    # V2 explicitly overrides all trading permissions and risk amounts.
    cfg["paper"] = {
        "enabled": bool(cfg["trading"].get("execution") == "paper_only"),
        "max_open_positions": 0,
        "max_entries_per_day": 0,
        "max_premium_per_trade_inr": float(cfg["risk"].get("max_premium_per_trade_inr", 0) or 0),
        "max_daily_loss_inr": float(cfg["risk"].get("max_daily_loss_inr", 0) or 0),
    }
    cfg["strategy"] = {
        **cfg.get("strategy", {}),
        **v2.get("option_filters", {}),
        "no_entry_before": v2.get("session", {}).get("no_entry_before", "09:30"),
        "no_new_entry_after": v2.get("session", {}).get("no_new_entry_after", "14:45"),
    }
    return cfg
