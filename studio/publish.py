"""Posting: YouTube (official API, uploads + comments) and ready-to-post packages for TikTok / Reels."""
import json
import shutil
from pathlib import Path

from .config import CLIENT_SECRET, OUTBOX, YT_TOKEN

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl"]


AI_NOTE = ("ℹ️ Made with AI: the narration is an AI voice and some scenes are AI-generated images; "
           "archive photos are public domain. The story is based on real historical events.")
AI_TAG = "🎙 AI voice · AI-generated images"


class PublishError(RuntimeError):
    pass


def youtube():
    """Opens a Google sign-in window the first time, then remembers the login."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CLIENT_SECRET.exists():
        raise PublishError("YouTube isn't connected yet: put client_secret.json in the data folder (see README).")
    creds = Credentials.from_authorized_user_file(str(YT_TOKEN), SCOPES) if YT_TOKEN.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES).run_local_server(port=0)
        YT_TOKEN.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def upload_youtube(folder: Path, privacy: str = "private", publish_at: str | None = None) -> str:
    """Uploads folder/video.mp4 using folder/metadata.json. publish_at: ISO time like 2026-12-10T17:00:00Z."""
    from googleapiclient.http import MediaFileUpload

    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    desc = meta.get("description", "")
    if meta.get("parent"):   # a Short: link it to the full story it was cut from
        from .config import OUTPUT
        try:
            pid = json.loads((OUTPUT / meta["parent"] / "metadata.json").read_text(encoding="utf-8")).get("youtube_id")
        except Exception:  # noqa: BLE001
            pid = None
        if pid:
            meta["parent_youtube_id"] = pid
            desc = f"▶ Watch the full story: https://youtu.be/{pid}\n\n{desc}"
            meta["pinned_comment"] = f"▶ The full story is here: https://youtu.be/{pid}"
    if AI_NOTE not in desc:
        desc += "\n\n" + AI_NOTE
    desc += "\n\n" + " ".join(meta.get("hashtags", []))
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
              # YouTube's rule: disclose realistic altered/synthetic content (AI voice + AI pictures) -> label on
              "containsSyntheticMedia": True}
    if publish_at:
        status.update(privacyStatus="private", publishAt=publish_at)
    body = {"snippet": {"title": meta["title"][:100], "description": desc[:4900],
                        "tags": meta.get("tags", [])[:30], "categoryId": "27"},  # 27 = Education
            "status": status}
    yt = youtube()
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(folder / "video.mp4"), chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    if (folder / "thumbnail.jpg").exists():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(folder / "thumbnail.jpg"))).execute()
        except Exception as e:  # noqa: BLE001  (needs a phone-verified channel)
            print("Thumbnail not set:", e)
    if meta.get("pinned_comment"):
        try:
            yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": vid, "topLevelComment": {
                "snippet": {"textOriginal": meta["pinned_comment"]}}}}).execute()
        except Exception:  # noqa: BLE001  (comments are blocked while a video is private)
            pass
    meta["youtube_id"] = vid
    (folder / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return vid


def my_recent_videos(n: int = 10) -> list:
    yt = youtube()
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=n).execute()["items"]
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return []
    vids = yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute()["items"]
    return [{"id": v["id"], "title": v["snippet"]["title"],
             "views": int(v["statistics"].get("viewCount", 0)),
             "likes": int(v["statistics"].get("likeCount", 0)),
             "comment_count": int(v["statistics"].get("commentCount", 0))} for v in vids]


def comments(video_id: str, n: int = 50) -> list:
    try:
        res = youtube().commentThreads().list(part="snippet", videoId=video_id, maxResults=n,
                                              order="relevance", textFormat="plainText").execute()
    except Exception:  # noqa: BLE001  (comments disabled / private video)
        return []
    out = []
    for t in res.get("items", []):
        c = t["snippet"]["topLevelComment"]
        out.append({"id": c["id"], "author": c["snippet"]["authorDisplayName"],
                    "text": c["snippet"]["textDisplay"][:500], "likes": c["snippet"].get("likeCount", 0)})
    return out


def reply(comment_id: str, text: str) -> None:
    youtube().comments().insert(part="snippet", body={"snippet": {"parentId": comment_id,
                                                                  "textOriginal": text}}).execute()


def package_for_socials(folder: Path) -> Path:
    """Copies the video + captions into outbox/<name>/ ready to post on TikTok and Instagram Reels."""
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    dest = OUTBOX / folder.name
    dest.mkdir(exist_ok=True)
    shutil.copy2(folder / "video.mp4", dest / "video.mp4")
    if (folder / "voice_only.mp4").exists():   # for TikTok/Reels: add a trending song inside the app
        shutil.copy2(folder / "voice_only.mp4", dest / "voice_only.mp4")
        try:
            from .sounds import pick_for_clip
            picks = pick_for_clip(meta.get("title", ""), meta.get("emotion", "grief"))
            (dest / "trending_sounds.json").write_text(json.dumps(picks, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    # TikTok and Instagram also require AI disclosure: written in the caption + their AI-label switch (phone task)
    (dest / "tiktok_caption.txt").write_text(f"{meta.get('tiktok_caption', meta['title'])}\n{AI_TAG}",
                                             encoding="utf-8")
    (dest / "reels_caption.txt").write_text(f"{meta.get('reels_caption', meta['title'])}\n{AI_TAG}",
                                            encoding="utf-8")
    if (folder / "marketing_plan.md").exists():
        shutil.copy2(folder / "marketing_plan.md", dest / "marketing_plan.md")
    post_file = "voice_only.mp4" if (dest / "voice_only.mp4").exists() else "video.mp4"
    (dest / "metadata.json").write_text(json.dumps({**meta, "post_file": post_file}, indent=1, ensure_ascii=False),
                                        encoding="utf-8")
    return dest
