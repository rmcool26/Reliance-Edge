from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo
import hashlib
import re
import time
try:
    import feedparser
except ImportError:  # optional during offline strategy tests; install via requirements for news ingestion
    feedparser = None
import requests
from bs4 import BeautifulSoup

IST = ZoneInfo("Asia/Kolkata")
POSITIVE = {
    "record profit": 2.0, "profit rises": 1.6, "net profit growth": 1.6, "strong results": 1.5,
    "partnership": 1.0, "approved": 1.2, "approval": 1.2, "acquisition": 0.9,
    "investment": 0.8, "expansion": 0.8, "launches": 0.7, "launch": 0.7,
    "capacity expansion": 1.0, "order win": 1.0, "growth": 0.7, "upgrade": 0.6,
    "funding": 0.5, "debt reduction": 1.0, "dividend": 0.6, "buyback": 0.7,
}
NEGATIVE = {
    "fraud": -2.0, "probe": -1.4, "investigation": -1.2, "penalty": -1.3, "fine": -1.0,
    "tax demand": -1.1, "regulatory action": -1.4, "license cancelled": -1.7,
    "shutdown": -1.5, "fire at": -1.2, "outage": -1.1, "downgrade": -1.0,
    "profit falls": -1.5, "profit decline": -1.5, "loss widens": -1.5,
    "misses estimates": -1.0, "weak results": -1.1, "debt rises": -0.8,
    "delay": -0.6, "cancellation": -0.8, "decline": -0.6,
}
ENTITY = re.compile(r"\b(reliance industries|reliance ind|\bril\b|jio platforms|jio|reliance retail|reliance new energy|reliance foundation|ine002a01018)\b", re.I)


def _parse_date(entry) -> str | None:
    for key in ("published", "updated", "created"):
        value = entry.get(key)
        if value:
            try:
                dt = parsedate_to_datetime(value)
                if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(IST).isoformat(timespec="seconds")
            except Exception:
                pass
    return None


def _date_from_text(text: str) -> str | None:
    for pattern, fmt in ((r"\b[A-Z][a-z]{2} \d{1,2}, \d{4}\b", "%b %d, %Y"),
                         (r"\b\d{1,2} [A-Z][a-z]{2} \d{4}\b", "%d %b %Y"),
                         (r"\b\d{1,2} [A-Z][a-z]+ \d{4}\b", "%d %B %Y"),
                         (r"\b\d{4}-\d{2}-\d{2}\b", "%Y-%m-%d")):
        m=re.search(pattern,text or "")
        if m:
            try: return datetime.strptime(m.group(0),fmt).replace(tzinfo=IST).isoformat(timespec="seconds")
            except ValueError: pass
    return None


def _normalise_date(value):
    if value is None: return None
    if isinstance(value,(int,float)) or (isinstance(value,str) and value.isdigit()):
        try:
            n=float(value); n=n/1000 if n>10_000_000_000 else n
            return datetime.fromtimestamp(n,timezone.utc).astimezone(IST).isoformat(timespec="seconds")
        except Exception: return None
    try:
        dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=IST)
        return dt.astimezone(IST).isoformat(timespec="seconds")
    except Exception:
        try:
            dt=parsedate_to_datetime(str(value))
            if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(IST).isoformat(timespec="seconds")
        except Exception: return None


def _score(title: str, summary: str) -> tuple[float, str]:
    text = f"{title} {summary}".lower()
    pos = sum(v for k,v in POSITIVE.items() if k in text)
    neg = sum(v for k,v in NEGATIVE.items() if k in text)
    raw = max(-2.5, min(2.5, pos + neg))
    val = raw / 2.5
    sentiment = "positive" if val >= 0.15 else "negative" if val <= -0.15 else "neutral"
    return val, sentiment


def _clean_html(s: str) -> str:
    return re.sub(r"\s+", " ", BeautifulSoup(s or "", "html.parser").get_text(" ")).strip()


class NewsCollector:
    def __init__(self, config: dict, upstox=None):
        self.cfg = config
        self.upstox = upstox
        self.symbol = str(config.get("app", {}).get("symbol", "RELIANCE")).upper()
        self.entity_terms = [str(x).strip().lower() for x in config.get("news", {}).get("entity_terms", []) if str(x).strip()]
        if not self.entity_terms:
            self.entity_terms = ["reliance industries", "ril", "jio platforms", "reliance retail"]
        self.session = requests.Session()
        self.session.headers.update({"User-Agent":"Mozilla/5.0 (compatible; RelianceEdge/1.0; +personal-research)"})

    def _matches_entity(self, text: str) -> bool:
        lower = (text or "").lower()
        return any(term in lower for term in self.entity_terms)

    def collect(self) -> list[dict]:
        raw_items = []
        if feedparser is None:
            raise RuntimeError("feedparser is not installed. Run setup_windows.bat to install requirements.")
        # Official Reliance investor announcements. This is an issuer-primary source,
        # separate from media headlines. Parsing failures do not stop other feeds.
        try:
            official_url = self.cfg["news"].get("official_url") or self.cfg["news"].get("official_ril_url")
            if official_url:
                res = self.session.get(official_url, timeout=8)
                res.raise_for_status()
                soup = BeautifulSoup(res.text, "html.parser")
                for a in soup.select("a[href]"):
                    title = _clean_html(a.get_text(" "))
                    href = a.get("href", "")
                    if len(title) < 18 or not href:
                        continue
                    row = a.find_parent("tr")
                    row_text = _clean_html(row.get_text(" ")) if row else ""
                    full_url = href if href.startswith("http") else "https://www.ril.com" + href
                    if "rilstaticasset" in full_url or href.lower().endswith((".pdf", ".html")):
                        raw_items.append({"title":title,"summary":row_text,"url":full_url,
                            "published_at":_date_from_text(row_text or title),"source":"Reliance Investor Relations","trust":1.0,"kind":"official_issuer"})
        except Exception:
            pass
        for feed in self.cfg["news"].get("rss_feeds", []):
            try:
                feed_response = self.session.get(feed["url"], timeout=7)
                feed_response.raise_for_status()
                parsed = feedparser.parse(feed_response.content)
                for e in parsed.entries[:int(self.cfg["news"].get("max_items_per_source", 50))]:
                    title = _clean_html(e.get("title", ""))
                    summary = _clean_html(e.get("summary", "") or e.get("description", ""))
                    if not self._matches_entity(f"{title} {summary}"):
                        continue
                    raw_items.append({"title":title,"summary":summary,"url":e.get("link", ""),
                        "published_at":_parse_date(e),"source":feed["name"],"trust":float(feed.get("trust",0.5)),"kind":feed.get("kind")})
            except Exception:
                continue
        # Free Google News RSS search. Headlines remain source-linked; snippets are not treated as official facts.
        try:
            q = self.cfg["news"].get("google_news_query", f'"{self.symbol}" when:1d')
            url = "https://news.google.com/rss/search?q=" + quote_plus(q) + "&hl=en-IN&gl=IN&ceid=IN:en"
            feed_response = self.session.get(url, timeout=7)
            feed_response.raise_for_status()
            parsed = feedparser.parse(feed_response.content)
            for e in parsed.entries[:40]:
                title = _clean_html(e.get("title", ""))
                summary = _clean_html(e.get("summary", ""))
                if self._matches_entity(f"{title} {summary}"):
                    raw_items.append({"title":title,"summary":summary,"url":e.get("link", ""),
                        "published_at":_parse_date(e),"source":"Google News discovery","trust":0.55,"kind":"aggregator"})
        except Exception:
            pass
        if self.upstox:
            try:
                rows = self.upstox.market_news(self.cfg["app"]["underlying_key"])
                for e in rows:
                    title = _clean_html(e.get("title", "") or e.get("headline", ""))
                    summary = _clean_html(e.get("description", "") or e.get("summary", ""))
                    if title:
                        raw_items.append({"title":title,"summary":summary,"url":e.get("url", "") or e.get("link", ""),
                            "published_at":_normalise_date(e.get("published_at") or e.get("publish_time")),"source":"Upstox News","trust":0.78,"kind":"broker_news"})
            except Exception:
                pass
        now = datetime.now(IST)
        max_age = int(self.cfg["news"].get("max_age_hours", 36))
        results, seen = [], set()
        for r in raw_items:
            title = r.get("title", "").strip()
            if not title:
                continue
            key = re.sub(r"[^a-z0-9]+", "", title.lower())
            if key in seen: continue
            seen.add(key)
            published = _normalise_date(r.get("published_at"))
            age_hours = max_age + 1
            if published:
                try:
                    dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
                    if dt.tzinfo is None: dt = dt.replace(tzinfo=IST)
                    age_hours = max(0.0, (now - dt.astimezone(IST)).total_seconds()/3600)
                except Exception:
                    published = None
            if age_hours > max_age and published:
                continue
            score, sentiment = _score(title, r.get("summary", ""))
            decay = max(0.25, 1.0 - (age_hours / max_age))
            weighted = score * float(r.get("trust",0.5)) * decay
            identity = hashlib.sha256((self.symbol + key + str(published or "")).encode()).hexdigest()[:24]
            results.append({**r,"id":identity,"symbol":self.symbol,"retrieved_at":now.isoformat(timespec="seconds"),
                "age_hours":round(age_hours,1),"raw_score":round(score,3),"score":round(weighted,3),"sentiment":sentiment})
        return results


def news_agent(items: list[dict]) -> dict:
    if not items:
        return {"name":"News Catalyst Agent", "status":"no_fresh_news", "score":0.0,
                "count":0, "reason":"No fresh company-specific news found in configured free sources."}
    now=datetime.now(IST)
    use=[]
    for item in items:
        stamp=item.get("published_at") or item.get("retrieved_at")
        try:
            dt=datetime.fromisoformat(str(stamp).replace("Z","+00:00"))
            if dt.tzinfo is None: dt=dt.replace(tzinfo=IST)
            age=max(0.0,(now-dt.astimezone(IST)).total_seconds()/3600)
        except Exception:
            age=999
        if age<=36:
            copy=dict(item)
            copy["age_hours"]=round(age,1)
            base=float(copy.get("raw_score",copy.get("score",0)) or 0)
            trust=float(copy.get("trust",0.5) or 0.5)
            decay=max(0.25,1.0-(age/36.0))
            copy["score"]=round(base*trust*decay,3)
            use.append(copy)
    if not use:
        return {"name":"News Catalyst Agent", "status":"no_fresh_news", "score":0.0,"count":0}
    # Avoid letting multiple repeated syndications of one story dominate by clamping the aggregate.
    raw = sum(float(i.get("score",0)) for i in use[:12]) / max(1, min(4, len(use)))
    score = max(-1.0, min(1.0, raw))
    return {"name":"News Catalyst Agent", "status":"ok", "score":score,
            "count":len(use),"positive":sum(i.get("sentiment")=="positive" for i in use),
            "negative":sum(i.get("sentiment")=="negative" for i in use),
            "neutral":sum(i.get("sentiment")=="neutral" for i in use),
            "headlines":use[:8],"reason":"Deterministic headline scan; source links are shown for manual verification."}
