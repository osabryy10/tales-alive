"""The 'worker's brain': picks topics, writes scripts, plans marketing, learns from comments (Claude API)."""
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import anthropic
import requests

from .config import load_memory, load_settings

LANG_NAME = {"en": "English", "ar": "Egyptian Arabic (spoken, friendly)"}


class BrainError(RuntimeError):
    pass


def _client(s):
    if not s.get("anthropic_api_key"):
        raise BrainError("Add your Claude API key in Settings first.")
    return anthropic.Anthropic(api_key=s["anthropic_api_key"])


def _system(s):
    lessons = load_memory()["lessons"][-25:]
    lesson_txt = "\n".join(f"- {l}" for l in lessons) or "- (none yet)"
    return (
        f"You are the full-time manager of the YouTube/TikTok/Reels channel '{s['channel_name']}'. "
        f"Niche: {s['niche']}. Audience language: {LANG_NAME.get(s['language'], 'English')}. "
        "You think like a top YouTube storyteller and short-form editor: strong hooks, curiosity gaps, "
        "emotion, pacing that keeps people watching, a reason to comment. Stay factual: never invent statistics, quotes or events; "
        "if a detail is uncertain, phrase it carefully. Avoid tragedies-for-clicks, medical/financial advice "
        "and anything that breaks platform rules.\n\n"
        f"Lessons learned from this channel's own audience (follow them):\n{lesson_txt}"
    )


def _ask_gemini(s, prompt: str) -> str:
    """Free: Google AI Studio key (aistudio.google.com/apikey)."""
    if not s.get("gemini_api_key"):
        raise BrainError("Add your free Gemini key in Settings first.")
    models = [s.get("gemini_model") or "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"]
    body = {"system_instruction": {"parts": [{"text": _system(s)}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    last = ""
    for attempt in range(10):  # slow / busy / rate-limited -> wait and try a backup model
        model = models[attempt % len(models)]
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": s["gemini_api_key"]}, json=body, timeout=180)
        except requests.RequestException as e:   # no answer in time / connection dropped
            last = f"Gemini did not answer ({type(e).__name__})"
            print(f"{last}, trying again...", flush=True)
            time.sleep(min(5 * (attempt + 1), 30))
            continue
        if r.status_code == 200:
            parts = r.json()["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
        last = f"Gemini error {r.status_code}: {r.text[:300]}"
        if r.status_code not in (429, 500, 503, 404):
            break
        time.sleep(min(5 * (attempt + 1), 30))
    raise BrainError(last)


def _ask_claude_code(s, prompt: str) -> str:
    """Uses your Claude subscription through the Claude Code CLI (no API credits)."""
    exe = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude.exe")
    full = _system(s) + "\n\n---\n\n" + prompt
    r = subprocess.run([exe, "-p", "--output-format", "text"], input=full, capture_output=True,
                       text=True, encoding="utf-8", timeout=600, cwd=tempfile.gettempdir())
    if r.returncode != 0:
        raise BrainError(f"Claude Code error: {(r.stderr or r.stdout)[:300]}")
    return r.stdout


def _ask(prompt: str, effort: str | None = None, max_tokens: int = 16000) -> str:
    s = load_settings()
    engine = s.get("ai_engine", "gemini")
    if engine == "gemini":
        return _ask_gemini(s, prompt)
    if engine == "claude_code":
        return _ask_claude_code(s, prompt)
    resp = _client(s).beta.messages.create(
        model=s["claude_model"],
        max_tokens=max_tokens,
        system=_system(s),
        output_config={"effort": effort or s["effort"]},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": prompt}],
    )
    if resp.stop_reason == "refusal":
        raise BrainError("Claude declined this topic. Pick another one.")
    return "".join(b.text for b in resp.content if b.type == "text")


def _json(text: str):
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise BrainError("AI reply had no JSON:\n" + text[:500])
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]")) + 1
    return json.loads(text[start:end])


def pick_topics(trends: list, n: int = 5) -> list:
    done = [v.get("topic", "") for v in load_memory()["videos"]][-40:]
    prompt = (
        f"Here are today's trends and viral facts:\n{json.dumps(trends, ensure_ascii=False)}\n\n"
        f"Topics already made (don't repeat): {done}\n\n"
        f"Pick the {n} best ideas for a 45-60 second vertical video in our niche. Prefer evergreen-curious "
        "or rising topics where we can add a surprising fact. Return ONLY a JSON list of objects: "
        '{"topic": str, "angle": str (the surprising take), "why_viral": str, "viral_score": 1-10}, best first.'
    )
    return _json(_ask(prompt, effort="low"))


def pick_story_topics(trends: list, n: int = 5) -> list:
    done = [v.get("topic", "") for v in load_memory()["videos"]][-60:]
    prompt = (
        f"Today's trends, most-read pages and 'on this day' events:\n{json.dumps(trends, ensure_ascii=False)}\n\n"
        f"Stories already told (don't repeat): {done}\n\n"
        f"Pick the {n} best TRUE stories for an immersive 8-12 minute YouTube story video: real people whose "
        "lives did NOT go as planned — loss, failure, heartbreak, betrayal, poverty, illness, rejection, being "
        "forgotten, a mistake they paid for, a sacrifice nobody saw — and what they did next (tragic endings and "
        "hard-won comebacks both work). There must be a human being at the centre the viewer can cry with, plus "
        "stakes, tension and a turning point. Use the trends as inspiration "
        "or for timing; evergreen classics are fine if nothing trending fits. Return ONLY a JSON list: "
        '[{"topic": str, "angle": "whose eyes we live it through + the hook", "why_viral": str, "viral_score": 1-10}], best first.'
    )
    return _json(_ask(prompt, effort="low"))


STYLE = (
    "CLARITY FIRST: simple everyday English a 12-year-old understands. Every sentence must move the story "
    "forward with something that HAPPENS (who did what, where, when). No vague poetic filler like 'the shadows "
    "whispered' or 'time stood still'. Say the person's name often; say the year and place whenever they change. "
    "Make the viewer LIVE it: present tense, close point of view, one or two sensory details per scene (a sound, "
    "a smell, cold hands), short punchy sentences mixed with a few longer ones. "
    "KEEP THEM WATCHING: about every 60 seconds plant an open loop the viewer needs answered ('But the letter she "
    "found that night would change everything.' / 'She had no idea that in three weeks she would lose him.'), and "
    "pay it off later. Use contrast (what she hoped vs. what happened). "
    "EMOTION: go deep into the person's fears, hopes and loneliness; the moment things fell apart; small human "
    "details (a letter, a last phone call, an empty chair, what they said to their child). Slow down on the most "
    "painful moment so the viewer feels it. Never melodramatic, always respectful. "
    "Only true facts — no invented quotes or numbers; if something is uncertain, say so in the story. "
    "NARRATOR: always a third-person documentary narrator ('Arnold boards the plane...'), NEVER speak as the real "
    "person ('I left...'), never invent their private thoughts as fact, never accuse a real person of anything "
    "that is not well documented. Fair and kind to living people."
)

FEELINGS = "grief|regret|hope|loneliness|betrayal|love|fear"


def write_story(topic: str, angle: str = "", minutes: int = 9) -> dict:
    """Outline first, then each chapter on its own, so long stories really reach the target length."""
    s = load_settings()
    lang = LANG_NAME.get(s["language"])
    n_ch = max(3, min(8, round(minutes / 1.8)))
    per_ch = int(minutes * 140 / n_ch)
    outline = _json(_ask(
        f"Plan an immersive {minutes}-minute YouTube story video about: {topic}\nPoint of view / hook: {angle}\n"
        f"Language: {lang}. Plan exactly {n_ch} chapters. The video OPENS with a 15-20 second cold-open hook: the "
        "single most shocking or heartbreaking moment of the story told in 2-3 short sentences, then one line "
        "that makes the viewer need the rest (a question or a promise), then 'To understand how, we have to go back "
        "to <year>.' Chapter 1 then introduces clearly WHO the person is, WHERE and WHEN, and what they want most. "
        "The story builds; every chapter ends on a cliffhanger; one chapter is the emotional low point told slowly; "
        "the last one lands the ending and one reflective line. Only true facts.\nReturn ONLY JSON:\n"
        '{"title": "curiosity-driven YouTube title under 70 chars (no hashtags)",'
        ' "thumbnail_text": "2-4 huge words for the thumbnail",'
        ' "photo_topic": "2-4 words naming the main real subject, for finding archive photos",'
        ' "era": "time and place for picture style, e.g. Paris 1890s",'
        ' "cast": [{"name": "how the story names them", "look": "ONE fixed appearance used in every picture: '
        'age, face, hair colour and style, build, typical clothes of the era (true to real photos if they exist)"}],'
        ' "hook": "the cold-open narration (2-4 sentences, ends with the go-back line)",'
        ' "hook_question": "6-9 words shown big on screen during the hook",'
        f' "chapters": [{{"title": "chapter title", "feeling": "{FEELINGS}", '
        '"beats": "what happens in this chapter, 3-5 sentences of facts"}],'
        ' "description": "3-4 line YouTube description with a hook and call to subscribe",'
        ' "tags": ["15 tags"], "hashtags": ["3-5 hashtags with #"],'
        ' "pinned_comment": "a question that makes viewers share their opinion"}'))
    written = ""
    for i, ch in enumerate(outline["chapters"]):
        part = _json(_ask(
            f"We are writing the immersive story video '{outline['title']}' about {topic} ({angle}).\n"
            f"Full chapter plan: {json.dumps(outline['chapters'], ensure_ascii=False)}\n"
            f"Story so far (end): ...{written[-1500:]}\n\n"
            f"Now write chapter {i + 1}: '{ch['title']}' — {ch['beats']}\n"
            f"Language: {lang}. Write AT LEAST {per_ch} words of narration. {STYLE} "
            f"{'End on a cliffhanger.' if i < len(outline['chapters']) - 1 else 'Land the ending with one reflective line.'}\n"
            "Split it into SHORT scenes of 1-2 sentences each (a new picture every 5-8 seconds keeps viewers watching). "
            "For every scene give:\n"
            "- 'visual': what the viewer must SEE so they understand what is happening right now — the actual "
            "person/people, what they are doing, where, with era-correct clothes and objects (e.g. 'young widow in "
            f"black 1890s dress unpacking crates of paintings in a small Paris apartment'). Era: {outline.get('era', '')}. "
            "Never a vague mood like 'candle flame' or 'rain on window' unless that object is in the story. "
            "Write it like a SHOT IN A MOVIE, not a portrait: people are DOING something (walking, arguing, "
            "reading a letter, hugging, packing a suitcase) and do NOT look at the camera; vary the shot "
            "(wide establishing shot of the place, medium shot of the action, close-up of hands or an object, "
            "over-the-shoulder). Never describe flags, uniforms with insignia, symbols or logos.\n"
            "- 'photo': 2-5 words to find a REAL archive photo on Wikimedia Commons of the actual person, place, "
            "building, object or event (proper names, e.g. 'Jo van Gogh-Bonger', 'Auvers-sur-Oise church').\n"
            "- 'label': ONLY when a new person, place or year appears, a short on-screen label like "
            "'Jo van Gogh-Bonger, 28' or 'Paris, 1891'; otherwise empty string.\n"
            'Return ONLY JSON: {"scenes": [{"line": "narration text", "visual": "...", "photo": "...", "label": ""}]}'))
        ch["scenes"] = part["scenes"]
        for sc in ch["scenes"]:
            sc.setdefault("footage", sc.get("visual", ""))
            sc["feeling"] = ch.get("feeling", "grief")
        written += " " + " ".join(sc["line"] for sc in ch["scenes"])
    story = outline
    if story.get("hook"):   # the cold open becomes the first chapter-less scene(s), shown with the hook question
        first = story["chapters"][0]["scenes"][0] if story["chapters"] and story["chapters"][0]["scenes"] else {}
        story["chapters"][0]["scenes"].insert(0, {
            "line": story["hook"], "visual": first.get("visual", story.get("photo_topic", "")),
            "photo": story.get("photo_topic", ""), "label": "", "footage": story.get("photo_topic", ""),
            "feeling": "fear", "is_hook": True})
    story["scenes"] = [sc for ch in story["chapters"] for sc in ch["scenes"]]
    story["narration"] = " ".join(sc["line"] for sc in story["scenes"])
    return story


def _write_story_one_shot(topic: str, angle: str = "", minutes: int = 9) -> dict:
    s = load_settings()
    words = minutes * 140
    prompt = (
        f"Write an immersive YouTube story video about: {topic}\nPoint of view / hook: {angle}\n"
        f"Narration language: {LANG_NAME.get(s['language'])}. About {words} spoken words ({minutes} minutes).\n"
        "Make the viewer LIVE it: open in the middle of the most intense moment, then rewind; present tense; "
        "sensory details (what you hear, smell, feel); short punchy sentences mixed with slower ones; real names, "
        "places and dates; a cliffhanger at the end of every chapter; a powerful ending and one reflective line. "
        "Only true facts — no invented quotes or numbers; if something is uncertain, say so in the story.\n"
        "Split into 4-6 chapters. Each chapter has scenes of 2-4 sentences, each with stock-footage search words "
        "that show the MOOD (e.g. 'stormy sea night', 'empty hospital corridor', 'old newspaper close up').\n"
        "Return ONLY JSON:\n"
        '{"title": "curiosity-driven YouTube title under 70 chars (no hashtags)",'
        ' "thumbnail_text": "2-4 huge words for the thumbnail",'
        ' "chapters": [{"title": "chapter title", "scenes": [{"line": "narration text", "footage": "2-4 English search words"}]}],'
        ' "description": "3-4 line YouTube description with a hook and call to subscribe",'
        ' "tags": ["15 tags"], "hashtags": ["3-5 hashtags with #"],'
        ' "pinned_comment": "a question that makes viewers share their opinion"}'
    )
    story = _json(_ask(prompt, max_tokens=32000))
    story["scenes"] = [sc for ch in story["chapters"] for sc in ch["scenes"]]
    story["narration"] = " ".join(sc["line"] for sc in story["scenes"])
    return story


def write_video(topic: str, angle: str = "") -> dict:
    s = load_settings()
    prompt = (
        f"Write a vertical short video about: {topic}\nAngle: {angle}\n"
        f"Narration language: {LANG_NAME.get(s['language'])}. Length 120-150 spoken words (about 50 seconds).\n"
        "Structure: hook in the first sentence (no greeting), 3-4 fast beats each with a fact, a twist/payoff, "
        "end with a question that invites comments.\n"
        "Return ONLY JSON:\n"
        '{"title": "YouTube Shorts title under 70 chars, ends with #shorts",'
        ' "narration": "the full spoken script",'
        ' "scenes": [{"line": "part of narration", "footage": "2-4 English words to search stock video"}] (5-8 scenes, covering the whole narration in order),'
        ' "description": "YouTube description, 2-3 lines + call to action",'
        ' "tags": ["10-15 tags"], "hashtags": ["5-8 hashtags with #"],'
        ' "tiktok_caption": "short caption with hashtags", "reels_caption": "short caption with hashtags",'
        ' "pinned_comment": "a comment to pin that sparks replies"}'
    )
    return _json(_ask(prompt))


def marketing_plan(video: dict) -> str:
    prompt = (
        f"Here is a video we are about to publish:\n{json.dumps(video, ensure_ascii=False)}\n\n"
        "Write a practical go-viral plan in Markdown (short, checklist style):\n"
        "1. Best posting times this week for YouTube Shorts, TikTok and Instagram Reels (state the timezone, "
        "Cairo time, and why).\n2. 3 alternative hooks to A/B test (first 2 seconds).\n"
        "3. Platform-specific tweaks (caption, sound, on-screen text, cover frame).\n"
        "4. First-hour engagement plan (pinned comment, replies, story/community post).\n"
        "5. 3 follow-up video ideas that build a series from this one.\n6. What metric to check after 24h and what to change."
    )
    return _ask(prompt, effort="low")


def learn_from_comments(videos_with_comments: list) -> dict:
    """videos_with_comments: [{title, views, likes, comments:[{id, author, text}]}]"""
    prompt = (
        "Here are our recent videos with stats and audience comments:\n"
        f"{json.dumps(videos_with_comments, ensure_ascii=False)[:60000]}\n\n"
        "Act as the channel manager. Return ONLY JSON:\n"
        '{"lessons": ["3-6 short concrete rules for future videos, learned from what performed and what viewers said"],'
        ' "video_requests": ["topics viewers asked for"],'
        ' "replies": [{"comment_id": str, "reply": "short, warm, human reply (same language as the comment)"}] '
        "(reply only to comments worth answering; skip spam and hate),"
        ' "summary": "2-3 sentence report for the channel owner"}'
    )
    return _json(_ask(prompt))


def pick_highlights(segments: list, n: int = 3) -> list:
    """segments: [{start, end, text}] from a transcript. Returns clips for Shorts/Reels/TikTok."""
    prompt = (
        f"Transcript segments of a long video (seconds):\n{json.dumps(segments, ensure_ascii=False)[:80000]}\n\n"
        f"Choose the {n} most EMOTIONAL, heart-breaking self-contained moments for TikTok/Reels/Shorts edits, each "
        "25-58 seconds: the moment things went wrong in this person's life, a loss, a goodbye, a failure, a "
        "sacrifice, the lowest point — moments that make people feel something and want to know how it ends. "
        "Start on a line that grabs the heart, end on an unresolved feeling that sends them to the full video. "
        "start/end must be segment boundaries. Return ONLY JSON list: "
        '[{"start": float, "end": float, "hook": "3-6 word on-screen hook", '
        '"emotion": "one word: grief|regret|hope|loneliness|betrayal|love|fear", '
        '"title": "clip title under 70 chars #shorts", '
        '"caption": "short emotional caption (1-2 lines) + 4-6 hashtags incl. #storytime #truestory + '
        '\'full story on our YouTube\'"}]'
    )
    return _json(_ask(prompt))
