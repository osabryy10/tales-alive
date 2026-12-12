"""Find what is trending right now (free sources, no key needed except YouTube)."""
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import requests

UA = {"User-Agent": "ViralStudio/1.0 (personal content tool)"}
HT = "{https://trends.google.com/trending/rss}"


def google_trends(region="US", limit=20):
    r = requests.get(f"https://trends.google.com/trending/rss?geo={region}", headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for item in ET.fromstring(r.content).iter("item"):
        news = [n.findtext(f"{HT}news_item_title") for n in item.findall(f"{HT}news_item")]
        out.append({
            "source": "Google Trends",
            "title": item.findtext("title"),
            "score": item.findtext(f"{HT}approx_traffic") or "",
            "context": " | ".join(x for x in news[:2] if x),
        })
    return out[:limit]


def wikipedia_most_read(limit=15):
    d = date.today() - timedelta(days=1)
    url = f"https://api.wikimedia.org/feed/v1/wikipedia/en/featured/{d:%Y/%m/%d}"
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    arts = r.json().get("mostread", {}).get("articles", [])
    skip = ("Main_Page", "Special:", "Wikipedia:")
    out = []
    for a in arts:
        if a.get("title", "").startswith(skip):
            continue
        out.append({"source": "Wikipedia most-read", "title": a.get("normalizedtitle", a["title"]),
                    "score": f"{a.get('views', 0):,} views", "context": a.get("extract", "")[:300]})
    return out[:limit]


def on_this_day_facts(limit=10):
    d = date.today()
    r = requests.get(f"https://api.wikimedia.org/feed/v1/wikipedia/en/onthisday/selected/{d:%m/%d}",
                     headers=UA, timeout=20)
    r.raise_for_status()
    return [{"source": "On this day", "title": f"{e.get('year')}: {e.get('text', '')}",
             "score": "history fact", "context": ""} for e in r.json().get("selected", [])[:limit]]


def youtube_trending(api_key, region="US", limit=15):
    if not api_key:
        return []
    r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=20, params={
        "part": "snippet,statistics", "chart": "mostPopular", "regionCode": region,
        "maxResults": limit, "key": api_key})
    r.raise_for_status()
    return [{"source": "YouTube trending", "title": v["snippet"]["title"],
             "score": f"{int(v['statistics'].get('viewCount', 0)):,} views",
             "context": v["snippet"].get("channelTitle", "")} for v in r.json().get("items", [])]


def all_trends(settings) -> tuple[list, list]:
    """Returns (trends, errors). One failing source never stops the others."""
    trends, errors = [], []
    jobs = [
        ("Google Trends", lambda: google_trends(settings["region"])),
        ("Wikipedia", wikipedia_most_read),
        ("On this day", on_this_day_facts),
        ("YouTube", lambda: youtube_trending(settings.get("youtube_api_key"), settings["region"])),
    ]
    for name, fn in jobs:
        try:
            trends += fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
    return trends, errors
