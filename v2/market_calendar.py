from __future__ import annotations
import csv
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 45)  # NSE single-stock derivatives normal market close (2026)


def load_holidays(path: str | Path) -> dict[str, str]:
    holidays: dict[str, str] = {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"NSE holiday calendar is missing: {p}")
    with p.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            day = (row.get("date") or "").strip()
            if day:
                holidays[day] = (row.get("description") or "NSE holiday").strip()
    if not holidays:
        raise ValueError(f"NSE holiday calendar is empty or has no valid dates: {p}")
    return holidays


def session_state(now: datetime, holidays: dict[str, str] | None = None) -> tuple[str, str]:
    local = now.astimezone(IST)
    day = local.date().isoformat()
    if local.weekday() >= 5:
        return "CLOSED", "Weekend"
    if holidays:
        covered_years={key[:4] for key in holidays}
        if local.strftime("%Y") not in covered_years:
            return "CLOSED", f"No NSE holiday calendar loaded for {local.year}; update the calendar before collecting."
        if day in holidays:
            return "CLOSED", holidays[day]
    if local.time().replace(tzinfo=None) < SESSION_OPEN:
        return "WAIT", "Before NSE stock-derivatives regular session (09:15 IST)"
    if local.time().replace(tzinfo=None) >= SESSION_CLOSE:
        return "CLOSED", "NSE stock-derivatives regular session closed (15:45 IST)"
    return "OPEN", "NSE stock-derivatives regular session"


def seconds_until_open(now: datetime) -> float:
    local = now.astimezone(IST)
    target = datetime.combine(local.date(), SESSION_OPEN, tzinfo=IST)
    return max(1.0, (target - local).total_seconds())
