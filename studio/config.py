"""Settings, folders and the app's memory (what it has made and learned)."""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).absolute().parent.parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"     # finished videos
OUTBOX = ROOT / "outbox"     # ready-to-post packages for TikTok / Instagram Reels
for _d in (DATA, OUTPUT, OUTBOX):
    _d.mkdir(exist_ok=True)

SETTINGS_FILE = DATA / "settings.json"
MEMORY_FILE = DATA / "memory.json"
CLIENT_SECRET = DATA / "client_secret.json"   # YouTube OAuth file from Google Cloud
YT_TOKEN = DATA / "youtube_token.json"

DEFAULTS = {
    "ai_engine": "gemini",          # gemini (free key) | claude_code (your Claude plan) | api (paid)
    "gemini_api_key": "",
    "gemini_model": "gemini-flash-latest",
    "anthropic_api_key": "",
    "pexels_api_key": "",
    "pixabay_api_key": "",          # free stock videos (pixabay.com/api/docs)
    "youtube_api_key": "",          # optional: for YouTube trending list
    "niche": "immersive true stories told so viewers feel they are living them",
    "channel_name": "Tales Alive",
    "mode": "story",                # story (long video + clips) | short (one quick Short)
    "story_minutes": 9,
    "story_voice": "en-US-AndrewMultilingualNeural",
    "language": "en",               # "en" or "ar" (Egyptian Arabic voice)
    "region": "US",                 # trends country code, e.g. US, EG, GB
    "voice": "",                    # blank = automatic for the language
    "claude_model": "claude-opus-5-5",
    "effort": "medium",
    "youtube_privacy": "private",   # private | unlisted | public
    "auto_reply_comments": False,
    "videos_per_run": 1,
}

VOICES = {"en": "en-US-AndrewNeural", "ar": "ar-EG-ShakirNeural"}


def load_settings() -> dict:
    s = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    import os
    if os.environ.get("TALES_SECRETS"):   # cloud: keys come from GitHub's encrypted secrets, never from files
        s.update(json.loads(os.environ["TALES_SECRETS"]))
    if os.environ.get("TALES_TEST"):        # quick cloud test: 1-minute story, 1 clip, nothing uploaded or posted
        s.update(story_minutes=1, clips_per_story=1)
    return s


def save_settings(s: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")


def load_memory() -> dict:
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    return {"lessons": [], "videos": [], "replied_comment_ids": []}


def save_memory(m: dict) -> None:
    MEMORY_FILE.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")


def log_video(entry: dict) -> None:
    m = load_memory()
    entry.setdefault("created", datetime.now().isoformat(timespec="minutes"))
    m["videos"].append(entry)
    save_memory(m)
