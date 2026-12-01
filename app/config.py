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
