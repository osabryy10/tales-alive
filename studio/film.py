"""The weekly film: a true story told with real Veo scenes (like the Buffett and Salah films).
Monday-to-Sunday loop, all in the cloud: plan the story and its scenes -> the scenes arrive from the phone
(5 free Veo clips a day) -> voice, music, edit, Shorts, upload -> plan the next one."""
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

from . import brain, editor
from .config import DATA, OUTPUT, load_memory, load_settings

PLAN = DATA / "film.json"
SHOTS = 35            # 5 free clips a day x 7 days
PER_DAY = 5
ENOUGH = 0.7          # share of scenes that must be in before the film is made
FPS = 24
UA = {"User-Agent": "TalesAliveStudio/1.0 (personal storytelling video tool)"}


# ---------------- the clip box ----------------
def _box(method: str, path: str, data: bytes | None = None):
    s = load_settings()
    for i in range(4):
        try:
            r = requests.request(method, f"{s['film_box']}/{path}", data=data, timeout=120,
                                 headers={"Authorization": f"Bearer {s['film_key']}"})
            if r.status_code < 500:
                r.raise_for_status()
                return r
        except requests.ConnectionError:
            pass
        except requests.Timeout:
            pass
        time.sleep(5 * (i + 1))
    raise RuntimeError("The clip box is not answering")


def load_plan() -> dict | None:
    return json.loads(PLAN.read_text(encoding="utf-8")) if PLAN.exists() else None


def arrived(plan: dict) -> dict:
    """{scene number: True if a clip came, False if it was skipped (blocked by Google)}"""
    return {c["n"]: not c["skip"] for c in _box("GET", plan["id"]).json() if c["n"] < 800}


def keep_photos(plan: dict, progress=print) -> int:
    """Puts the film's real photos in the clip box (numbers 800+). Wikipedia often tells cloud computers to slow down,
    so this runs every evening and simply continues where it stopped. Returns how many are still missing."""
    have = {c["n"] for c in _box("GET", plan["id"]).json()}
    todo = [p for p in _photos(plan) if p["n"] not in have]
    for k, p in enumerate(todo):
        try:
            data = _web(p["url"]).content
            from io import BytesIO
            from PIL import Image
            b = BytesIO()
            editor._fit_photo(Image.open(BytesIO(data)).convert("RGB"), 1920, 1080).save(b, "JPEG", quality=93)
            _box("PUT", f"{plan['id']}/{p['n']}", b.getvalue())
            time.sleep(3)
        except Exception as e:  # noqa: BLE001
            progress(f"{len(todo) - k} photos will be fetched tomorrow: {e}")
            return len(todo) - k
    return 0


def _photos(plan: dict) -> list:
    return [x["photo"] for x in plan["scenes"] if x["kind"] == "photo"] + plan.get("spare", [])


def number_photos(plan: dict) -> dict:
    for i, p in enumerate(_photos(plan)):
        p["n"] = 800 + i
    return plan


# ---------------- facts and real photos ----------------
def _web(url: str, params: dict | None = None):
    """Wikipedia, patiently: tries again when the connection drops or it is busy."""
    why = ""
    for i in range(10):
        wait = 8 * (i + 1)
        try:
            r = requests.get(url, headers=UA, params=params, timeout=60)
            if r.ok:
                return r
            why = f"error {r.status_code}"
            if r.headers.get("retry-after", "").isdigit():   # it says how long to wait
                wait = max(wait, int(r.headers["retry-after"]) + 2)
        except requests.RequestException as e:
            why = type(e).__name__
        time.sleep(min(wait, 60))
    raise RuntimeError(f"Wikipedia is not answering ({why})")


def wikipedia(title: str) -> dict:
    api = "https://en.wikipedia.org/w/api.php"
    q = _web(api, dict(action="query", list="search", srsearch=title, srlimit=1,
                                                              format="json")).json()["query"]["search"]
    if not q:
        return {"title": title, "text": "", "photos": []}
    title = q[0]["title"]
    pg = next(iter(_web(api, dict(
        action="query", titles=title, prop="extracts", explaintext=1, format="json")).json()["query"]["pages"].values()))
    time.sleep(1)
    res = _web(api, dict(
        action="query", titles=title, generator="images", gimlimit=100, prop="imageinfo", format="json",
        iiprop="url|size|extmetadata", iiurlwidth=1920,
        iiextmetadatafilter="Artist|LicenseShortName|ImageDescription")).json().get("query", {}).get("pages", {})
    time.sleep(1)
    res.update(_web("https://commons.wikimedia.org/w/api.php", dict(   # plus everything filed under the person's name
        action="query", generator="categorymembers", gcmtitle=f"Category:{title}", gcmtype="file", gcmlimit=100,
        prop="imageinfo", format="json", iiprop="url|size|extmetadata", iiurlwidth=1920,
        iiextmetadatafilter="Artist|LicenseShortName|ImageDescription")).json().get("query", {}).get("pages", {}))
    strip = lambda h: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", h or "")).strip()
    photos = []
    for p in res.values():
        i = (p.get("imageinfo") or [{}])[0]
        m = i.get("extmetadata", {})
        lic = m.get("LicenseShortName", {}).get("value", "")
        if (not re.search(r"\.(jpe?g|png)$", p["title"], re.I) or min(i.get("width", 0), i.get("height", 0)) < 500
                or not re.match(r"(CC0|CC BY(-SA)? |Public domain)", lic)):   # free licences only, with credit
            continue
        photos.append({"file": p["title"][5:], "url": i.get("thumburl") or i["url"], "license": lic,
                       "by": strip(m.get("Artist", {}).get("value"))[:60] or "Unknown",
                       "about": strip(m.get("ImageDescription", {}).get("value"))[:160]})
    photos = list({p["file"]: p for p in photos}.values())[:60]
    return {"title": title, "text": pg.get("extract", "")[:60000], "photos": photos}


def choose_person(progress=print) -> tuple[dict, str]:
    """A real person whose life is well documented and who has real free photos."""
    from .trends import all_trends
    trends, _ = all_trends(load_settings())
    mem = load_memory()
    done = [v.get("topic", "") for v in mem["videos"]][-60:]
    ideas = brain._json(brain._ask(
        f"Trends and 'on this day':\n{json.dumps(trends, ensure_ascii=False)[:30000]}\n"
        f"Viewers asked for: {mem.get('viewer_requests', [])[-10:]}\nLessons: {mem.get('lessons', [])[-10:]}\n"
        f"Already told: {done}\n\nPick 6 REAL people who changed something, for an emotional 5-minute film: poverty, "
        "rejection, loss or failure first, then what they did with it. World-famous names work best. Each needs a long "
        "Wikipedia article and an uplifting or deeply moving arc that is well documented. No politicians in office, "
        "criminals, or stories that depend on accusations against living people. Return ONLY JSON, best first: "
        '[{"person": "exact English Wikipedia article title", "angle": "the emotional heart of the film"}]', effort="low"))
    for i in ideas:
        w = wikipedia(i["person"])
        progress(f"Considering {w['title']}: {len(w['photos'])} real photos")
        if len(w["text"]) > 6000 and len(w["photos"]) >= 3:
            return w, i["angle"]
        time.sleep(2)
    raise RuntimeError("No well documented person found")


# ---------------- story + scenes ----------------
def _fact_check(source: str, sc: list, progress) -> list:
    """Every factual line must come with a word-for-word quote from the source, and the code looks the quote up.
    Lines without real proof are rewritten. Returns what was changed."""
    flat = lambda t: re.sub(r"\W+", " ", t).lower().strip()
    src = flat(source)
    todo = [i for i, x in enumerate(sc) if not x.get("proof")]
    if not todo:
        return []
    found = brain._json(brain._ask(
        f"SOURCE:\n{source}\n\nThe whole narration, for context:\n"
        + "\n".join(f"{i}: {x['line']}" for i, x in enumerate(sc))
        + "\n\nCheck ONLY these lines (number: line | what the viewer sees):\n"
        + "\n".join(f"{i}: {sc[i]['line']} | {(sc[i].get('prompt') or 'real photo')[:220]}" for i in todo) +
        "\n\nYou are a very strict fact checker protecting a living person's reputation and the channel's honesty. For "
        "EVERY line listed answer with one entry:\n"
        "- 'quote': 5-25 words copied EXACTLY from the SOURCE that prove the WHOLE line. Only a line that states no fact "
        "at all about a person or event (a general reflection, a question) may use the quote 'REFLECTION', at most 4 lines.\n"
        "- 'ok': false if any part is exaggerated (always, never, every, completely, only, nobody, months), invented, "
        "or a private feeling the SOURCE does not report.\n"
        "- 'corrected': when ok is false, a NEW sentence of 7-18 words that the quote fully proves, same place in the "
        "story, warm, simple, present tense, fitting what the viewer sees; otherwise ''.\n"
        'Return ONLY JSON: [{"n": 0, "quote": "", "ok": true, "corrected": ""}]'))
    out = []
    for f in found:
        n, quote, new = int(f["n"]), f.get("quote") or "", (f.get("corrected") or "").strip()
        if n not in todo:
            continue
        real = quote.strip().upper() == "REFLECTION" or (len(flat(quote).split()) >= 4 and flat(quote) in src)
        if f.get("ok") and real:
            sc[n]["proof"] = quote
        elif new and new != sc[n]["line"]:
            out.append({"n": n, "was": sc[n]["line"], "now": new})
            progress(f"Rewrote line {n}: {sc[n]['line']}  ->  {new}")
            sc[n]["line"] = new
    return out


def _make_it_moving(source: str, sc: list, progress):
    """Proven lines can sound like a report: rewrite them as a story, prove them again, keep the old line if that fails."""
    progress("Making the narration moving...")
    old = [(x["line"], x.get("proof")) for x in sc]
    try:
        new = brain._json(brain._ask(
            "Rewrite this narration so a stranger would cry, like the narrator of a great film. Simple words a 12-year-old "
            "knows. Very short sentences with rhythm and pauses. Concrete, human, no report language (no 'opportunities', "
            "'performances', 'contribute', 'remarkable'). Each line leads into the next like one voice telling one story. "
            "Use ONLY facts in that line's proof or in the SOURCE; add nothing. 7-18 words per line, present tense.\n"
            "Example: 'During his early days he sometimes struggles to score and deals with disappointment.' -> 'But the "
            "goals do not come. After matches, in the dressing room, he is sometimes in tears.'\n"
            f"SOURCE:\n{source}\n\nLINES:\n"
            + "\n".join(f"{i}: {x['line']} | proof: {x.get('proof')} | on screen: {(x.get('prompt') or 'real photo')[:160]}"
                        for i, x in enumerate(sc)) + '\nReturn ONLY JSON for every line: [{"n": 0, "line": ""}]'))
        for f in new:
            if 0 <= int(f["n"]) < len(sc) and 4 <= len(f["line"].split()) <= 24:
                sc[int(f["n"])].update(line=f["line"].strip(), proof=None)
        for _ in range(2):
            _fact_check(source, sc, progress)
    except Exception as e:  # noqa: BLE001
        progress(f"Keeping the plain lines: {e}")
    for x, (line, proof) in zip(sc, old):
        if not x.get("proof"):
            x.update(line=line, proof=proof)


def write_plan(wiki: dict, angle: str, ready: list = (), progress=print) -> dict:
    """ready: scenes that already have a clip: [{"id": "a", "shows": "..."}]"""
    n_photo = min(6, len(wiki["photos"]))
    progress(f"Writing the film about {wiki['title']}...")
    ask = (
        f"SOURCE (Wikipedia, the ONLY source of facts):\n{wiki['text']}\n\n"
        f"REAL PHOTOS we may use: {json.dumps([{k: p[k] for k in ('file', 'about')} for p in wiki['photos']], ensure_ascii=False)}\n\n"
        f"Write a 5-minute emotional documentary film about {wiki['title']}. Heart of it: {angle}\n{brain.STYLE}\n"
        "Every fact, number, age and date must be in the SOURCE. Never describe a private moment as fact.\n"
        "STRUCTURE: scene 1-2 are a cold open (the lowest or most gripping true moment, then why we must go back). Then "
        "4 chapters: the dream, the price, the lowest point (slow), the rise; end with one reflective line that "
        "makes people cry.\n"
        "This is a HUMAN story, not a career summary: what it cost, who was left behind, the waiting, the shame, the "
        "small kindnesses, the getting up again. No lists of results, transfers, fees or statistics: at most 4 numbers "
        "in the whole film, and at most 6 scenes of the hero at work (for an athlete: on the pitch). Chapter 3 must "
        "hold only setbacks. Say the name at most once every four lines, otherwise 'he' or the surname.\n"
        f"EXACTLY {SHOTS + n_photo} scenes: {SHOTS} of kind 'clip' and {n_photo} of kind 'photo'. Each 'line' is 7 to 18 "
        "spoken words, one picture per line; short lines leave silence for the scene to breathe.\n"
        "- kind 'photo': shows a real photo: 'photo' = exact file name from the list, each used once; choose ones where "
        "the line is about that person, place or moment. The film's last scene is the best photo of the person.\n"
        "- kind 'clip': 'prompt' is one 8-second movie shot for an AI video model, 45-75 words. It knows nothing about "
        "the film, so each prompt stands alone: place, year, light, who, and a visible ACTION that changes during the "
        "shot, with strong readable emotion on the faces of the people around the hero (tears, a forced smile, hands "
        "that stop and tremble). Vary wide, medium and extreme close-up shots, day and night, rain and dust. "
        "Repeat a person's look word for word every time they appear (age, hair, exact clothes; keep the same clothes "
        "within one part of the story).\n"
        "  HARD RULES for prompts: never write the real person's name or any famous name, team, brand, or title; the "
        "hero is ONLY seen from behind, in silhouette, or as hands and feet, never the face; no OTHER real or recognisable "
        "person may appear either (no real coach, rival, politician or relative by role in a public event): the people "
        "we see are anonymous villagers, parents, children, fans, passengers, workers; no flags, logos, "
        "numbers on shirts, signs or written text; no blood, weapons or violence; sports objects and places must be "
        "named exactly (e.g. 'football boots with studs', 'football goal with a white net').\n"
        "- 'label': place and year when they change, else ''. 'chapter': chapter title on the first scene of each "
        f"chapter, else ''. 'feeling': {brain.FEELINGS}.\n")
    if ready:
        ask += ("These clips are ALREADY FILMED. Use each exactly once at the right moment: kind 'clip', 'ready' = its id, "
                "prompt = its description, and match the hero's clothes in the neighbouring scenes: "
                + json.dumps(list(ready), ensure_ascii=False) + "\n")
    ask += ('Return ONLY JSON: {"title": "curiosity-driven YouTube title under 70 chars", "thumbnail_text": "2-4 words", '
            '"hook_question": "6-9 words on screen in the cold open", "description": "3-4 lines", "tags": ["15 tags"], '
            '"hashtags": ["3-5"], "pinned_comment": "question for viewers", "scenes": [{"kind": "clip", "line": "", '
            '"prompt": "", "photo": "", "ready": "", "label": "", "chapter": "", "feeling": ""}]}')
    files = {p["file"]: p for p in wiki["photos"]}
    for go in range(4):
        story = brain._json(brain._ask(ask, max_tokens=32000))
        sc = story["scenes"]
        clips = [x for x in sc if x["kind"] == "clip"]
        bad = [x["photo"] for x in sc if x["kind"] == "photo" and x.get("photo") not in files]
        got = sorted(x["ready"] for x in clips if x.get("ready"))
        if SHOTS - 5 <= len(clips) <= SHOTS + 3 and not bad and got == sorted(r["id"] for r in ready) \
                and all(len(x.get("prompt", "")) > 80 or x.get("ready") for x in clips):
            break
        progress(f"Plan not right yet ({len(clips)} clips, {len(bad)} wrong photos, ready {got}), writing it again...")
    else:
        raise RuntimeError("The film plan did not come out right after 4 tries")

    fixes = []
    for check in range(5):   # check, rewrite, and check the rewritten lines again
        progress(f"Checking every line against the source (round {check + 1})...")
        new = _fact_check(wiki["text"], sc, progress)
        fixes += new
        if all(x.get("proof") for x in sc):
            break
    progress(f"{sum(bool(x.get('proof')) for x in sc)} of {len(sc)} lines proven")
    if sum(not x.get("proof") for x in sc) > 3:
        raise RuntimeError("Too many lines could not be proven, the film will be planned again")
    _make_it_moving(wiki["text"], sc, progress)
    n = 0
    name = re.compile("|".join(re.escape(w) for w in wiki["title"].split() if len(w) > 3) or "$^", re.I)
    for x in sc:
        if x["kind"] == "photo":
            x["photo"] = files[x["photo"]]
        else:
            n += 1
            x["n"] = n
            x["prompt"] = name.sub("the hero", x.get("prompt", ""))
    now = datetime.now()
    story.update(id=f"{now:%Y%m%d}-" + re.sub(r"\W+", "-", wiki["title"].lower()).strip("-")[:30], person=wiki["title"],
                 spare=[p for p in wiki["photos"] if p["file"] not in {x["photo"]["file"] for x in sc if x["kind"] == "photo"}][:12],
                 made=now.isoformat(timespec="minutes"), due=(now + timedelta(days=7)).date().isoformat(), fixes=fixes)
    return number_photos(story)


def new_film(progress=print) -> dict:
    wiki, angle = choose_person(progress)
    plan = write_plan(wiki, angle, progress=progress)
    PLAN.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    return plan


def flow_text(shots: list) -> str:
    """What the phone copies into Google Flow: five scenes in one message."""
    return (f"Make {len(shots)} separate 8-second 16:9 Veo 3.1 Lite videos (one video each, natural sound only, no music, "
            "no speech, no subtitles, no on-screen text, no logos, cinematic prestige drama, 35mm film look, natural light, "
            "realistic people, steady camera). Use only the details given. "
            + " ".join(f"VIDEO {x['n']}: {x['prompt']}" for x in shots))


# ---------------- the edit ----------------
def _get_photo(plan: dict, p: dict, out: Path) -> Path | None:
    try:
        out.write_bytes(_box("GET", f"{plan['id']}/{p['n']}").content)
        return out
    except Exception:  # noqa: BLE001  (this photo never arrived)
        return None


def build_film(plan: dict, settings: dict, progress=print, only: int = 0) -> tuple[Path, list]:
    """Returns (folder, word timings) like editor.build_story, so Shorts are cut the same way."""
    from .media import group_words, voiceover
    from .music import make_score
    scenes = [dict(x) for x in plan["scenes"]]
    if only:
        scenes = scenes[:only]
    keep_photos(plan, progress)
    have = arrived(plan)
    folder = OUTPUT / editor._slug(plan["title"])
    folder.mkdir(parents=True, exist_ok=True)
    progress("Recording the narrator...")
    # every line is recorded on its own, so a scene can play out (its real sound, no words) before the next line
    words, starts, t = [], [], 0.0
    for i, x in enumerate(scenes):
        for go in range(4):
            try:
                ws = voiceover(x["line"], settings["language"], folder / f"line_{i}.mp3", settings.get("story_voice", ""), rate="-8%")
                break
            except Exception:  # noqa: BLE001  (the free voice service is sometimes busy)
                if go == 3:
                    raise
                time.sleep(10 * (go + 1))
        lead = 0.5
        stay = 7.6 if x["kind"] == "clip" and have.get(x["n"]) else 4.5
        d = round(max(editor._duration(folder / f"line_{i}.mp3") + lead + 0.4, stay) * FPS) / FPS
        if i == len(scenes) - 1:
            d += 3
        editor._run(["-i", f"line_{i}.mp3", "-af", f"aresample=48000,adelay={int(lead * 1000)}:all=1,apad", "-t", f"{d:.4f}",
                     "-ac", "1", f"line_{i}.wav"], folder)
        ws = _punctuate(x["line"], ws)
        words += [{**q, "start": q["start"] + t + lead, "end": q["end"] + t + lead} for q in ws]
        starts.append(t)
        t += d
    (folder / "lines.txt").write_text("".join(f"file 'line_{i}.wav'\n" for i in range(len(scenes))), encoding="utf-8")
    editor._run(["-f", "concat", "-safe", "0", "-i", "lines.txt", "-c:a", "pcm_s16le", "voice.wav"], folder)
    total = t
    starts.append(total)

    # bring the scenes; a missing one shows a real photo, or lets the shot before it run on
    spare = plan.get("spare") or [x["photo"] for x in plan["scenes"] if x["kind"] == "photo"]
    for i, x in enumerate(scenes):
        progress(f"Getting scene {i + 1}/{len(scenes)}")
        x["start"], x["end"] = starts[i], starts[i + 1]
        if x["kind"] == "clip" and have.get(x["n"]):
            f = folder / f"clip_{x['n']}.mp4"
            f.write_bytes(_box("GET", f"{plan['id']}/{x['n']}").content)
            x["file"] = f.name
        elif x["kind"] == "photo" and _get_photo(plan, x["photo"], folder / f"img_{i}.jpg"):
            x["file"] = f"img_{i}.jpg"
    shots = []
    for i, x in enumerate(scenes):
        if x.get("file"):
            shots.append({"file": x["file"], "photo": x.get("photo"), "a": x["start"], "b": x["end"]})
        elif shots and shots[-1]["file"].startswith("clip") and x["end"] - x["start"] < 3:
            shots[-1]["b"] = x["end"]
        elif spare and _get_photo(plan, p := spare[i % len(spare)], folder / f"img_{i}.jpg"):
            shots.append({"file": f"img_{i}.jpg", "photo": p, "a": x["start"], "b": x["end"]})
        elif shots:
            shots[-1]["b"] = x["end"]
    if not shots:
        raise RuntimeError("No scenes have arrived yet")
    shots[0]["a"] = 0.0

    look = "scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1"
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
    for k, sh in enumerate(shots):
        progress(f"Editing shot {k + 1}/{len(shots)}")
        nf = round(sh["b"] * FPS) - round(sh["a"] * FPS)
        d = nf / FPS
        out = f"seg_{k:03d}.mkv"
        if sh["file"].startswith("clip"):
            src = editor._duration(folder / sh["file"])
            slow = max(1.0, min(d / max(src - 0.1, 1), 1.6))       # a long line gently slows the shot down
            silent = not editor._probe(str(folder / sh["file"]), "width") or not _has_sound(folder / sh["file"])
            a_in = "anullsrc=r=48000:cl=stereo" if silent else f"[0:a]aresample=48000,aformat=channel_layouts=stereo,atempo={1 / slow:.4f}"
            fc = (f"[0:v]{look},unsharp=5:5:0.4,setpts={slow:.4f}*(PTS-STARTPTS),fps={FPS},"
                  f"tpad=stop_mode=clone:stop_duration=30,format=yuv420p[v];"
                  f"{a_in},apad,afade=t=in:d=0.25,afade=t=out:st={max(d - 0.35, 0):.2f}:d=0.35[a]")
        else:
            z = f"1+0.07*on/{nf}" if k % 2 else f"1.07-0.07*on/{nf}"
            fc = (f"[0:v]scale=7680:4320,zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={nf}:s=1920x1080:"
                  f"fps={FPS},setsar=1,format=yuv420p,fade=t=in:d=0.4[v];anullsrc=r=48000:cl=stereo[a]")
        editor._run(["-i", sh["file"], "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-frames:v", str(nf),
                     "-t", f"{d:.4f}", *enc, out], folder)
    (folder / "scenes.txt").write_text("".join(f"file 'seg_{k:03d}.mkv'\n" for k in range(len(shots))), encoding="utf-8")

    progress("Composing the music and finishing the film...")
    chapters, segs = [], []
    for x in scenes:
        if x.get("chapter") or not chapters:
            chapters.append({"title": x.get("chapter") or "The moment", "feeling": x.get("feeling") or "hope",
                             "start": x["start"], "scenes": []})
        chapters[-1]["scenes"].append(x)
    for c, nxt in zip(chapters, [c["start"] for c in chapters[1:]] + [total]):
        segs.append((max(nxt - c["start"], 1.0), c["feeling"]))
    make_score(folder / "score.m4a", segs, seed=len(plan["title"]))
    editor._run(["-f", "concat", "-safe", "0", "-i", "scenes.txt", "-i", "voice.wav", "-i", "score.m4a", "-filter_complex",
                 f"[0:a]volume=0.4[n];[1:a]aresample=48000,apad,volume=1.2[v];[2:a]aresample=48000,volume=0.4[m];"
                 f"[v][n][m]amix=inputs=3:duration=longest:normalize=0,atrim=0:{total:.3f},"
                 f"afade=t=out:st={total - 2:.2f}:d=2,alimiter=limit=0.95[a]",
                 "-map", "0:v", "-map", "[a]", "-t", f"{total:.3f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                 "clean.mp4"], folder)
    labels, num = [], 0
    for x in scenes:
        if x.get("chapter"):
            num += 1
            labels.append((x["start"], min(x["start"] + 3.5, x["end"]), f"CHAPTER {num}|{x['chapter']}", "chapter"))
        elif x.get("label"):
            labels.append((x["start"] + 0.3, min(x["start"] + 4.3, x["end"]), x["label"]))
    first = next((x["start"] for x in scenes if x.get("chapter")), 6.0)
    editor.write_ass(folder / "subs.ass", group_words(words, per=7), settings["language"], plan.get("hook_question", ""),
                     min(max(first, 4.0), 5.0), story=True, labels=labels)
    # honest small print on every shot: what is AI, what is a real photo and who took it
    ass = [l for l in (folder / "subs.ass").read_text(encoding="utf-8-sig").splitlines() if not l.startswith("Dialogue: 4")]
    for sh in shots:
        t = f"Real photo: {sh['photo']['by']} / {sh['photo']['license']}" if sh.get("photo") else "AI-generated dramatisation"
        ass.append(f"Dialogue: 4,{editor._t(sh['a'])},{editor._t(sh['b'])},AI,{editor._clean(t)}")
    (folder / "subs.ass").write_text("\n".join(ass), encoding="utf-8-sig")
    editor._run(["-i", "clean.mp4", "-vf", "ass=subs.ass", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-c:a", "copy",
                 "-movflags", "+faststart", "video.mp4"], folder)

    credits = sorted({f"{sh['photo']['file']} by {sh['photo']['by']} ({sh['photo']['license']})" for sh in shots if sh.get("photo")})
    meta = {k: plan[k] for k in ("title", "description", "tags", "hashtags", "pinned_comment", "thumbnail_text", "person") if k in plan}
    meta["chapters"] = [{"title": c["title"]} for c in chapters]
    meta["photo_credits"] = credits
    meta["description"] = (meta.get("description", "") + "\n\nChapters:\n"
                           + "\n".join(f"{editor._mmss(c['start'])} {c['title']}" for c in chapters)
                           + "\n\nAI-generated dramatisation with real photos. Facts: Wikipedia."
                           + ("\nPhotos (Wikimedia Commons, cropped): " + "; ".join(credits) if credits else ""))
    (folder / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "words.json").write_text(json.dumps(words), encoding="utf-8")
    for pat in ("seg_*.mkv", "clip_*.mp4", "img_*.jpg", "score.m4a", "scenes.txt", "line_*", "lines.txt", "voice.wav"):
        for f in folder.glob(pat):
            f.unlink(missing_ok=True)
    return folder, words


def _punctuate(line: str, ws: list) -> list:
    """The voice service returns bare words; put the commas and full stops of the written line back on them."""
    flat = lambda t: re.sub(r"\W+", "", t).lower()
    tokens, k = line.split(), 0
    for w in ws:
        for j in range(k, min(k + 4, len(tokens))):
            if flat(tokens[j]).endswith(flat(w["word"])) and flat(w["word"]):
                w["word"], k = (tokens[j] if flat(tokens[j]) == flat(w["word"]) else w["word"] + tokens[j][-1:]
                                if not tokens[j][-1:].isalnum() else w["word"]), j + 1
                break
    if ws and not ws[-1]["word"].endswith((".", "!", "?")):
        ws[-1]["word"] += "."
    return ws


def _has_sound(f: Path) -> bool:
    import subprocess
    r = subprocess.run([editor._ffmpeg(), "-hide_banner", "-i", str(f)], capture_output=True, text=True, errors="ignore")
    return "Audio:" in r.stderr


# ---------------- the weekly shift (runs every evening, does only what is due) ----------------
def tonight(settings: dict, progress=print, test: bool = False) -> tuple[Path, list] | None:
    """Plans a film if there is none; makes it once the week is over and enough scenes are in. None = nothing to do."""
    from .notify import send
    plan = load_plan()
    if test:
        if not plan:
            raise RuntimeError("There is no film plan to test")
        return build_film(plan, settings, progress, only=13)
    if not plan:
        plan = new_film(progress)
        send("🎬 This week's film is planned", f"{plan['title']}\nOpen the app: the first 5 scenes are waiting.",
             key="plan:" + plan["id"], priority=4)
        keep_photos(plan, progress)
        return None
    keep_photos(plan, progress)
    have, need = arrived(plan), sum(x["kind"] == "clip" for x in plan["scenes"])
    good = sum(have.values())
    progress(f"{plan['title']}: {good} of {need} scenes are in, film day is {plan['due']}")
    if datetime.now().date().isoformat() < plan["due"] or good < need * ENOUGH:
        return None
    return build_film(plan, settings, progress)


def finish(progress=print):
    """After the film is out: empty the clip box and plan the next film."""
    plan = load_plan()
    PLAN.unlink()
    for c in _box("GET", plan["id"]).json():
        _box("DELETE", f"{plan['id']}/{c['n']}")
    try:
        tonight(load_settings(), progress)
    except Exception as e:  # noqa: BLE001  (tomorrow evening tries again)
        progress(f"Next film will be planned tomorrow: {e}")
