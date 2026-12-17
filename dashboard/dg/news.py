"""
Crypto headlines from free public RSS feeds (headline, source, time, link only), cached for offline use.
Used as CONTEXT next to market-mood changes. Never as a trading signal.
"""
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import pandas as pd
import requests

from .delta_client import offline

FEEDS = [("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
         ("Cointelegraph", "https://cointelegraph.com/rss"),
         ("Decrypt", "https://decrypt.co/feed")]
TOPICS = {  # tag -> keywords (lower-case, whole words or phrases)
    "ETF / institutions": ["etf", "etfs", "blackrock", "fidelity", "inflows", "outflows", "institutional", "treasury"],
    "Regulation": ["sec", "regulat*", "lawsuit", "ban", "bans", "court", "rbi", "sebi", "tax", "compliance"],
    "Macro / rates": ["fed", "rate cut", "rate cuts", "rate hike", "rate hikes", "inflation", "cpi", "powell", "dollar",
                      "jobs report", "recession"],
    "Hack / exploit": ["hack*", "exploit*", "stolen", "breach", "drained"],
    "Liquidations / leverage": ["liquidat*", "leverage*", "open interest", "funding rate", "short squeeze"],
    "Bitcoin": ["bitcoin", "btc"],
}
BTC_WORDS = ["bitcoin", "btc", "crypto market", "crypto"]


def tag(title):
    t = title.lower()
    def hit(w):
        pat = r"\b" + re.escape(w[:-1]) if w.endswith("*") else r"\b" + re.escape(w) + r"\b"
        return re.search(pat, t) is not None
    return [k for k, words in TOPICS.items() if any(hit(w) for w in words)]


def parse_rss(xml_text, source):
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        try:
            ts = pd.Timestamp(parsedate_to_datetime(pub)).tz_convert("UTC") if pub else None
        except (TypeError, ValueError):
            ts = None
        if title:
            out.append({"title": title, "source": source, "link": link,
                        "time_utc": ts.isoformat() if ts is not None else None, "tags": tag(title)})
    return out


def fetch(cache_path, feeds=FEEDS, timeout=4, session=None):
    """Returns (items newest first, origin label). origin: 'live', 'cached (time)', or 'unavailable'."""
    items, errors = [], []
    if not offline():
        s = session or requests.Session()
        for name, url in feeds:
            try:
                r = s.get(url, timeout=timeout, headers={"User-Agent": "driftguard-dashboard/1.0"})
                r.raise_for_status()
                items += parse_rss(r.text, name)
            except (requests.RequestException, ET.ParseError) as e:
                errors.append(f"{name}: {type(e).__name__}")
    if items:
        items.sort(key=lambda h: h["time_utc"] or "", reverse=True)
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"fetched_utc": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "items": items}, f)
        return items, "live", errors
    try:
        with open(cache_path, encoding="utf-8") as f:
            c = json.load(f)
        return c["items"], f"cached ({c['fetched_utc']})", errors
    except (OSError, ValueError, KeyError):
        return [], "unavailable", errors


def relevant(items, since=None, until=None, btc_only=True, limit=8):
    """Headlines in a time window, BTC/crypto-related first, then market-moving topics."""
    sel = []
    for h in items:
        t = pd.Timestamp(h["time_utc"]) if h.get("time_utc") else None
        if since is not None and (t is None or t < since):
            continue
        if until is not None and (t is None or t > until):
            continue
        if btc_only and not any(w in h["title"].lower() for w in BTC_WORDS) and not (set(h["tags"]) - {"Bitcoin"}):
            continue
        sel.append(h)
    sel.sort(key=lambda h: (len(set(h["tags"]) - {"Bitcoin"}) > 0, h["time_utc"] or ""), reverse=True)
    return sel[:limit]
