# Viral Studio — your AI channel worker

Double-click **start.bat**. The dashboard opens in your browser.

| Tab | What it does |
|---|---|
| 1 Trends & ideas | Pulls today's trends (Google Trends, Wikipedia most-read, Reddit TIL, YouTube trending) and picks the best video ideas |
| 2 Make a video | Writes the script, records an AI voice-over, adds stock footage + big captions, renders a 9:16 video, writes a go-viral marketing plan |
| 3 Clips from my video | Upload a long video; it transcribes it, picks the best moments, cuts vertical captioned clips |
| 4 Post | Uploads to YouTube (with title, tags, pinned comment, scheduling); prepares TikTok + Reels packages |
| 5 Comments & learning | Reads your comments + stats, saves lessons it follows in every future video, drafts or sends replies |
| 6 Autopilot | Does all of the above in one "shift". `schedule_daily.bat` makes it run every day by itself |

## Setup (one time)

1. **Claude API key** (writes scripts, plans, learns): console.anthropic.com → API keys. Pay-as-you-go; a video costs roughly a few US cents.
2. **Pexels key** (free stock videos): pexels.com/api. Without it, videos get plain coloured backgrounds.
3. **Connect YouTube**: console.cloud.google.com → new project → enable *YouTube Data API v3* →
   *OAuth consent screen* (External, add your Gmail as a test user) → *Credentials* → *OAuth client ID* →
   *Desktop app* → download JSON → rename to `client_secret.json` → put it in the `data` folder.
   The first upload opens a Google sign-in window.

Paste keys 1–2 in the ⚙ Settings tab.

## Good to know

- **YouTube uploads start private.** Google keeps videos uploaded through a new, unaudited API project private
  until the project passes Google's free API audit (support.google.com/youtube/contact/yt_api_form).
  Until then, open YouTube Studio and switch each video to Public (one click).
- **TikTok and Instagram** don't allow personal tools to auto-post without an approved developer app
  (TikTok Content Posting API audit; Instagram needs a Business account + Meta app). So the app prepares a
  ready package in `outbox/` (video + caption) and you post it, or ask Claude to post it in Chrome for you.
- Everything it makes is in `output/`. What it has learned is in `data/memory.json`.
