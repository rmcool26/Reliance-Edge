from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")


def publish_snapshots(snapshots: dict[str, dict]) -> tuple[bool, str]:
    """Publish latest per-symbol snapshots to Supabase. Uses a server-side secret only."""
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SECRET_KEY", "") or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")).strip()
    if not url and not key:
        return False, "cloud sync not configured"
    if not url or not key:
        return False, "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must both be configured"

    rows = []
    for symbol, payload in snapshots.items():
        stamp = payload.get("ts") or datetime.now(IST).isoformat(timespec="seconds")
        rows.append({"symbol": symbol.upper(), "payload": payload, "updated_at": stamp})
    if not rows:
        return False, "no snapshots to publish"

    try:
        response = requests.post(
            f"{url}/rest/v1/edge_latest_snapshots",
            params={"on_conflict": "symbol"},
            headers={
                **{"apikey": key},
                **({} if key.startswith("sb_secret_") else {"Authorization": f"Bearer {key}"}),
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates,return=minimal",
            },
            json=rows,
            timeout=10,
        )
        if response.status_code not in (200, 201, 204):
            return False, f"Supabase HTTP {response.status_code}: {response.text[:500]}"
        return True, f"mirrored {len(rows)} symbol snapshots"
    except requests.RequestException as exc:
        return False, f"{type(exc).__name__}: {exc}"
