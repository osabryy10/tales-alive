"""Cloud entry points, run by GitHub Actions (see .github/workflows).
  python -m studio.cloud daily   -> make tonight's story, upload it, package TikTok/Reels posts, build the phone site
  python -m studio.cloud tick    -> refresh stats, send due notifications, rebuild the phone site
Videos for TikTok/Reels are copied to ./media_out (pushed to the repo's "media" branch by the workflow)."""
import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

from .config import DATA, OUTBOX, OUTPUT, ROOT

SITE = ROOT / "site"
MEDIA_OUT = ROOT / "media_out"


def build_site():
    from . import phone_server as ps
    ps.make_icon()
    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir()
    (SITE / "index.html").write_text(ps.page(), encoding="utf-8")
    (SITE / ".nojekyll").write_text("")
    shutil.copy2(DATA / "icon.png", SITE / "icon.png")
    (SITE / "manifest.json").write_text(json.dumps({
        "name": "Tales Alive", "short_name": "Tales Alive", "display": "standalone", "start_url": "./",
        "background_color": "#0d0f14", "theme_color": "#0d0f14",
        "icons": [{"src": "icon.png", "sizes": "512x512", "type": "image/png"}]}), encoding="utf-8")
    for th in OUTPUT.glob("2*/thumbnail.jpg"):
        (SITE / "output" / th.parent.name).mkdir(parents=True, exist_ok=True)
        shutil.copy2(th, SITE / "output" / th.parent.name / "thumbnail.jpg")


def collect_media(target: Path = MEDIA_OUT, days: int = 5):
    """Adds tonight's posting videos to the media folder and drops those older than a few days."""
    from .phone_server import when_made
    target.mkdir(exist_ok=True)
    old = datetime.now() - timedelta(days=days)
    for d in target.iterdir():
        if d.is_dir() and not d.name.startswith(".") and when_made(d.name) < old:
            shutil.rmtree(d)
    for pkg in OUTBOX.iterdir():
        if not pkg.is_dir() or when_made(pkg.name) < old:
            continue
        for f in ("voice_only.mp4", "video.mp4"):
            if (pkg / f).exists():
                (target / pkg.name).mkdir(exist_ok=True)
                shutil.copy2(pkg / f, target / pkg.name / f)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "tick"
    if cmd == "daily":
        from .worker import run_with_status
        run_with_status()
        collect_media(ROOT / "media_branch")
    else:
        from .phone_server import check_and_notify
        check_and_notify()
    build_site()


if __name__ == "__main__":
    main()
