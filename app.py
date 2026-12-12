"""Viral Studio dashboard. Start with start.bat (or: streamlit run app.py)."""
import json
from pathlib import Path

import streamlit as st

from studio import brain, editor, publish, worker
from studio.config import (CLIENT_SECRET, OUTBOX, OUTPUT, YT_TOKEN, load_memory, load_settings,
                           save_settings)
from studio.trends import all_trends

st.set_page_config(page_title="Viral Studio", page_icon="🎬", layout="wide")
s = load_settings()
ss = st.session_state


def say(msg):
    st.write("• " + str(msg))


st.title("🎬 Tales Alive Studio")
st.caption("Your channel worker: trends → stories → videos → clips → posting → learning from comments.")

tabs = st.tabs(["1 · Trends & ideas", "2 · Make a video", "3 · Clips from my video",
                "4 · Post", "5 · Comments & learning", "6 · Autopilot", "⚙ Settings", "🎨 Images"])

# ---------------- Trends ----------------
with tabs[0]:
    if st.button("🔎 Search what's trending now", type="primary"):
        with st.spinner("Searching Google Trends, Wikipedia, YouTube..."):
            ss.trends, errs = all_trends(s)
        for e in errs:
            st.warning(e)
    if ss.get("trends"):
        st.dataframe(ss.trends, width="stretch", height=300)
        if st.button("🧠 Pick the best story ideas" if s.get("mode") == "story" else "🧠 Pick the best video ideas"):
            with st.spinner("Thinking like a storyteller..."):
                ss.ideas = (brain.pick_story_topics(ss.trends) if s.get("mode") == "story"
                            else brain.pick_topics(ss.trends))
    for i, idea in enumerate(ss.get("ideas", [])):
        with st.container(border=True):
            st.markdown(f"**{idea['topic']}** — score {idea.get('viral_score', '?')}/10")
            st.write(idea.get("angle", ""))
            st.caption(idea.get("why_viral", ""))
            if st.button("Use this idea", key=f"use{i}"):
                ss.topic, ss.angle = idea["topic"], idea.get("angle", "")
                st.success("Saved — open tab 2 to make the video.")

# ---------------- Make video ----------------
with tabs[1]:
    topic = st.text_input("Topic", value=ss.get("topic", ""))
    angle = st.text_input("Point of view / hook (optional)", value=ss.get("angle", ""))
    kind = st.radio("Format", ["Full story video + Shorts/Reels/TikTok clips", "One quick Short"],
                    index=0 if s.get("mode", "story") == "story" else 1, horizontal=True)
    if kind.startswith("Full"):
        minutes = st.slider("Story length (minutes)", 4, 15, int(s.get("story_minutes", 9)))
        n_clips = st.slider("Clips to cut from it", 1, 6, 3)
    if st.button("🎥 Make it", type="primary", disabled=not topic):
        with st.status("Working... (a full story takes about 10-20 minutes)", expanded=True) as box:
            if kind.startswith("Full"):
                folder, clips = worker.make_story(topic, angle, s, say, minutes, n_clips)
                ss.last_clips = [str(c) for c in clips]
            else:
                folder = worker.make_one(topic, angle, s, say)
                ss.last_clips = []
            ss.last_folder = str(folder)
            box.update(label="Done!", state="complete")
    if ss.get("last_folder"):
        f = Path(ss.last_folder)
        c1, c2 = st.columns([1, 2])
        c1.video(str(f / "video.mp4"))
        if ss.get("last_clips"):
            cols = st.columns(len(ss.last_clips))
            for col, c in zip(cols, ss.last_clips):
                col.video(str(Path(c) / "video.mp4"))
                col.caption(json.loads((Path(c) / "metadata.json").read_text(encoding="utf-8"))["title"])
        meta = json.loads((f / "metadata.json").read_text(encoding="utf-8"))
        c2.subheader(meta["title"])
        c2.write(meta.get("description", ""))
        c2.caption(" ".join(meta.get("hashtags", [])))
        if (f / "marketing_plan.md").exists():
            with c2.expander("📈 Marketing plan", expanded=True):
                st.markdown((f / "marketing_plan.md").read_text(encoding="utf-8"))

# ---------------- Clips from long video ----------------
with tabs[2]:
    st.write("Upload one of your long videos. The app finds the best moments and cuts them into "
             "vertical clips with captions for Shorts, Reels and TikTok.")
    up = st.file_uploader("Your video", type=["mp4", "mov", "mkv", "webm"])
    n = st.slider("How many clips", 1, 6, 3)
    if up and st.button("✂ Make clips", type="primary"):
        src = OUTPUT / f"source_{up.name}"
        src.write_bytes(up.getbuffer())
        with st.status("Working...", expanded=True) as box:
            say("Listening to the video (transcribing)...")
            segments, words = editor.transcribe(src)
            say("Choosing the most viral moments...")
            picks = brain.pick_highlights(segments, n)
            for p in picks:
                say(f"Cutting: {p['title']}")
                folder = editor.cut_clip(src, float(p["start"]), float(p["end"]), words, s["language"], p["title"])
                meta = {"title": p["title"], "description": p.get("caption", ""), "tags": [], "hashtags": [],
                        "tiktok_caption": p.get("caption", ""), "reels_caption": p.get("caption", "")}
                (folder / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
                st.video(str(folder / "video.mp4"))
            box.update(label="Clips ready — post them from tab 4.", state="complete")

# ---------------- Post ----------------
with tabs[3]:
    folders = sorted([p for p in OUTPUT.iterdir() if (p / "video.mp4").exists()], reverse=True)
    if not folders:
        st.info("No videos yet. Make one in tab 2 or 3.")
    else:
        pick = st.selectbox("Video", folders, format_func=lambda p: p.name)
        meta = json.loads((pick / "metadata.json").read_text(encoding="utf-8"))
        st.video(str(pick / "video.mp4"))
        meta["title"] = st.text_input("Title", meta["title"])
        meta["description"] = st.text_area("Description", meta.get("description", ""))
        (pick / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        c1, c2 = st.columns(2)
        privacy = c1.selectbox("YouTube privacy", ["private", "unlisted", "public"],
                               index=["private", "unlisted", "public"].index(s["youtube_privacy"]))
        when = c2.text_input("Schedule (optional, UTC, e.g. 2026-12-10T17:00:00Z)")
        if meta.get("youtube_id"):
            st.success(f"Already on YouTube: https://youtube.com/shorts/{meta['youtube_id']}")
        if st.button("▶ Upload to YouTube", type="primary", disabled=not CLIENT_SECRET.exists()):
            with st.spinner("Uploading..."):
                vid = publish.upload_youtube(pick, privacy, when or None)
            st.success(f"Uploaded: https://youtube.com/shorts/{vid}")
        if not CLIENT_SECRET.exists():
            st.caption("Connect YouTube first (see README, step 3).")
        if st.button("📦 Prepare TikTok + Reels package"):
            out = publish.package_for_socials(pick)
            st.success(f"Ready in: {out}")
            st.code(meta.get("tiktok_caption", ""), language=None)

# ---------------- Comments & learning ----------------
with tabs[4]:
    mem = load_memory()
    if st.button("💬 Read my comments and learn", type="primary", disabled=not CLIENT_SECRET.exists()):
        with st.status("Reading...", expanded=True) as box:
            ss.learned = worker.learn(s, say)
            box.update(label="Done", state="complete")
        mem = load_memory()
    if ss.get("learned"):
        r = ss.learned
        st.info(r.get("summary", ""))
        if r.get("video_requests"):
            st.write("**Viewers are asking for:** " + ", ".join(r["video_requests"]))
        for rep in r.get("replies", []):
            c1, c2 = st.columns([4, 1])
            c1.write(f"↳ {rep['reply']}")
            if not s["auto_reply_comments"] and c2.button("Send", key=rep["comment_id"]):
                publish.reply(rep["comment_id"], rep["reply"])
                st.toast("Replied")
    st.subheader("What the worker has learned so far")
    for l in reversed(mem["lessons"]):
        st.write("✅ " + l)
    if not mem["lessons"]:
        st.caption("Nothing yet — it learns once your channel has videos with comments.")

# ---------------- Autopilot ----------------
with tabs[5]:
    st.write("One full shift of work: learn from comments → find trends → make "
             f"{s['videos_per_run']} video(s) → upload to YouTube ({s['youtube_privacy']}) → "
             "prepare TikTok/Reels packages.")
    if st.button("🚀 Run a full shift now", type="primary"):
        with st.status("Working...", expanded=True) as box:
            worker.autopilot(say)
            box.update(label="Shift finished", state="complete")
    st.caption("To run every day by itself, double-click schedule_daily.bat once.")
    st.subheader("Video history")
    st.dataframe(load_memory()["videos"][::-1], width="stretch")

# ---------------- Settings ----------------
with tabs[6]:
    with st.form("settings"):
        engines = {"gemini": "Gemini — free key (aistudio.google.com/apikey)",
                   "claude_code": "Claude Code — uses your Claude subscription",
                   "api": "Claude API — paid credits"}
        s["ai_engine"] = st.selectbox("AI brain", list(engines), format_func=engines.get,
                                      index=list(engines).index(s.get("ai_engine", "gemini")))
        s["gemini_api_key"] = st.text_input("Gemini API key (free)", s.get("gemini_api_key", ""), type="password")
        s["anthropic_api_key"] = st.text_input("Claude API key (only for 'Claude API — paid')", s["anthropic_api_key"], type="password")
        s["pixabay_api_key"] = st.text_input("Pixabay API key — free stock videos (pixabay.com/api/docs)", s.get("pixabay_api_key", ""), type="password")
        s["pexels_api_key"] = st.text_input("Pexels API key (optional — Pexels has paused new keys)", s["pexels_api_key"], type="password")
        s["youtube_api_key"] = st.text_input("YouTube Data API key (optional, for trending list)", s["youtube_api_key"], type="password")
        s["channel_name"] = st.text_input("Channel name", s["channel_name"])
        s["niche"] = st.text_area("Channel niche / style", s["niche"])
        c1, c2, c3 = st.columns(3)
        s["language"] = c1.selectbox("Video language", ["en", "ar"], index=["en", "ar"].index(s["language"]))
        s["region"] = c2.text_input("Trends country (US, EG, GB...)", s["region"])
        s["videos_per_run"] = c3.number_input("Videos per autopilot run", 1, 5, int(s["videos_per_run"]))
        s["youtube_privacy"] = st.selectbox("Default YouTube privacy", ["private", "unlisted", "public"],
                                            index=["private", "unlisted", "public"].index(s["youtube_privacy"]))
        s["auto_reply_comments"] = st.checkbox("Let the worker reply to comments by itself", s["auto_reply_comments"])
        if st.form_submit_button("Save", type="primary"):
            save_settings(s)
            st.success("Saved")
    st.write("YouTube:", "✅ connected" if YT_TOKEN.exists() else
             ("🔑 client_secret.json found — first upload will open Google sign-in" if CLIENT_SECRET.exists()
              else "❌ not connected (README step 3)"))
    st.write(f"Videos folder: `{OUTPUT}`  ·  TikTok/Reels outbox: `{OUTBOX}`")

# ---------------- Image studio ----------------
with tabs[7]:
    from datetime import datetime

    from studio import media
    st.subheader("Create an image")
    prompt = st.text_area("Describe the picture", placeholder="A lighthouse keeper watching a storm, 1900s")
    c1, c2, c3 = st.columns(3)
    shape = c1.selectbox("Shape", ["Wide 16:9 (YouTube)", "Tall 9:16 (Shorts/Reels/TikTok)", "Square (Instagram)"])
    engine = c2.selectbox("Engine", ["AI painter (online, free)", "Real free photo (online)", "Offline art engine"])
    seed = c3.number_input("Variation #", 0, 9999, 1)
    w, h = {"Wide": (1920, 1080), "Tall": (1080, 1920), "Square": (1080, 1080)}[shape.split()[0]]
    if st.button("🎨 Create", type="primary", disabled=not prompt):
        folder = OUTPUT / "images"
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{datetime.now():%Y%m%d-%H%M%S}.jpg"
        with st.spinner("Creating... (the AI painter can take up to a minute when busy)"):
            if engine.startswith("AI"):
                res = media.ai_image(prompt, out, w, h, int(seed))
            elif engine.startswith("Real"):
                res = media.free_photo(prompt, folder, set(), out.name, w, h)
            else:
                from PIL import Image as _Img
                _Img.fromarray(media.art_frame(prompt, int(seed), w, h)).save(out, quality=93)
                res = out
        if res:
            st.image(str(res))
            st.success(f"Saved: {res}")
        else:
            st.error("Nothing found, or the AI painter is busy. Try again or pick another engine.")

    st.divider()
    st.subheader("Turn my photos into a video")
    ups = st.file_uploader("Pick photos (in order)", type=["jpg", "jpeg", "png"], accept_multiple_files=True)
    secs = st.slider("Seconds per photo", 2, 10, 4)
    vshape = st.radio("Video shape", ["Wide 16:9", "Tall 9:16"], horizontal=True)
    if st.button("🎞 Make slideshow video", disabled=not ups):
        with st.spinner("Building the video..."):
            vw, vh = (1920, 1080) if vshape.startswith("Wide") else (1080, 1920)
            res = editor.photos_to_video([u.getvalue() for u in ups], secs, vw, vh)
        st.video(str(res))
        st.success(f"Saved: {res}")
