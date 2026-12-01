from __future__ import annotations

from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo
import requests

IST = ZoneInfo("Asia/Kolkata")
BASE = "https://api.upstox.com"


class UpstoxError(RuntimeError):
    pass


class UpstoxClient:
    """Read-only Upstox Analytics API client. No order methods are implemented."""
    def __init__(self, token: str):
        if not token:
            raise UpstoxError("UPSTOX_ACCESS_TOKEN is blank. Run connect_upstox.bat first.")
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Reliance-Edge/1.0",
        })

    def get(self, path: str, params: dict | None = None) -> dict:
        try:
            res = self.session.get(BASE + path, params=params, timeout=18)
        except requests.RequestException as exc:
            raise UpstoxError(f"Network error: {type(exc).__name__}: {exc}") from exc
        if res.status_code == 401:
            raise UpstoxError("Upstox returned 401: Analytics Token is invalid, expired or revoked.")
        if res.status_code == 403:
            raise UpstoxError("Upstox returned 403: confirm Analytics API permission and account access.")
        if res.status_code == 429:
            raise UpstoxError("Upstox rate limit (429). Engine will back off before retrying.")
        if not res.ok:
            raise UpstoxError(f"Upstox HTTP {res.status_code}: {res.text[:400]}")
        try:
            payload = res.json()
        except ValueError as exc:
            raise UpstoxError("Upstox response was not JSON.") from exc
        if payload.get("status") == "error":
            raise UpstoxError(str(payload.get("errors") or payload))
        return payload

    def quote(self, instrument_key: str) -> dict:
        payload = self.get("/v2/market-quote/quotes", {"instrument_key": instrument_key})
        data = payload.get("data") or {}
        if not data:
            raise UpstoxError(f"No quote returned for {instrument_key}.")
        q = next(iter(data.values()))
        if not isinstance(q, dict):
            raise UpstoxError("Unexpected quote response.")
        return q

    def candles(self, instrument_key: str, interval: int = 5, days: int = 12) -> list:
        end = datetime.now(IST).date()
        start = end - timedelta(days=days)
        key = quote(instrument_key, safe="")
        path = f"/v3/historical-candle/{key}/minutes/{interval}/{end.isoformat()}/{start.isoformat()}"
        payload = self.get(path)
        return (payload.get("data") or {}).get("candles") or []

    def candles_range(self, instrument_key: str, start: date, end: date, interval: int = 5) -> list:
        key = quote(instrument_key, safe="")
        path = f"/v3/historical-candle/{key}/minutes/{interval}/{end.isoformat()}/{start.isoformat()}"
        payload = self.get(path)
        return (payload.get("data") or {}).get("candles") or []

    def intraday_candles(self, instrument_key: str, interval: int = 5) -> list:
        key = quote(instrument_key, safe="")
        path = f"/v3/historical-candle/intraday/{key}/minutes/{interval}"
        payload = self.get(path)
        return (payload.get("data") or {}).get("candles") or []

    def search_instrument(self, query: str, *, exchanges: str = "NSE", segments: str = "EQ", records: int = 30) -> list[dict]:
        """Resolve a current NSE equity instrument from Upstox's instrument search."""
        payload = self.get("/v2/instruments/search", {
            "query": query,
            "exchanges": exchanges,
            "segments": segments,
            "page_number": 1,
            "records": min(30, max(1, int(records))),
        })
        rows = payload.get("data") or []
        return rows if isinstance(rows, list) else []

    def option_contracts(self, underlying_key: str) -> list[dict]:
        payload = self.get("/v2/option/contract", {"instrument_key": underlying_key})
        rows = payload.get("data") or []
        return rows if isinstance(rows, list) else []

    def option_chain(self, underlying_key: str, expiry: str) -> list[dict]:
        payload = self.get("/v2/option/chain", {"instrument_key": underlying_key, "expiry_date": expiry})
        rows = payload.get("data") or []
        return rows if isinstance(rows, list) else []

    def market_news(self, underlying_key: str) -> list[dict]:
        payload = self.get("/v2/news", {
            "category": "instrument_keys", "instrument_keys": underlying_key,
            "page_number": 1, "page_size": 50,
        })
        data = payload.get("data") or []
        if isinstance(data, dict):
            # Current response is keyed by instrument_key, with each value an article list.
            rows = []
            for value in data.values():
                if isinstance(value, list): rows.extend(value)
            if not rows:
                rows = data.get("news") or data.get("items") or []
            data = rows
        if not isinstance(data, list): return []
        normalised=[]
        for item in data:
            if not isinstance(item, dict): continue
            normalised.append({**item,
                "title":item.get("heading") or item.get("title") or item.get("headline"),
                "summary":item.get("summary") or item.get("description"),
                "url":item.get("article_link") or item.get("url") or item.get("link"),
                "published_at":item.get("published_time") or item.get("published_at") or item.get("publish_time")})
        return normalised

    def income_statement(self, isin: str) -> dict:
        return self.get(f"/v2/fundamentals/{isin}/income-statement", {
            "type": "consolidated", "time_period": "quarterly", "fs": "false"})

    def key_ratios(self, isin: str) -> list[dict]:
        payload = self.get(f"/v2/fundamentals/{isin}/key-ratios")
        rows = payload.get("data") or []
        return rows if isinstance(rows, list) else []
