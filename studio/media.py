"""Voice-over (free Microsoft neural voices), stock footage (Pexels) and caption images."""
import asyncio
import random
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

from .config import VOICES

W, H = 1080, 1920


# ---------- voice ----------
async def _tts(text, voice, mp3, rate="+0%"):
    import edge_tts
    try:
        com = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:  # older edge-tts
        com = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(mp3, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] in ("WordBoundary", "SentenceBoundary"):
                start = ch["offset"] / 1e7
                dur = ch["duration"] / 1e7
                parts = ch["text"].split()
                step = dur / max(len(parts), 1)
                for i, w in enumerate(parts):  # sentence boundaries get split evenly into words
                    words.append({"word": w, "start": start + i * step, "end": start + (i + 1) * step})
    return words


def voiceover(text: str, language: str, out_mp3: Path, voice: str = "", rate: str = "+0%") -> list:
    """Writes the mp3 and returns word timings [{word, start, end}] for captions."""
    return asyncio.run(_tts(text, voice or VOICES.get(language, VOICES["en"]), str(out_mp3), rate))


# ---------- stock footage ----------
def pexels_clip(query: str, api_key: str, folder: Path, used: set, vertical: bool = True) -> Path | None:
    if not api_key:
        return None
    r = requests.get("https://api.pexels.com/videos/search", timeout=30,
                     headers={"Authorization": api_key},
                     params={"query": query, "orientation": "portrait" if vertical else "landscape", "per_page": 8, "size": "medium"})
    if r.status_code != 200:
        return None
    vids = [v for v in r.json().get("videos", []) if v["id"] not in used]
    if not vids:
        return None
    v = random.choice(vids[:4])
    used.add(v["id"])
    files = [f for f in v["video_files"] if f.get("height") and (f["height"] >= f.get("width", 0)) == vertical]
    files = files or v["video_files"]
    best = min(files, key=lambda f: abs(max(f.get("height") or 0, f.get("width") or 0) - 1920))
    path = folder / f"pexels_{v['id']}.mp4"
    with requests.get(best["link"], stream=True, timeout=120) as d:
        d.raise_for_status()
        with open(path, "wb") as f:
            for chunk in d.iter_content(1 << 20):
                f.write(chunk)
    return path


def pixabay_clip(query: str, api_key: str, folder: Path, used: set, vertical: bool = True) -> Path | None:
    if not api_key:
        return None
    r = requests.get("https://pixabay.com/api/videos/", timeout=30,
                     params={"key": api_key, "q": query[:100], "per_page": 10, "safesearch": "true",
                             "video_type": "film"})  # real footage only, no cartoons
    if r.status_code != 200:
        return None
    hits = [h for h in r.json().get("hits", []) if h["id"] not in used]
    if not hits:
        return None
    hits.sort(key=lambda h: (h["videos"]["medium"]["height"] >= h["videos"]["medium"]["width"]) == vertical, reverse=True)
    h = random.choice(hits[:4])
    used.add(h["id"])
    v = h["videos"].get("large") or h["videos"]["medium"]
    if not v.get("url") or v.get("width", 0) > 2000:  # skip 4K, too slow to download
        v = h["videos"]["medium"]
    path = folder / f"pexels_{h['id']}.mp4"  # same prefix so temp clips get cleaned up
    with requests.get(v["url"], stream=True, timeout=120) as d:
        d.raise_for_status()
        with open(path, "wb") as f:
            for chunk in d.iter_content(1 << 20):
                f.write(chunk)
    return path


def stock_clip(query: str, settings: dict, folder: Path, used: set, vertical: bool = True) -> Path | None:
    for fn, key in ((pexels_clip, "pexels_api_key"), (pixabay_clip, "pixabay_api_key")):
        try:
            p = fn(query, settings.get(key, ""), folder, used, vertical)
            if p:
                return p
        except Exception:  # noqa: BLE001
            continue
    return None


# ---------------- Free real photos (no account, no key) ----------------
UA = {"User-Agent": "TalesAliveStudio/1.0 (personal storytelling video tool)"}
FREE_LICENSES = ("public domain", "cc0", "pdm", "pd")


def _commons_photos(query: str) -> list:
    """Wikimedia Commons: only public-domain / CC0 images. Great for real historical photos."""
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": 25, "prop": "imageinfo",
        "iiprop": "url|size|extmetadata", "iiurlwidth": 2200})
    out = []
    for p in (r.json().get("query", {}).get("pages", {}) or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        lic = (meta.get("License", {}).get("value", "") + " " +
               meta.get("LicenseShortName", {}).get("value", "")).lower()
        if not any(l in lic for l in FREE_LICENSES) or ii.get("width", 0) < 1400:
            continue
        out.append({"id": "c" + str(p.get("pageid")), "title": p.get("title", ""),
                    "url": ii.get("thumburl") or ii.get("url"),
                    "w": ii.get("width", 0), "h": ii.get("height", 1), "source": ii.get("descriptionurl", ""),
                    "license": meta.get("LicenseShortName", {}).get("value", "Public domain")})
    return out


def _openverse_photos(query: str) -> list:
    """Openverse (WordPress): millions of CC0 / public-domain photos from many museums and sites."""
    r = requests.get("https://api.openverse.org/v1/images/", headers=UA, timeout=30,
                     params={"q": query[:200], "license": "cc0,pdm", "page_size": 20})
    return [{"id": "o" + i["id"], "title": i.get("title") or "", "url": i["url"], "w": i.get("width") or 0, "h": i.get("height") or 1,
             "source": i.get("foreign_landing_url", ""), "license": i.get("license", "cc0").upper()}
            for i in r.json().get("results", []) if (i.get("width") or 0) >= 1400]


def _relevant(query: str, title: str) -> float:
    """Share of the query's key words found in the photo title (0 = unrelated). Needs >= 60% to be used,
    so 'Admiral Tom Phillips' never returns some other Phillips."""
    import re
    keys = [k for k in re.findall(r"[a-z0-9]+", query.lower()) if len(k) > 2 or k.isdigit()]
    if not keys:
        return 1.0
    t = re.sub(r"[_\-.,()]", " ", title.lower())
    score = sum(k in t for k in keys) / len(keys)
    return score if score >= 0.6 else 0.0


def free_photo(query: str, folder: Path, used: set, name: str, w: int = 1920, h: int = 1080) -> Path | None:
    """Finds a copyright-free real photo and prepares it as a w x h frame (blurred fill for tall photos)."""
    from PIL import ImageFilter
    for finder in (_commons_photos, _openverse_photos):
        try:
            found = [p for p in finder(query) if p["id"] not in used and _relevant(query, p["title"])]
        except Exception:  # noqa: BLE001
            continue
        found.sort(key=lambda p: (-_relevant(query, p["title"]), abs(p["w"] / p["h"] - w / h)))
        for p in found[:4]:
            try:
                raw = requests.get(p["url"], headers=UA, timeout=60).content
                img = Image.open(__import__("io").BytesIO(raw)).convert("RGB")
            except Exception:  # noqa: BLE001
                continue
            used.add(p["id"])
            out = folder / name
            # always fill the whole screen; tall photos are cropped from the upper part, where faces usually are
            s = max(w / img.width, h / img.height)
            img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1), Image.LANCZOS)
            l, t = (img.width - w) // 2, int((img.height - h) * 0.25)
            img.crop((l, t, l + w, t + h)).save(out, quality=94)
            with open(folder / "credits.txt", "a", encoding="utf-8") as c:
                c.write(f"{p['license']}: {p['source']}\n")
            return out
    return None


# ---------------- The app's own image makers ----------------
ART_STYLE = ("cinematic film still from an award-winning historical drama, photorealistic, shot on ARRI Alexa with "
             "a 35mm lens, shallow depth of field, soft motivated lighting, rich period detail, natural skin "
             "texture, emotional expression, candid moment, subject not looking at the camera, wide 16:9 composition, "
             "no text, no letters, no watermark, no symbols, no logos, no flags, no insignia, "
             "not a painting, not a drawing, not cartoon")


def _fill(img: "Image.Image", out: Path, w: int, h: int) -> Path:
    """Fills the whole w x h frame (crop, slightly above centre where faces are), sharpened after upscaling."""
    from PIL import ImageFilter
    s = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1), Image.LANCZOS)
    l, t = (img.width - w) // 2, int((img.height - h) * 0.4)
    img = img.crop((l, t, l + w, t + h))
    if s > 1.2:
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    img.save(out, quality=94)
    return out


def _cloudflare_image(prompt: str, out: Path, w: int, h: int, seed: int) -> Path | None:
    """Cloudflare Workers AI (free daily allowance): reliable FLUX pictures, no watermark."""
    import base64, io
    from .config import load_settings
    s = load_settings()
    acc, tok = s.get("cf_account_id"), s.get("cf_api_token")
    if not (acc and tok):
        return None
    model = s.get("cf_image_model") or "@cf/black-forest-labs/flux-1-schnell"
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
    hdr = {"Authorization": f"Bearer {tok}"}
    for attempt in range(3):
        try:
            if "flux-2" in model:   # FLUX.2 models take a form and support a real 16:9 size
                r = requests.post(url, headers=hdr, timeout=180, files={
                    "prompt": (None, prompt[:2000]), "width": (None, "1344"), "height": (None, "768"),
                    "seed": (None, str(seed))})
            else:
                r = requests.post(url, headers=hdr, timeout=180,
                                  json={"prompt": prompt[:2000], "steps": 8})
            if r.ok:
                data = r.json().get("result", {}).get("image")
                if data:
                    return _fill(Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB"), out, w, h)
            if r.status_code in (400, 401, 403):
                print("Cloudflare image error:", r.text[:200])
                return None
        except Exception as e:  # noqa: BLE001
            print("Cloudflare image error:", e)
        import time
        time.sleep(5 * (attempt + 1))
    return None


def ai_image(prompt: str, out: Path, w: int = 1920, h: int = 1080, seed: int = 0, tries: int = 5) -> Path | None:
    """AI picture: Cloudflare (reliable, if connected) first, then the free Pollinations service."""
    import io, time, urllib.parse
    if _cloudflare_image(f"{prompt}, {ART_STYLE}", out, w, h, seed):
        return out
    url = (f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt + ', ' + ART_STYLE)}"
           f"?width={min(w, 1920)}&height={min(h, 1080)}&seed={seed}&nologo=true&model=flux")
    for _ in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=150)
            if r.ok and "image" in r.headers.get("content-type", ""):
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                img = img.crop((0, 0, int(img.width * 0.92), int(img.height * 0.92)))   # drops the corner watermark
                s = max(w / img.width, h / img.height)
                img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1), Image.LANCZOS)
                l, t = (img.width - w) // 2, (img.height - h) // 2
                img.crop((l, t, l + w, t + h)).save(out, quality=93)
                return out
        except Exception:  # noqa: BLE001
            pass
        time.sleep(12)
    return None


MOODS = {  # sky colour top, sky colour horizon, ground colour
    "night": ((8, 12, 30), (40, 60, 110), (5, 8, 15)), "storm": ((25, 30, 38), (95, 105, 115), (15, 25, 35)),
    "fire": ((40, 8, 5), (230, 110, 30), (25, 8, 5)), "dawn": ((60, 50, 110), (250, 170, 120), (30, 25, 40)),
    "desert": ((90, 140, 200), (240, 200, 150), (180, 130, 80)), "sea": ((40, 80, 130), (170, 200, 220), (15, 50, 80)),
    "dark": ((5, 5, 8), (45, 40, 50), (3, 3, 5)),
}


def _noise(w: int, h: int, rng, octaves: int = 6) -> np.ndarray:
    """Fractal cloud noise made from scratch (no internet)."""
    out = np.zeros((h, w), np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        cw, ch = 2 + 2 ** o, 2 + 2 ** o
        small = Image.fromarray((rng.random((ch, cw)) * 255).astype(np.uint8))
        out += np.asarray(small.resize((w, h), Image.BICUBIC), np.float32) / 255 * amp
        total += amp
        amp *= 0.5
    return out / total


def art_frame(text: str, seed: int, w: int = 1920, h: int = 1080) -> np.ndarray:
    """Offline art engine: a cinematic landscape (sky, clouds, sun/moon, horizon, film grain)
    whose mood is picked from the scene's words. Always works, even with no internet."""
    t = (text or "").lower()
    mood = next((m for m, keys in {"fire": "fire burn flame explos war bomb", "storm": "storm rain wind thunder",
                                   "night": "night dark moon star", "dawn": "dawn morning sunrise sunset dusk",
                                   "desert": "desert sand egypt pyramid sun", "sea": "sea ocean ship wave boat"}.items()
                 if any(k in t for k in keys.split())), "dark")
    top, hor, ground = (np.array(c, np.float32) for c in MOODS[mood])
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, h)[:, None, None]
    horizon = 0.62 + rng.uniform(-0.05, 0.05)
    sky = top + (hor - top) * np.clip(y / horizon, 0, 1) ** 1.6
    img = np.broadcast_to(sky, (h, w, 3)).copy()
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = rng.uniform(0.2, 0.8) * w, horizon * h * rng.uniform(0.45, 0.85)
    glow = np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * (h * 0.06) ** 2))[..., None]
    img += glow * (hor * 0.9 + 60)                                     # sun / moon behind the clouds
    n = _noise(w // 4, h // 4, rng, 7)
    n = np.asarray(Image.fromarray((n * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32) / 255
    clouds = np.clip((n - 0.42) * 3.2, 0, 1)[..., None] * np.clip(1.15 - y / horizon, 0, 1)
    lit = hor * 0.55 + 70 + glow * 120                                 # clouds lit from the light source
    img = img * (1 - clouds * 0.85) + lit * clouds * 0.85
    ridge_n = _noise(w // 8, 1, rng, 6)[0]
    ridge_n = np.interp(np.linspace(0, len(ridge_n) - 1, w), np.arange(len(ridge_n)), ridge_n)
    ridge = horizon * h + (ridge_n - 0.5) * h * 0.35                    # hills / waves on the horizon
    land = (yy > ridge[None, :])[..., None]
    depth = np.clip((yy - ridge[None, :]) / (h * 0.4), 0, 1)[..., None]
    img = np.where(land, ground * (1.25 - 0.6 * depth) + (n[..., None] - 0.5) * 30, img)
    vign = 1 - 0.55 * (((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)[..., None]
    img = img * np.clip(vign, 0.25, 1) + rng.normal(0, 6, (h, w, 1))   # vignette + film grain
    return np.clip(img, 0, 255).astype(np.uint8)


def gradient_frame(seed: int, w: int = W, h: int = H) -> np.ndarray:
    """Fallback background when there's no Pexels key."""
    rnd = random.Random(seed)
    c1 = np.array([rnd.randint(10, 80) for _ in range(3)])
    c2 = np.array([rnd.randint(80, 200) for _ in range(3)])
    t = np.linspace(0, 1, h)[:, None, None]
    img = (c1 * (1 - t) + c2 * t).astype(np.uint8)
    return np.repeat(img, w, axis=1)


# ---------- captions ----------
def _font(size, language):
    fonts = Path(__file__).absolute().parent.parent / "fonts"
    for name in (["arialbd.ttf", "arial.ttf", str(fonts / "LiberationSans-Bold.ttf")] if language == "ar"
                 else ["impact.ttf", "arialbd.ttf", str(fonts / "Anton-Regular.ttf")]):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _shape(text, language):
    if language != "ar":
        return text.upper()
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


def caption_image(text: str, language: str, size: int = 92, color=(255, 255, 255)) -> np.ndarray:
    """Big bold outlined caption as an RGBA array (for MoviePy ImageClip)."""
    font = _font(size, language)
    text = _shape(text, language)
    # wrap to max ~16 chars per line
    lines, cur = [], ""
    for w in text.split():
        if len(cur) + len(w) > 16 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    img = Image.new("RGBA", (W, (size + 30) * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = 20
    for line in lines:
        tw = d.textlength(line, font=font)
        d.text(((W - tw) / 2, y), line, font=font, fill=color, stroke_width=8, stroke_fill=(0, 0, 0))
        y += size + 30
    return np.array(img)


def group_words(words: list, per: int = 3) -> list:
    """[{word,start,end}] -> [{text,start,end}] chunks for punchy captions."""
    out = []
    for i in range(0, len(words), per):
        g = words[i:i + per]
        out.append({"text": " ".join(w["word"] for w in g), "start": g[0]["start"], "end": g[-1]["end"]})
    for a, b in zip(out, out[1:]):  # no gaps between captions
        a["end"] = b["start"]
    return out
