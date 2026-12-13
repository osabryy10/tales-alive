"""Builds 9:16 videos fast with ffmpeg: AI script -> voice + footage + burned-in captions,
and long video -> short captioned clips."""
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from PIL import Image

from .config import OUTPUT
from .media import H, W, ai_image, art_frame, free_photo, gradient_frame, group_words, stock_clip, voiceover


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args, cwd):
    r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", *args], cwd=str(cwd),
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + r.stderr[-500:])


def _duration(path: Path) -> float:
    r = subprocess.run([_ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()[:40]
    return f"{datetime.now():%Y%m%d-%H%M%S}-{s or 'video'}"


# ---------- captions as an .ass subtitle file (burned in by ffmpeg, very fast) ----------
def _t(sec: float) -> str:
    sec = max(sec, 0)
    return f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{sec % 60:05.2f}"


def _clean(text: str) -> str:
    return text.replace("{", "(").replace("}", ")").replace("\n", " ")


def write_ass(path: Path, chunks: list, language: str, hook: str = "", hook_secs: float = 3.0,
              story: bool = False, end_text: str = "", total: float = 0, labels: list = ()):
    font = "Arial" if language == "ar" else "Impact"
    up = (lambda x: x) if language == "ar" or story else str.upper
    if story:  # calm cinema subtitles at the bottom of a 16:9 frame
        size, styles = (1920, 1080), [
            "Style: Cap,Arial,50,&H00FFFFFF,&H00000000,&H64000000,-1,1,3,1,2,160,160,70",
            "Style: Hook,Georgia,84,&H00FFFFFF,&H00000000,&H00000000,-1,1,4,2,5,120,120,0",
            "Style: Label,Arial,44,&H0000D7FF,&H00000000,&HA0000000,-1,3,12,0,7,90,90,80",
            "Style: AI,Arial,30,&H40FFFFFF,&H00000000,&H90000000,-1,3,8,0,9,50,50,40",
            "Style: Chapter,Georgia,92,&H0066D9FF,&H00000000,&H00000000,-1,1,3,2,5,160,160,0"]
    else:
        size, styles = (W, H), [
            f"Style: Cap,{font},96,&H00FFFFFF,&H00000000,&H80000000,-1,1,8,2,8,70,70,1150",
            f"Style: Hook,{font},74,&H0000E6FF,&H00000000,&H80000000,-1,1,7,2,8,70,70,230",
            "Style: End,Georgia,66,&H00FFFFFF,&H00000000,&HA0000000,-1,3,18,0,5,90,90,0",
            "Style: AI,Arial,34,&H40FFFFFF,&H00000000,&H90000000,-1,3,8,0,9,40,40,40"]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {size[0]}", f"PlayResY: {size[1]}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV",
        *styles,
        "", "[Events]", "Format: Layer, Start, End, Style, Text",
    ]
    if hook:
        lines.append(f"Dialogue: 1,{_t(0)},{_t(hook_secs)},Hook,{_clean(up(hook))}")
    for c in chunks:
        lines.append(f"Dialogue: 0,{_t(c['start'])},{_t(c['end'])},Cap,{_clean(up(c['text']))}")
    for a, b, text, *style in labels:   # "Paris, 1891" in the top-left corner, or a centred chapter card
        if style:   # "CHAPTER 2" small and spaced, the chapter title big underneath (like a TV drama)
            num, _, title = text.partition("|")
            lines.append(f"Dialogue: 3,{_t(a)},{_t(b)},Chapter,{{\\fad(500,500)\\fs40\\fsp12\\c&HFFFFFF&}}"
                         f"{_clean(num)}\\N{{\\fs92\\fsp0\\c&H66D9FF&}}{_clean(title)}")
        else:
            lines.append(f"Dialogue: 3,{_t(a)},{_t(b)},Label,{{\\fad(300,300)}}{_clean(text)}")
    # AI disclosure burned into the picture (required by TikTok / Instagram / YouTube for realistic AI content):
    # stays on for the whole vertical clip; on long stories it shows for the first 10 seconds
    ai_until = total + 1 if (total and not story) else 10
    lines.append(f"Dialogue: 4,{_t(0)},{_t(ai_until)},AI,AI-generated images · AI voice")
    if end_text and total and not story:
        lines.append(f"Dialogue: 2,{_t(max(total - 3.2, 0))},{_t(total + 1)},End,{{\\fad(400,0)}}"
                     + _clean(end_text).replace("|", "\\N"))
    path.write_text("\n".join(lines), encoding="utf-8-sig")


# ---------- AI video ----------
def build_video(video: dict, settings: dict, progress=lambda msg: None) -> Path:
    """video = output of brain.write_video. Returns the folder with video.mp4 + metadata.json."""
    folder = OUTPUT / _slug(video["title"])
    folder.mkdir(parents=True, exist_ok=True)
    lang = settings["language"]

    progress("Recording voice-over...")
    words = voiceover(video["narration"], lang, folder / "voice.mp3", settings.get("voice", ""))
    total = _duration(folder / "voice.mp3") + 0.6

    progress("Finding footage and cutting scenes...")
    scenes = video.get("scenes") or [{"line": video["narration"], "footage": video["title"]}]
    n_words = [max(len(s["line"].split()), 1) for s in scenes]
    used, parts = set(), []
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,format=yuv420p"
    for i, (sc, nw) in enumerate(zip(scenes, n_words)):
        dur = total * nw / sum(n_words)
        out = f"scene_{i}.mp4"
        src = stock_clip(sc["footage"], settings, folder, used)
        if src:
            _run(["-stream_loop", "-1", "-i", src.name, "-t", f"{dur:.3f}", "-vf", vf, "-an",
                  "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", out], folder)
        else:
            Image.fromarray(gradient_frame(i)).save(folder / f"bg_{i}.png")
            _run(["-loop", "1", "-i", f"bg_{i}.png", "-t", f"{dur:.3f}", "-vf", vf,
                  "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage", out], folder)
        parts.append(out)
    (folder / "scenes.txt").write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")

    progress("Adding captions and rendering...")
    hook = re.sub(r"#\w+", "", video["title"]).strip()
    write_ass(folder / "subs.ass", group_words(words), lang, hook)
    _run(["-f", "concat", "-safe", "0", "-i", "scenes.txt", "-i", "voice.mp3",
          "-vf", "ass=subs.ass", "-af", "apad", "-t", f"{total:.3f}",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "160k",
          "-movflags", "+faststart", "video.mp4"], folder)

    (folder / "metadata.json").write_text(json.dumps(video, indent=2, ensure_ascii=False), encoding="utf-8")
    for pat in ("scene_*.mp4", "shot_*.mp4", "img_*.jpg", "keep_*.jpg", "bg_*.png", "pexels_*.mp4", "scenes.txt"):
        for f in folder.glob(pat):
            f.unlink(missing_ok=True)
    return folder


# ---------- long immersive story (16:9) ----------
SW, SH = 1920, 1080
# cinematic finish on every shot: gentle contrast, slightly muted warm colours, soft vignette, fine film grain
FILM_LOOK = (",eq=contrast=1.07:saturation=0.9:gamma=0.97,colorbalance=rs=0.03:bs=-0.03:rh=0.02:bh=-0.02,"
             "vignette=PI/5,noise=alls=5:allf=t")
MUSIC = OUTPUT.parent / "music"   # drop royalty-free .mp3 files here for background music
MUSIC.mkdir(exist_ok=True)


def _scene_times(scenes: list, words: list) -> list:
    """Start time of each scene, by matching the scene's word count to the spoken word timings."""
    starts, i = [], 0
    for sc in scenes:
        starts.append(words[min(i, len(words) - 1)]["start"] if words else 0.0)
        i += len(sc["line"].split())
    if starts:
        starts[0] = 0.0
    return starts


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def build_story(story: dict, settings: dict, progress=lambda msg: None) -> tuple[Path, list]:
    """Renders a long 16:9 story. Returns (folder, word timings) — timings are reused to cut clips."""
    folder = OUTPUT / _slug(story["title"])
    folder.mkdir(parents=True, exist_ok=True)
    lang = settings["language"]

    progress("Recording the storyteller voice (a few minutes for a long story)...")
    words = voiceover(story["narration"], lang, folder / "voice.mp3", settings.get("story_voice", "") if lang == "en" else "", rate="-2%")
    total = _duration(folder / "voice.mp3") + 2.0
    scenes = story["scenes"]
    starts = _scene_times(scenes, words) + [total]

    era = story.get("era", "")
    modern = bool(re.search(r"(19[89]\d|20\d\d)", era))
    used, parts, ai_count, shot_no, labels = set(), [], 0, 0, []
    # chapter cards: where each chapter's first scene starts (the cold-open hook scene comes before chapter 1)
    first_of, n = {}, 0
    for c, ch in enumerate(story["chapters"]):
        skip = 1 if c == 0 and ch["scenes"] and ch["scenes"][0].get("is_hook") else 0
        first_of[n + skip] = (c + 1, ch.get("title", ""))
        n += len(ch["scenes"])
    hits = []
    good, ai_fails = [], 0   # pictures that worked (reused if the picture service is busy) / failures in a row
    for i, sc in enumerate(scenes):
        dur = max(starts[i + 1] - starts[i], 1.5)
        what = sc.get("visual") or sc.get("footage", "")
        progress(f"Scene {i + 1}/{len(scenes)}: {what}"[:200])
        if i in first_of and first_of[i][1]:
            num, title = first_of[i]
            labels.append((starts[i], min(starts[i] + 3.5, starts[i + 1]), f"CHAPTER {num}|{title}", "chapter"))
            hits.append(starts[i])
        elif sc.get("label"):
            labels.append((starts[i] + 0.3, min(starts[i] + 3.8, starts[i + 1]), sc["label"]))
        n_shots = max(1, round(dur / 6.5))          # a fresh picture every ~5-7 seconds keeps people watching
        for k in range(n_shots):
            sdur = dur / n_shots
            out, img = f"shot_{shot_no:04d}.mp4", folder / f"img_{shot_no}.jpg"
            pic = None
            q = sc.get("photo") or ""
            # real archive photos only for named people/places/things (a capital letter or a year), never for
            # generic words like "wooden crates" that return random modern pictures
            if (k == 0 and settings.get("visuals", "photos") == "photos" and q
                    and re.search(r"[A-Z]\w|\b1[0-9]{3}\b", q)):
                pic = free_photo(q, folder, used, img.name, SW, SH)
            if not pic and settings.get("ai_images", True):                     # else paint exactly this moment
                angle = ["", ", close-up on faces and hands", ", wide shot showing the place"][k % 3]
                # same face and clothes in every shot: add the fixed look of each person named in this moment
                cast = "; ".join(f"{c['name']}: {c['look']}" for c in story.get("cast", [])
                                 if any(part in f"{what} {sc['line']}" for part in c["name"].split() if len(part) > 2))
                if (pic := ai_image(f"{what}{angle}, {era}. {cast}", img, SW, SH,
                                    seed=shot_no * 7 + 1, tries=2 if ai_fails >= 3 else 5)):
                    ai_count += 1
                    ai_fails = 0
                else:
                    ai_fails += 1
            if not pic and story.get("photo_topic"):
                pic = free_photo(story["photo_topic"], folder, used, img.name, SW, SH)
            if not pic and good:   # the picture service was busy: reuse a recent good picture with a new move
                import random as _r
                pic = img
                shutil.copy(_r.Random(shot_no).choice(good[-6:]), pic)
            if pic:
                keep = folder / f"keep_{shot_no}.jpg"
                shutil.copy(pic, keep)
                good.append(keep)
            src = None if pic or not modern else stock_clip(what, settings, folder, used, vertical=False)
            if pic:
                frames = int(sdur * 30) + 1
                OW, OH = SW + 60, SH + 34   # a little extra picture for the handheld sway
                if shot_no % 2 == 0:   # slow push-in
                    mvf = (f"scale=2880:1620,zoompan=z='1+0.12*on/{frames}':x='iw/2-(iw/zoom/2)':"
                           f"y='ih/2-(ih/zoom/2)':d=1:s={OW}x{OH}:fps=30")
                else:                  # slow drift across the picture
                    fx = [f"(iw-ow)*t/{sdur:.2f}", f"(iw-ow)*(1-t/{sdur:.2f})"][(shot_no // 2) % 2]
                    mvf = f"scale={int(SW * 1.16)}:{int(SH * 1.16)},crop={OW}:{OH}:x='{fx}':y='(ih-oh)/2',fps=30"
                # handheld camera: tiny, slow, never-repeating sway so the frame breathes like a real camera
                ph = shot_no * 1.7
                mvf += (f",crop={SW}:{SH}:x='30+20*sin(t*0.7+{ph:.1f})+6*sin(t*1.9+{ph:.1f})':"
                        f"y='17+10*sin(t*0.9+{ph:.1f})+4*sin(t*2.3)',format=yuv420p")
                if re.search(r"candle|fire|lamp|lantern|flame|hearth|torch", f"{what} {sc['line']}", re.I):
                    mvf += ",eq=brightness='0.03*sin(t*11)+0.02*sin(t*27)+0.01*sin(t*53)':eval=frame"   # flicker
                mvf += FILM_LOOK
                _run(["-loop", "1", "-framerate", "30", "-i", pic.name, "-t", f"{sdur:.3f}", "-vf", mvf,
                      "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", out], folder)
                pic.unlink(missing_ok=True)
            elif src:
                vf = (f"scale={SW}:{SH}:force_original_aspect_ratio=increase,crop={SW}:{SH},fps=30,format=yuv420p")
                _run(["-stream_loop", "-1", "-i", src.name, "-t", f"{sdur:.3f}", "-vf", vf, "-an",
                      "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", out], folder)
                src.unlink(missing_ok=True)
            else:
                Image.fromarray(art_frame(f"{what} {sc['line']}", shot_no, SW, SH)).save(folder / f"bg_{shot_no}.png")
                _run(["-loop", "1", "-i", f"bg_{shot_no}.png", "-t", f"{sdur:.3f}", "-vf",
                      f"scale={SW}:{SH},fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", out], folder)
            parts.append(out)
            shot_no += 1
    (folder / "scenes.txt").write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")

    progress("Composing the music score, adding subtitles and rendering the full video...")
    hook_end = starts[1] if len(starts) > 2 and scenes[0].get("is_hook") else 4.0
    write_ass(folder / "subs.ass", group_words(words, per=7), lang, story.get("hook_question") or story["title"],
              min(hook_end, 14.0), story=True, labels=labels)
    # one mood per chapter (the hook counts as the first chapter's start)
    segs, idx = [], 0
    for ch in story["chapters"]:
        a, idx = starts[idx], idx + len(ch["scenes"])
        segs.append((max(starts[min(idx, len(starts) - 1)] - a, 1.0), ch.get("feeling", "grief")))
    from .music import make_ambience, make_score
    make_score(folder / "score.m4a", segs, seed=len(story["title"]))
    # the world's sound under each scene: rain, wind, fire, sea, a quiet room, a heartbeat in tense moments
    make_ambience(folder / "ambience.m4a", [(starts[i], starts[i + 1] - starts[i],
                                             f"{sc.get('visual', '')} {sc['line']}") for i, sc in enumerate(scenes)],
                  total, hits=hits)
    args = ["-f", "concat", "-safe", "0", "-i", "scenes.txt", "-i", "voice.mp3", "-i", "score.m4a",
            "-i", "ambience.m4a", "-filter_complex",
            "[1:a]apad[v];[2:a]volume=0.16[m];[3:a]volume=0.22[am];"
            "[v][m][am]amix=inputs=3:duration=first:normalize=0[a]",
            "-map", "0:v", "-map", "[a]"]
    # clean.mp4 (no subtitles) is kept so vertical clips can be cut from it without old captions
    args += ["-t", f"{total:.3f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "clean.mp4"]
    _run(args, folder)
    for f in ("score.m4a", "ambience.m4a"):
        (folder / f).unlink(missing_ok=True)
    _run(["-i", "clean.mp4", "-vf", "ass=subs.ass", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
          "-c:a", "copy", "-movflags", "+faststart", "video.mp4"], folder)

    # YouTube chapters in the description
    ch_lines, idx = [], 0
    for ch in story["chapters"]:
        ch_lines.append(f"{_mmss(starts[idx])} {ch['title']}")
        idx += len(ch["scenes"])
    story["description"] = story.get("description", "") + "\n\nChapters:\n" + "\n".join(ch_lines)
    if ai_count:   # honest labelling: some scenes are AI illustrations
        story["ai_images"] = ai_count
        story["description"] += "\n\nSome scenes are AI-generated illustrations; archive photos are public domain."
    (folder / "metadata.json").write_text(json.dumps(story, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "words.json").write_text(json.dumps(words), encoding="utf-8")
    for pat in ("scene_*.mp4", "shot_*.mp4", "img_*.jpg", "keep_*.jpg", "bg_*.png", "pexels_*.mp4", "scenes.txt"):
        for f in folder.glob(pat):
            f.unlink(missing_ok=True)
    return folder, words


def _fit_photo(img: "Image.Image", w: int, h: int) -> "Image.Image":
    """Fills a w x h frame: crops wide photos, puts tall/odd photos on a blurred copy of themselves."""
    from PIL import ImageFilter
    img = img.convert("RGB")
    if abs(img.width / img.height - w / h) < 0.25 * (w / h):
        s = max(w / img.width, h / img.height)
        img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1), Image.LANCZOS)
        l, t = (img.width - w) // 2, (img.height - h) // 2
        return img.crop((l, t, l + w, t + h))
    s = max(w / img.width, h / img.height)
    bg = img.resize((int(img.width * s) + 1, int(img.height * s) + 1)).crop((0, 0, w, h)).filter(ImageFilter.GaussianBlur(40))
    s = min(w / img.width, h / img.height)
    fg = img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return bg


def photos_to_video(images: list, secs: float = 4.0, w: int = 1920, h: int = 1080) -> Path:
    """Any group of photos (bytes or paths) -> smooth slideshow video with slow pan/zoom and crossfades.
    Plays a random track from the music folder if there is one."""
    import io
    folder = OUTPUT / _slug("slideshow")
    folder.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, im in enumerate(images):
        pic = Image.open(io.BytesIO(im) if isinstance(im, (bytes, bytearray)) else im)
        _fit_photo(pic, w, h).save(folder / f"p_{i}.jpg", quality=93)
        fx = [f"(iw-ow)*t/{secs}", f"(iw-ow)*(1-t/{secs})"][i % 2]
        fy = [f"(ih-oh)*t/{secs}", f"(ih-oh)*(1-t/{secs})"][(i // 2) % 2]
        vf = (f"scale={int(w * 1.12)}:{int(h * 1.12)},crop={w}:{h}:x='{fx}':y='{fy}',fps=30,format=yuv420p,"
              f"fade=t=in:st=0:d=0.5,fade=t=out:st={secs - 0.5}:d=0.5")
        _run(["-loop", "1", "-i", f"p_{i}.jpg", "-t", str(secs), "-vf", vf,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", f"s_{i:03d}.mp4"], folder)
        parts.append(f"s_{i:03d}.mp4")
    (folder / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    tracks = sorted(MUSIC.glob("*.mp3"))
    args = ["-f", "concat", "-safe", "0", "-i", "list.txt"]
    if tracks:
        import random
        args += ["-stream_loop", "-1", "-i", str(random.choice(tracks).absolute()), "-shortest",
                 "-c:a", "aac", "-b:a", "160k"]
    _run(args + ["-c:v", "copy", "-movflags", "+faststart", "video.mp4"], folder)
    for pat in ("p_*.jpg", "s_*.mp4", "list.txt"):
        for f in folder.glob(pat):
            f.unlink()
    return folder / "video.mp4"


def make_thumbnail(folder: Path, text: str, at: float = 0.35) -> Path | None:
    """1280x720 YouTube thumbnail: punchy frame from the story + huge yellow text."""
    import shutil
    src = folder / ("clean.mp4" if (folder / "clean.mp4").exists() else "video.mp4")
    font = Path("C:/Windows/Fonts/impact.ttf")
    if not font.exists():   # cloud (Linux): free Impact look-alike downloaded by the workflow
        font = Path(__file__).absolute().parent.parent / "fonts" / "Anton-Regular.ttf"
    if not src.exists() or not font.exists():
        return None
    shutil.copy(font, folder / "thumb_font.ttf")
    words = (text or "").upper().split()
    lines = [" ".join(words[: (len(words) + 1) // 2]), " ".join(words[(len(words) + 1) // 2:])] \
        if len(" ".join(words)) > 12 else [" ".join(words)]
    lines = [l for l in lines if l]
    t = _duration(src) * at
    vf = ("scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,"
          "eq=contrast=1.25:saturation=1.4:brightness=-0.04,vignette=PI/4,"
          "drawbox=x=0:y=ih*0.45:w=iw:h=ih*0.55:color=black@0.45:t=fill")
    for i, line in enumerate(lines):   # one drawtext per line: no line-break glyphs on any system, each line centred
        (folder / f"thumb_text{i}.txt").write_bytes(line.encode("utf-8"))
        vf += (f",drawtext=fontfile=thumb_font.ttf:textfile=thumb_text{i}.txt:fontsize=130:fontcolor=#FFE500:"
               f"borderw=9:bordercolor=black:x=(w-tw)/2:y=h-50-{(len(lines) - i) * 150}+(150-th)/2")
    _run(["-ss", f"{t:.2f}", "-i", src.name, "-frames:v", "1", "-vf", vf, "-q:v", "2", "thumbnail.jpg"], folder)
    for f in ["thumb_font.ttf"] + [f"thumb_text{i}.txt" for i in range(len(lines))]:
        (folder / f).unlink(missing_ok=True)
    return folder / "thumbnail.jpg"


def sentences(words: list) -> list:
    """Word timings -> sentence segments [{start, end, text}] for picking clip moments."""
    segs, cur = [], []
    for w in words:
        cur.append(w)
        if w["word"].endswith((".", "!", "?", "…", "؟")):
            segs.append({"start": round(cur[0]["start"], 2), "end": round(cur[-1]["end"], 2),
                         "text": " ".join(x["word"] for x in cur)})
            cur = []
    if cur:
        segs.append({"start": round(cur[0]["start"], 2), "end": round(cur[-1]["end"], 2),
                     "text": " ".join(x["word"] for x in cur)})
    return segs


# ---------- long video -> shorts / reels / tiktoks ----------
def transcribe(path: Path):
    from faster_whisper import WhisperModel
    model = WhisperModel("base", device="cpu", compute_type="int8")
    segs, _ = model.transcribe(str(path), word_timestamps=True)
    segments, words = [], []
    for s in segs:
        segments.append({"start": round(s.start, 1), "end": round(s.end, 1), "text": s.text.strip()})
        words += [{"word": w.word.strip(), "start": w.start, "end": w.end} for w in (s.words or [])]
    return segments, words


def cut_clip(src: Path, start: float, end: float, words: list, language: str, title: str,
             hook: str = "", emotion: str = "", end_text: str = "") -> Path:
    """Vertical emotional edit for TikTok / Reels / Shorts.
    Wide sources get the classic edit layout: the full picture in the middle (slow push-in) over a blurred,
    darkened copy of itself, hook on top, big captions underneath, the app's own emotional piano music under
    the voice, and an end card that sends people to the full story."""
    folder = OUTPUT / _slug(title)
    folder.mkdir(parents=True, exist_ok=True)
    dur = end - start
    ws = [{"word": w["word"], "start": w["start"] - start, "end": w["end"] - start}
          for w in words if w["start"] >= start - 0.05 and w["end"] <= end + 0.05]
    write_ass(folder / "subs.ass", group_words(ws), language, hook, end_text=end_text, total=dur)
    src = str(Path(src).absolute())
    sw = _probe_width(src)
    if sw and sw > 1.3 * _probe_height(src):    # 16:9 story -> edit layout
        fg_h = int(W * 9 / 16)
        vf = (f"[0:v]split[a][b];"
              f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,"
              f"eq=brightness=-0.18:saturation=0.7[bg];"
              f"[b]scale={int(W * 1.18)}:-2,crop={W}:{fg_h}:x='(iw-ow)/2*(1-t/{dur:.2f})':y='(ih-oh)/2',"
              f"eq=saturation=0.85:contrast=1.05[fg];"
              f"[bg][fg]overlay=0:(H-h)/2-120,vignette=PI/5,fps=30,ass=subs.ass[v]")
    else:
        vf = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,ass=subs.ass[v]"
    args = ["-ss", f"{start:.2f}", "-to", f"{end:.2f}", "-i", src]
    if emotion is not None:   # the app composes a fresh, copyright-free piano track for this clip
        from .music import make_track
        make_track(folder / "music.m4a", dur + 1, emotion or "grief", seed=int(start))
        args += ["-i", "music.m4a"]
        vf += ";[0:a]volume=1.0[vo];[1:a]volume=0.22[mu];[vo][mu]amix=inputs=2:duration=first:normalize=0[a]"
        amap = "[a]"
    else:
        amap = "0:a"
    _run(args + ["-filter_complex", vf, "-map", "[v]", "-map", amap, "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "video.mp4"], folder)
    (folder / "music.m4a").unlink(missing_ok=True)
    if emotion is not None:   # voice-only copy for TikTok/Instagram, where a trending song is added in the app
        _run(["-i", "video.mp4", "-ss", f"{start:.2f}", "-to", f"{end:.2f}", "-i", src, "-map", "0:v", "-map", "1:a",
              "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart",
              "voice_only.mp4"], folder)
    return folder


def _probe_width(path: str) -> int:
    return _probe(path, "width")


def _probe_height(path: str) -> int:
    return _probe(path, "height")


def _probe(path: str, key: str) -> int:
    try:
        ffprobe = str(Path(_ffmpeg()).with_name("ffprobe" + Path(_ffmpeg()).suffix))
        out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                              f"stream={key}", "-of", "csv=p=0", path], capture_output=True, text=True).stdout
        return int(out.strip().split()[0])
    except Exception:  # noqa: BLE001
        return 0
