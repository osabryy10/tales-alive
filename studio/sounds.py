"""Trending songs to add inside TikTok / Instagram (their in-app music library is licensed, so the song is
added there — never baked into our video file, which would break copyright on YouTube)."""
import json
from datetime import date

import requests

from .config import DATA

CACHE = DATA / "top_songs.json"


def top_songs(country: str = "us") -> list:
    """Today's 50 most-played songs (Apple Music's free official chart), cached for the day."""
    c = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    if c.get("day") == str(date.today()) and c.get("songs"):
        return c["songs"]
    try:
        r = requests.get(f"https://rss.applemarketingtools.com/api/v2/{country}/music/most-played/50/songs.json",
                         timeout=30)
        songs = [{"song": s["name"], "artist": s["artistName"]} for s in r.json()["feed"]["results"]]
        CACHE.write_text(json.dumps({"day": str(date.today()), "songs": songs}, indent=1), encoding="utf-8")
        return songs
    except Exception:  # noqa: BLE001
        return c.get("songs", [])


def pick_for_clip(title: str, emotion: str, n: int = 3) -> list:
    """Asks the AI which popular songs fit this emotional clip best (sad / slow / meaningful ones)."""
    songs = top_songs()
    if not songs:
        return []
    try:
        from .brain import _ask, _json
        res = _json(_ask(
            f"Emotional TikTok edit: '{title}' (feeling: {emotion}). From these currently most-played songs:\n"
            f"{json.dumps(songs, ensure_ascii=False)}\n"
            f"Pick the {n} that would fit best as a background sound for an emotional true-story edit "
            "(slow, sad, nostalgic or hopeful; avoid party and Christmas songs unless nothing else fits). "
            'Return ONLY JSON list: [{"song": str, "artist": str, "why": "5-8 words"}]', effort="low"))
        names = {s["song"].lower() for s in songs}
        res = [r for r in res if str(r.get("song", "")).lower() in names]   # only songs really on today's chart
        return res[:n] or songs[:n]
    except Exception:  # noqa: BLE001
        return songs[:n]
