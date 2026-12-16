"""The 'hired worker': one full run = learn from comments -> find trends -> make videos -> post."""
from pathlib import Path

from . import brain, editor, publish
from .config import YT_TOKEN, load_memory, load_settings, log_video, save_memory
from .trends import all_trends


def make_one(topic: str, angle: str, settings: dict, progress=print) -> Path:
    progress(f"Writing script: {topic}")
    video = brain.write_video(topic, angle)
    folder = editor.build_video(video, settings, progress)
    progress("Writing marketing plan...")
    (folder / "marketing_plan.md").write_text(brain.marketing_plan(video), encoding="utf-8")
    log_video({"topic": topic, "title": video["title"], "folder": str(folder)})
    return folder


def make_clips(folder: Path, words: list, settings: dict, n: int = 3, progress=print) -> list:
    """Cuts the best moments of a long story into vertical Shorts / Reels / TikToks."""
    import json
    progress("Choosing the best moments for Shorts, Reels and TikTok...")
    picks = brain.pick_highlights(editor.sentences(words), n)
    parent = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    clips = []
    for p in picks:
        progress(f"Cutting clip: {p['title']}")
        src = folder / "clean.mp4" if (folder / "clean.mp4").exists() else folder / "video.mp4"
        start, end = float(p["start"]), float(p["end"])
        if end - start > 58:  # Shorts limit: end at the last sentence that fits
            ends = [sg["end"] for sg in editor.sentences(words) if start + 20 < sg["end"] <= start + 58]
            end = ends[-1] if ends else start + 58
        c = editor.cut_clip(src, start, end + 0.3, words, settings["language"], p["title"], p.get("hook", ""),
                            emotion=p.get("emotion", "grief"),
                            end_text=f"Full story on YouTube|@{settings.get('handle', 'TalesAliveStories')}")
        credit = "\nPhotos (Wikimedia Commons, cropped): " + "; ".join(parent["photo_credits"]) if parent.get("photo_credits") else ""
        meta = {"title": p["title"],
                "description": p.get("caption", "") + f"\n\nFull story: {parent['title']} (link above)" + credit,
                "tags": parent.get("tags", [])[:10], "hashtags": ["#shorts", *parent.get("hashtags", [])],
                "tiktok_caption": p.get("caption", ""), "reels_caption": p.get("caption", ""),
                "parent": folder.name, "emotion": p.get("emotion", "grief")}
        (c / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        clips.append(c)
    return clips


def make_story(topic: str, angle: str, settings: dict, progress=print, minutes: int = 9,
               n_clips: int = 3) -> tuple[Path, list]:
    progress(f"Writing the story: {topic}")
    story = brain.write_story(topic, angle, minutes)
    folder, words = editor.build_story(story, settings, progress)
    progress("Making the thumbnail...")
    editor.make_thumbnail(folder, story.get("thumbnail_text") or story["title"])
    progress("Writing marketing plan...")
    (folder / "marketing_plan.md").write_text(brain.marketing_plan(
        {k: story[k] for k in ("title", "description", "tags", "thumbnail_text") if k in story}), encoding="utf-8")
    clips = make_clips(folder, words, settings, n_clips, progress)
    log_video({"topic": topic, "title": story["title"], "folder": str(folder), "type": "story",
               "clips": [c.name for c in clips]})
    return folder, clips


def learn(settings: dict, progress=print) -> dict:
    progress("Reading my latest videos and comments...")
    vids = publish.my_recent_videos(10)
    for v in vids:
        v["comments"] = publish.comments(v["id"], 40)
    if not vids:
        return {"summary": "No videos on the channel yet.", "lessons": [], "replies": [], "video_requests": []}
    result = brain.learn_from_comments(vids)
    mem = load_memory()
    mem["lessons"] = (mem["lessons"] + result.get("lessons", []))[-40:]
    mem["viewer_requests"] = (mem.get("viewer_requests", []) + result.get("video_requests", []))[-30:]
    if settings.get("auto_reply_comments"):
        for r in result.get("replies", []):
            if r["comment_id"] in mem["replied_comment_ids"]:
                continue
            try:
                publish.reply(r["comment_id"], r["reply"])
                mem["replied_comment_ids"].append(r["comment_id"])
            except Exception as e:  # noqa: BLE001
                progress(f"Couldn't reply: {e}")
    save_memory(mem)
    return result


def weekly_film(s: dict, youtube_ready: bool, progress=print) -> list:
    """Every evening: plan / wait for scenes / make the film when its week is over, then Shorts, TikTok and Reels."""
    import os
    from . import film
    test = bool(os.environ.get("TALES_TEST"))
    done = film.tonight(s, progress, test)
    if not done:
        return []
    folder, words = done
    meta = film.json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    progress("Making the thumbnail...")
    editor.make_thumbnail(folder, meta.get("thumbnail_text") or meta["title"], at=0.05)
    clips = make_clips(folder, words, s, int(s.get("clips_per_story", 4)), progress)
    if test:
        return [folder]
    log_video({"topic": meta["person"], "title": meta["title"], "folder": str(folder), "type": "story",
               "clips": [c.name for c in clips]})
    for c in clips:
        progress(f"TikTok/Reels package ready: {publish.package_for_socials(c)}")
    if youtube_ready:
        for f in [folder, *clips]:
            progress(f"Uploaded: https://youtu.be/{publish.upload_youtube(f, s['youtube_privacy'])}")
        try:
            progress(learn(s, progress).get("summary", ""))
        except Exception as e:  # noqa: BLE001
            progress(f"Learning step skipped: {e}")
    film.finish(progress)
    return [folder, *clips]


def autopilot(progress=print) -> list:
    s = load_settings()
    import os
    youtube_ready = YT_TOKEN.exists()
    if youtube_ready:
        try:
            publish.youtube().channels().list(part="id", mine=True).execute()
        except Exception as e:  # noqa: BLE001  (expired / revoked sign-in) -> make videos anyway, upload later
            progress(f"YouTube sign-in problem, videos will be uploaded after you reconnect: {e}")
            youtube_ready = False
    if os.environ.get("TALES_TEST"):
        progress("TEST MODE: YouTube checked OK, nothing will be uploaded")
        youtube_ready = False
    if youtube_ready:
        try:
            upload_pending(progress)
        except Exception as e:  # noqa: BLE001
            progress(f"Could not upload waiting videos yet: {e}")
    if s.get("mode") == "film":
        return weekly_film(s, youtube_ready, progress)
    if youtube_ready:
        try:
            progress(learn(s, progress).get("summary", ""))
        except Exception as e:  # noqa: BLE001
            progress(f"Learning step skipped: {e}")

    progress("Searching trends...")
    trends, errors = all_trends(s)
    for e in errors:
        progress(f"Trend source failed: {e}")
    trends += [{"source": "Viewer request", "title": r, "score": "asked by viewers", "context": ""}
               for r in load_memory().get("viewer_requests", [])[-10:]]
    made = []
    if s.get("mode", "story") == "story":
        ideas = brain.pick_story_topics(trends, n=max(3, s["videos_per_run"]))
        for idea in ideas[: s["videos_per_run"]]:
            folder, clips = make_story(idea["topic"], idea.get("angle", ""), s, progress,
                                       minutes=int(s.get("story_minutes", 9)), n_clips=int(s.get("clips_per_story", 4)))
            if youtube_ready:
                vid = publish.upload_youtube(folder, s["youtube_privacy"])
                progress(f"Story uploaded to YouTube: https://youtu.be/{vid}")
            for c in clips:
                if youtube_ready:
                    vid = publish.upload_youtube(c, s["youtube_privacy"])
                    progress(f"Short uploaded: https://youtube.com/shorts/{vid}")
                progress(f"TikTok/Reels package ready: {publish.package_for_socials(c)}")
            made.append(folder)
        return made

    ideas = brain.pick_topics(trends, n=max(3, s["videos_per_run"]))
    for idea in ideas[: s["videos_per_run"]]:
        folder = make_one(idea["topic"], idea.get("angle", ""), s, progress)
        if youtube_ready:
            vid = publish.upload_youtube(folder, s["youtube_privacy"])
            progress(f"Uploaded to YouTube: https://youtube.com/shorts/{vid}")
        out = publish.package_for_socials(folder)
        progress(f"TikTok/Reels package ready: {out}")
        made.append(folder)
    return made


def upload_pending(progress=print, days: int = 7) -> int:
    """Uploads videos that were made while YouTube was disconnected (stories first, then their clips)."""
    import json
    from datetime import datetime, timedelta
    from .config import OUTPUT
    s = load_settings()
    n = 0
    folders = sorted(OUTPUT.glob("2*/metadata.json"))
    for meta_file in sorted(folders, key=lambda f: "parent" in f.read_text(encoding="utf-8")):
        m = json.loads(meta_file.read_text(encoding="utf-8"))
        made = datetime.fromtimestamp(meta_file.stat().st_mtime)
        if m.get("youtube_id") or m.get("skip_upload") or made < datetime.now() - timedelta(days=days):
            continue
        if not (meta_file.parent / "video.mp4").exists() or meta_file.parent.name.endswith("slideshow"):
            continue
        vid = publish.upload_youtube(meta_file.parent, s["youtube_privacy"])
        progress(f"Uploaded a waiting video: https://youtu.be/{vid}")
        n += 1
    return n


def run_with_status():
    """Runs one autopilot shift and records what happened in data/status.json for the phone app."""
    import json
    import time
    import traceback
    from datetime import datetime
    from .config import DATA, OUTPUT
    status_file = DATA / "status.json"
    st = {"started": datetime.now().isoformat(timespec="minutes"), "state": "running", "step": "starting"}

    def progress(msg):
        print(msg, flush=True)
        st["step"] = str(msg)[:200]
        status_file.write_text(json.dumps(st, indent=1), encoding="utf-8")

    progress("starting")
    try:
        before = {p.name for p in OUTPUT.iterdir()} if OUTPUT.exists() else set()
        for go in range(3):
            try:
                made = autopilot(progress)
                break
            except Exception:  # noqa: BLE001
                # start over only if nothing was made yet, so a story is never made or uploaded twice
                if go == 2 or {p.name for p in OUTPUT.iterdir()} - before:
                    raise
                traceback.print_exc()
                progress(f"Something went wrong, starting again in 3 minutes (try {go + 2} of 3)...")
                time.sleep(180)
        st.update(state="ok", made=[str(m) for m in made])
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        st.update(state="error", error=f"{type(e).__name__}: {e}"[:400])
    st["finished"] = datetime.now().isoformat(timespec="minutes")
    status_file.write_text(json.dumps(st, indent=1), encoding="utf-8")
    try:
        import os
        from .notify import send
        if os.environ.get("TALES_TEST"):
            pass
        elif st["state"] == "ok" and not made:
            pass   # a quiet evening: the film is still waiting for its scenes or its day
        elif st["state"] == "ok":
            send("🎬 Your new film is ready", f"{len(made)} new videos made. Your TikTok and Reels posts are waiting — "
                 "tap to post them.", priority=4, tags="movie_camera")
        else:
            send("⚠️ Tonight's video failed", "Tap to open the app and press Try again.", priority=5, tags="warning")
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    run_with_status()
