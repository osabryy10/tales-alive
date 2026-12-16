"""Tales Alive phone app — a small mobile web app served from the laptop.
Open it on the iPhone and use Safari > Share > Add to Home Screen. Shows the schedule, your tasks with one-tap
posting, live channel stats and every video. Read-only: no keys or settings are ever shown here."""
import html
import json
import re
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import tornado.ioloop
import tornado.web

from .config import DATA, OUTBOX, OUTPUT, ROOT, YT_TOKEN, load_memory, load_settings

PORT = 8502
DONE_FILE = DATA / "phone_done.json"
STATUS_FILE = DATA / "status.json"
HISTORY_FILE = DATA / "stats_history.json"
POST_SLOTS = ["20:30", "22:00", "23:30", "01:00"]   # Cairo time = US lunch/afternoon/evening
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
# Cloud mode: the page is built as a static site on GitHub Pages and videos are served from the repo's "media" branch
import os  # noqa: E402
CLOUD = bool(os.environ.get("GITHUB_REPOSITORY"))
REPO = os.environ.get("GITHUB_REPOSITORY", "")
MEDIA_URL = f"https://raw.githubusercontent.com/{REPO}/media/" if CLOUD else "/outbox/"
MEDIA_DAYS = 5
RUN_URL = f"https://github.com/{REPO}/actions/workflows/daily.yml"
_cache = {"t": None, "data": None}
_jobs = {}


# ---------------- data ----------------
def _json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def when_made(name: str) -> datetime:
    m = re.match(r"(\d{8})-(\d{4,6})", name)
    try:
        return datetime.strptime(m.group(1) + m.group(2).ljust(6, "0"), "%Y%m%d%H%M%S")
    except Exception:  # noqa: BLE001
        return datetime.now()


def videos() -> list:
    out = []
    for f in sorted(OUTPUT.glob("2*/metadata.json"), reverse=True):
        m = _json(f, None)
        if not m or m.get("skip_upload") and not m.get("youtube_id"):
            continue
        kind = "clip" if m.get("parent") else ("story" if m.get("chapters") else "short")
        out.append({"name": f.parent.name, "meta": m, "kind": kind, "made": when_made(f.parent.name),
                    "thumb": (f.parent / "thumbnail.jpg").exists()})
    return out


def yt_data(ids: list):
    """Live numbers from YouTube, cached 10 minutes. Also keeps one snapshot per day for the growth chart."""
    if _cache["t"] and datetime.now() - _cache["t"] < timedelta(minutes=10):
        return _cache["data"]
    try:
        from .publish import youtube
        yt = youtube()
        ch = yt.channels().list(part="statistics", mine=True).execute()["items"][0]["statistics"]
        vids = {}
        for i in range(0, len(ids), 50):
            for v in yt.videos().list(part="statistics,status", id=",".join(ids[i:i + 50])).execute().get("items", []):
                st = v["statistics"]
                vids[v["id"]] = {"views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                                 "comments": int(st.get("commentCount", 0)), "privacy": v["status"]["privacyStatus"]}
        hist = _json(HISTORY_FILE, {})
        hist[datetime.now().strftime("%Y-%m-%d")] = {"subs": int(ch.get("subscriberCount", 0)),
                                                     "views": int(ch.get("viewCount", 0))}
        HISTORY_FILE.write_text(json.dumps(hist, indent=1), encoding="utf-8")
        data = (True, ch, vids, "")
    except Exception as e:  # noqa: BLE001
        data = (False, {}, {}, str(e))
    _cache.update(t=datetime.now(), data=data)
    return data


def film_plan() -> dict | None:
    return _json(DATA / "film.json", None)


def film_day(plan: dict) -> str:
    return f"{max(datetime.fromisoformat(plan['due']), datetime.now()):%A %d %b} at 7:30 PM"


def film_html() -> str:
    """This week's film: the next five scenes to make in Google Flow, filled in live on the phone."""
    plan = film_plan()
    if not plan:
        return ""
    from .film import ENOUGH, PER_DAY, flow_text
    shots = [{"n": x["n"], "line": x["line"], "prompt": x["prompt"]} for x in plan["scenes"] if x["kind"] == "clip"]
    data = {"id": plan["id"], "box": load_settings().get("film_box", ""), "per": PER_DAY, "shots": shots,
            "need": -(-len(shots) * ENOUGH // 1), "text": flow_text([{"n": "@", "prompt": "@"}]).split("VIDEO @")[0]}
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return (f'<h2>This week\'s film</h2><div class="card"><div class="t">{_e(plan["title"])}</div>'
            f'<div class="m" id="fcount">Checking which scenes are in...</div><div class="bar" id="fbar" style="width:0"></div>'
            f'</div><div id="film"></div><script>const FILM={blob}</script>')


def next_run() -> str:
    if CLOUD and (plan := film_plan()):
        return film_day(plan)
    if CLOUD:
        n = datetime.now().replace(hour=19, minute=30, second=0, microsecond=0)
        return ("Today at 7:30 PM" if datetime.now() < n else "Tomorrow at 7:30 PM") + " (cloud)"
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", "Tales Alive Autopilot", "/FO", "LIST"],
                           capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
        raw = next(l for l in r.splitlines() if l.startswith("Next Run Time")).split(":", 1)[1].strip()
        for fmt in ("%d-%b-%y %I:%M:%S %p", "%m/%d/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M:%S"):
            try:
                d = datetime.strptime(raw, fmt)
                day = "Today" if d.date() == datetime.now().date() else d.strftime("%a %d %b")
                return f"{day} at {d:%I:%M %p}".replace(" 0", " ")
            except ValueError:
                continue
        return raw
    except Exception:  # noqa: BLE001
        return "Not scheduled"


# ---------------- actions (Fix-it buttons) ----------------
def _bg(name: str, args: list):
    if _jobs.get(name) and _jobs[name].poll() is None:
        return
    _jobs[name] = subprocess.Popen(args, cwd=str(ROOT), creationflags=0x08000000,
                                   stdout=open(DATA / f"{name}_log.txt", "a"), stderr=subprocess.STDOUT)


def action(what: str) -> str:
    if what == "run":
        _bg("autopilot", [PY, "-m", "studio.worker"])
        return "A new story is being made now. It takes about 20–30 minutes."
    if what == "upload":
        _bg("upload", [PY, "-c", "from studio.worker import upload_pending; upload_pending()"])
        _cache["t"] = None
        return "Uploading the waiting videos to YouTube."
    if what == "reconnect":
        # opens Google's sign-in on the laptop screen; after "Allow" the app is connected again
        _bg("reconnect", [PY, "connect_youtube.py", "--open"])
        _cache["t"] = None
        return "Google's sign-in page is opening on the laptop. Click Continue, then Allow there."
    return "Unknown action"


# ---------------- tasks ----------------
def tasks(yt_ok: bool, yt_err: str, stats: dict, vids: list) -> list:
    done = _json(DONE_FILE, {})
    status = _json(STATUS_FILE, {})
    out = []
    if not YT_TOKEN.exists() or not yt_ok:
        out.append({"type": "fix", "icon": "🔌", "title": "YouTube is disconnected",
                    "text": "New videos are still made, but can't be uploaded until you reconnect.",
                    "button": "Reconnect now", "action": "reconnect"})
    if status.get("state") == "error":
        out.append({"type": "fix", "icon": "⚠️", "title": "The last run failed",
                    "text": f"{status.get('finished', '')} — {status.get('error', '')[:160]}",
                    "button": "Try again now", "action": "run"})
    if status.get("state") == "running":
        out.append({"type": "info", "icon": "⏳", "title": "Making a new story right now",
                    "text": status.get("step", "")[:140]})
    waiting = [v for v in vids if not v["meta"].get("youtube_id") and v["made"] > datetime.now() - timedelta(days=7)]
    if waiting and yt_ok:
        out.append({"type": "fix", "icon": "⬆️", "title": f"{len(waiting)} videos waiting to upload",
                    "text": "They were made while YouTube was disconnected.", "button": "Upload them", "action": "upload"})
    for v in vids:
        vid = v["meta"].get("youtube_id")
        if vid and stats.get(vid, {}).get("privacy") == "private" and f"public:{vid}" not in done:
            out.append({"type": "public", "icon": "▶️", "title": "Make public on YouTube",
                        "text": v["meta"]["title"], "vid": vid, "key": f"public:{vid}",
                        "short": v["kind"] == "clip"})
    pkgs = sorted(OUTBOX.glob("*/tiktok_caption.txt"), key=lambda p: p.parent.name, reverse=True)
    for i, pkg in enumerate(pkgs):
        name = pkg.parent.name
        if CLOUD and when_made(name) < datetime.now() - timedelta(days=MEDIA_DAYS):
            continue   # older videos are no longer kept online
        made = when_made(name)
        day = made + timedelta(days=1 if made.hour >= 20 else 0)
        slot = POST_SLOTS[i % len(POST_SLOTS)]
        for app, cap_file in (("TikTok", "tiktok_caption.txt"), ("Instagram", "reels_caption.txt")):
            key = f"{app}:{name}"
            if key in done:
                continue
            cap = (pkg.parent / cap_file).read_text(encoding="utf-8") if (pkg.parent / cap_file).exists() else ""
            meta = _json(pkg.parent / "metadata.json", {})
            post_file = meta.get("post_file") or ("voice_only.mp4" if (pkg.parent / "voice_only.mp4").exists()
                                                  else "video.mp4")
            voice = post_file == "voice_only.mp4"
            out.append({"type": "post", "icon": "🎵" if app == "TikTok" else "📸", "app": app, "key": key,
                        "title": f"Post on {app}", "text": meta.get("title", name)[:80], "caption": cap,
                        "video": f"{MEDIA_URL}{name}/{post_file}",
                        "sounds": _json(pkg.parent / "trending_sounds.json", []) if voice else [],
                        "when": f"{day:%a %d %b} · {slot}",
                        "due": datetime.combine(day.date(), datetime.strptime(slot, "%H:%M").time())
                        + (timedelta(days=1) if slot < "12:00" else timedelta())})
    return out


# ---------------- page ----------------
CSS = """
:root{--bg:#0d0f14;--card:#171a22;--card2:#1f2330;--text:#f2f3f7;--muted:#9aa0b2;--gold:#ffc94d;--red:#ff5d5d;--green:#43d17a;--tiktok:#fe2c55;--ig:#c13584}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.4 -apple-system,BlinkMacSystemFont,'SF Pro Text',Segoe UI,Roboto,sans-serif;padding:env(safe-area-inset-top) 0 90px}
header{padding:18px 18px 6px;position:relative}
.reload{position:absolute;right:16px;top:16px;width:44px;height:44px;border-radius:50%;border:0;background:var(--card2);color:var(--gold);font-size:24px}
.reload.spin{animation:spin .8s linear infinite} @keyframes spin{to{transform:rotate(360deg)}}
#ptr{height:0;overflow:hidden;text-align:center;color:var(--muted);font-size:13px;transition:height .2s}
h1{margin:0;font-size:28px;letter-spacing:-.5px} h1 span{color:var(--gold)}
.sub{color:var(--muted);font-size:13px;margin-top:2px}
h2{font-size:13px;text-transform:uppercase;letter-spacing:1px;color:var(--muted);margin:22px 18px 8px}
.card{background:var(--card);border-radius:18px;margin:10px 14px;padding:16px;box-shadow:0 1px 0 #ffffff08 inset}
.row{display:flex;gap:12px;align-items:center} .row>div:last-child,.vid>div:last-child{min-width:0;flex:1}
.t,.m,.cap{overflow-wrap:anywhere} html,body{overflow-x:hidden}
.icon{font-size:26px;width:44px;height:44px;border-radius:12px;background:var(--card2);display:flex;align-items:center;justify-content:center;flex:none}
.t{font-weight:650} .m{color:var(--muted);font-size:14px;margin-top:2px}
.when{display:inline-block;background:#ffc94d22;color:var(--gold);border-radius:8px;padding:2px 8px;font-size:12px;margin-top:6px}
.btn{display:block;width:100%;border:0;border-radius:14px;padding:14px;font-size:17px;font-weight:650;margin-top:12px;color:#fff;background:#2b3040;text-align:center;text-decoration:none}
.btn.tiktok{background:var(--tiktok)} .btn.ig{background:linear-gradient(90deg,#f58529,#dd2a7b,#8134af)} .btn.yt{background:#ff0033}
.btn.gold{background:var(--gold);color:#111} .btn.ghost{background:transparent;border:1px solid #2f3445;color:var(--muted);font-weight:500;padding:11px}
.cap{background:var(--card2);border-radius:12px;padding:10px 12px;font-size:14px;color:#d7dae4;margin-top:10px;white-space:pre-wrap}
.hero{background:linear-gradient(135deg,#2a2210,#171a22 60%);border:1px solid #ffc94d33}
.big{font-size:22px;font-weight:700}
.stats{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin:10px 14px}
.stat{background:var(--card);border-radius:16px;padding:14px 10px;text-align:center}
.stat b{display:block;font-size:22px} .stat small{color:var(--muted);font-size:12px}
.vid{display:flex;gap:12px;align-items:center}
.vid img{width:112px;height:63px;object-fit:cover;border-radius:10px;background:#222;flex:none}
.pill{font-size:11px;border-radius:6px;padding:1px 6px;margin-right:4px;background:#2b3040;color:var(--muted)}
.pill.pub{background:#43d17a22;color:var(--green)} .pill.priv{background:#ff5d5d22;color:var(--red)}
.bar{height:8px;border-radius:4px;background:var(--gold);margin-top:6px}
nav{position:fixed;bottom:0;left:0;right:0;display:flex;background:#12141bee;backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);border-top:1px solid #ffffff12;padding:8px 0 calc(8px + env(safe-area-inset-bottom))}
nav a{flex:1;text-align:center;color:var(--muted);text-decoration:none;font-size:11px}
nav a div{font-size:23px} nav a.on{color:var(--gold)}
.page{display:none} .page.on{display:block}
.code{width:100%;padding:13px;border-radius:12px;border:1px solid #2f3445;background:var(--card2);color:var(--text);font-size:17px}
.empty{text-align:center;color:var(--muted);padding:30px}
.toast{position:fixed;left:14px;right:14px;bottom:96px;background:#2b3040;border-radius:14px;padding:14px;display:none;font-size:15px}
svg{width:100%;height:90px}
"""

JS = """
const blobs={};
function tab(n){document.querySelectorAll('.page').forEach(p=>p.classList.toggle('on',p.id==n));
 document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('on',a.dataset.p==n));localStorage.tab=n}
function toast(t){const e=document.getElementById('toast');e.textContent=t;e.style.display='block';setTimeout(()=>e.style.display='none',4500)}
function copy(t){try{navigator.clipboard.writeText(t)}catch(e){}
 const a=document.createElement('textarea');a.value=t;a.style.position='fixed';a.style.opacity=0;document.body.appendChild(a);a.select();
 try{document.execCommand('copy')}catch(e){};a.remove()}
async function prep(){for(const b of document.querySelectorAll('[data-video]')){const u=b.dataset.video;
 if(!blobs[u]){try{const r=await fetch(u);blobs[u]=new File([await r.blob()],'tales-alive.mp4',{type:'video/mp4'})}catch(e){}}
 document.querySelectorAll('[data-video="'+u+'"]').forEach(x=>{x.disabled=false;x.textContent=x.dataset.label})}}
async function post(btn){const f=blobs[btn.dataset.video];copy(btn.dataset.caption);
 if(f&&navigator.canShare&&navigator.canShare({files:[f]})){
  try{await navigator.share({files:[f]});toast('Caption copied ✓  In '+btn.dataset.app+': tap Next, long-press the caption box → Paste → Post');
   btn.nextElementSibling.style.display='block'}catch(e){}
 }else{window.location=btn.dataset.video;toast('Caption copied ✓ — the video is opening; tap Share → Save Video, then post it in '+btn.dataset.app)}}
function doneList(){try{return JSON.parse(localStorage.done||'[]')}catch(e){return[]}}
async function done(key,el){if(STATIC){const d=doneList();d.push(key);localStorage.done=JSON.stringify(d.slice(-300))}
 else{await fetch('/done',{method:'POST',body:key})}el.closest('.card').remove()}
async function act(a){if(STATIC){if(a=='reconnect'){toast('On the laptop, double-click “Reconnect YouTube” on the Desktop, then click Allow.')}
  else{toast('Opening the cloud — tap “Run workflow”, then the green Run workflow button.');setTimeout(()=>location=RUN_URL,1500)}return}
 const r=await fetch('/action/'+a,{method:'POST'});toast(await r.text())}
if(STATIC){const d=doneList();document.querySelectorAll('[data-key]').forEach(c=>{if(d.includes(c.dataset.key))c.remove()});
 const n=document.getElementById('left');if(n)n.textContent=document.querySelectorAll('#today [data-key]').length}
function reload(){document.getElementById('rl').classList.add('spin');
 location.replace(location.pathname+'?r='+Date.now())}   // skips the browser cache so the newest numbers show
let y0=null;window.addEventListener('touchstart',e=>{y0=window.scrollY==0?e.touches[0].clientY:null},{passive:true});
window.addEventListener('touchmove',e=>{if(y0===null)return;const d=e.touches[0].clientY-y0;
 document.getElementById('ptr').style.height=(d>70?34:0)+'px'},{passive:true});
window.addEventListener('touchend',e=>{const p=document.getElementById('ptr');if(y0!==null&&p.style.height=='34px'){p.textContent='Reloading…';reload()}y0=null});
tab(localStorage.tab||'today');setTimeout(prep,300);
const el=(t,c,x)=>{const e=document.createElement(t);e.className=c||'';if(x)e.textContent=x;return e};
const fbox=(m,n,b)=>fetch(FILM.box+'/'+FILM.id+(n?'/'+n:''),{method:m,body:b,headers:{Authorization:'Bearer '+(localStorage.film||'')}});
function ftext(l){return FILM.text.replace('Make 1 ','Make '+l.length+' ')+l.map(s=>'VIDEO '+s.n+': '+s.prompt).join(' ')}
async function film(){if(typeof FILM=='undefined')return;const box=document.getElementById('film'),cnt=document.getElementById('fcount');
 let r;try{r=localStorage.film?await fbox('GET'):{status:401}}catch(e){cnt.textContent='No connection. Pull down to try again.';return}
 box.replaceChildren();
 if(r.status==401){cnt.textContent='Type your film code once to unlock the scenes.';const c=el('div','card'),i=el('input','code'),b=el('button','btn gold','Unlock');
  i.placeholder='Film code';i.autocapitalize='none';i.autocomplete='off';
  b.onclick=()=>{localStorage.film=i.value.trim().toLowerCase();film().then(()=>{if(box.querySelector('.code'))toast('That code is not right, try again.')})};
  c.append(i,b);box.append(c);return}
 const got=await r.json(),have=new Set(got.map(g=>g.n)),ok=got.filter(g=>!g.skip).length;
 cnt.textContent=ok+' of '+FILM.shots.length+' scenes are in'+(ok>=FILM.need?' · enough for the film ✅':' · the film needs at least '+FILM.need);
 document.getElementById('fbar').style.width=ok/FILM.shots.length*100+'%';
 const next=FILM.shots.filter(s=>!have.has(s.n)).slice(0,FILM.per);
 if(!next.length){box.append(el('div','empty','🎉 All scenes are in'));return}
 const c=el('div','card hero'),b=el('button','btn gold','1. Copy these '+next.length+' scenes and open Flow');
 c.append(el('div','t','Next '+next.length+' scenes'),el('div','m','In Flow: paste, send, tap Approve (free credits only). When they are ready, download each one (720p) and add it below.'),b);
 b.onclick=()=>{copy(ftext(next));window.open('https://flow.google.com/','_blank')};box.append(c);
 for(const s of next){const k=el('div','card'),f=el('input'),a=el('button','btn','2. Add video '+s.n),x=el('button','btn ghost','Google blocked this one');
  k.append(el('div','t','Scene '+s.n),el('div','m',s.prompt.slice(0,170)+'…'),f,a,x);f.type='file';f.accept='video/*';f.style.display='none';
  a.onclick=()=>f.click();
  f.onchange=async()=>{const v=f.files[0];if(!v)return;a.disabled=true;a.textContent='Sending…';
   try{const q=await fbox('PUT',s.n,v);if(!q.ok)throw await q.text();a.textContent='✓ Scene '+s.n+' is in';x.remove();toast('Scene '+s.n+' is in ✓')}
   catch(e){a.disabled=false;a.textContent='2. Add video '+s.n;toast('Could not send it ('+(typeof e=='string'?e:'connection')+'). Try again.')}};
  x.onclick=async()=>{if((await fbox('PUT',s.n,new Blob([]))).ok)k.remove()};box.append(k)}}
film();
"""


def _e(s) -> str:
    return html.escape(str(s or ""))


def sounds_html(t: dict) -> str:
    if not t.get("sounds"):
        return ""
    rows = "".join(f"<div style='margin:4px 0'>🔥 <b>{_e(s.get('song'))}</b> — {_e(s.get('artist'))}"
                   f"<div class='m' style='font-size:12px'>{_e(s.get('why', ''))}</div></div>" for s in t["sounds"])
    return (f"<div class='cap' style='white-space:normal'><div class='t' style='font-size:14px'>🎶 Add a trending "
            f"song</div>{rows}<div class='m' style='font-size:12px;margin-top:6px'>In {t['app']}: tap "
            f"<b>Add sound</b>, search the song, set it to about 15% volume so the story voice stays clear.</div></div>")


def page() -> str:
    vids = videos()
    ids = [v["meta"]["youtube_id"] for v in vids if v["meta"].get("youtube_id")]
    yt_ok, ch, stats, yt_err = yt_data(ids)
    tl = tasks(yt_ok, yt_err, stats, vids)
    status = _json(STATUS_FILE, {})

    # ---- Today ----
    todo = [t for t in tl if t["type"] in ("post", "public")]
    today = [f"""<div class="card hero"><div class="m">Next film</div><div class="big">🎬 {_e(next_run())}</div>
      <div class="m" style="margin-top:6px">Last run: {_e(status.get('finished') or status.get('started') or 'not yet')}
      {' · ✅ OK' if status.get('state') == 'ok' else ''}</div>
      <div class="m">Tasks left: <b id="left" style="color:var(--gold)">{len(todo)}</b></div></div>"""]
    fixes = [t for t in tl if t["type"] in ("fix", "info")]
    if fixes:
        today.append("<h2>Needs attention</h2>")
        for t in fixes:
            btn = (f'<button class="btn gold" onclick="act(\'{t["action"]}\')">{_e(t["button"])}</button>'
                   if t.get("action") else "")
            today.append(f'<div class="card"><div class="row"><div class="icon">{t["icon"]}</div><div>'
                         f'<div class="t">{_e(t["title"])}</div><div class="m">{_e(t["text"])}</div></div></div>{btn}</div>')
    today.append(film_html())
    today.append("<h2>Post these</h2>")
    if not todo:
        today.append('<div class="empty">🎉 Nothing to do right now</div>')
    for t in todo:
        if t["type"] == "public":
            today.append(f"""<div class="card" data-key="{t['key']}"><div class="row"><div class="icon">{t['icon']}</div><div>
              <div class="t">{_e(t['title'])}</div><div class="m">{_e(t['text'])}</div></div></div>
              <a class="btn yt" href="https://studio.youtube.com/video/{t['vid']}/edit">Open in YouTube Studio</a>
              <div class="m" style="margin-top:8px">{"1. Scroll to <b>Related video</b> → choose the full story (this puts a "
                "“watch full video” link on the Short)<br>2. " if t.get('short') else ""}Tap <b>Visibility → Public → Save</b></div>
              <button class="btn ghost" onclick="done('{t['key']}',this)">✓ Done</button></div>""")
        else:
            cls = "tiktok" if t["app"] == "TikTok" else "ig"
            label = f"Post to {t['app']}"
            today.append(f"""<div class="card" data-key="{t['key']}"><div class="row"><div class="icon">{t['icon']}</div><div>
              <div class="t">{_e(t['title'])}</div><div class="m">{_e(t['text'])}</div>
              <span class="when">⏰ {_e(t['when'])}</span></div></div>
              <div class="cap">{_e(t['caption'])}</div>{sounds_html(t)}
              <button class="btn {cls}" disabled data-video="{t['video']}" data-label="{label}" data-app="{t['app']}"
                 data-caption="{_e(t['caption'])}" onclick="post(this)">Preparing video…</button>
              <button class="btn ghost" style="display:none" onclick="done('{t['key']}',this)">✓ I posted it</button>
              <button class="btn ghost" onclick="done('{t['key']}',this)">Skip</button></div>""")

    # ---- Stats ----
    st_html = []
    if not yt_ok:
        st_html.append('<div class="card"><div class="t">YouTube isn\'t connected</div>'
                       '<button class="btn gold" onclick="act(\'reconnect\')">Reconnect now</button></div>')
    else:
        st_html.append(f"""<div class="stats"><div class="stat"><b>{int(ch.get('subscriberCount', 0)):,}</b><small>Subscribers</small></div>
          <div class="stat"><b>{int(ch.get('viewCount', 0)):,}</b><small>Views</small></div>
          <div class="stat"><b>{ch.get('videoCount', 0)}</b><small>Videos</small></div></div>""")
        hist = sorted(_json(HISTORY_FILE, {}).items())[-30:]
        if len(hist) >= 2:
            mx = max(h["views"] for _, h in hist) or 1
            pts = " ".join(f"{i * 300 / (len(hist) - 1):.0f},{85 - h['views'] / mx * 80:.0f}" for i, (_, h) in enumerate(hist))
            gain = hist[-1][1]["views"] - hist[0][1]["views"]
            sg = hist[-1][1]["subs"] - hist[0][1]["subs"]
            st_html.append(f"""<h2>Growth · last {len(hist)} days</h2><div class="card"><div class="m">+{gain:,} views · +{sg:,} subscribers</div>
              <svg viewBox="0 0 300 90" preserveAspectRatio="none"><polyline points="{pts}" fill="none" stroke="#ffc94d" stroke-width="3"/></svg></div>""")
        rows = [(v, stats[v["meta"]["youtube_id"]]) for v in vids if v["meta"].get("youtube_id") in stats]
        if rows:
            stories = [s["views"] for v, s in rows if v["kind"] == "story"]
            shorts = [s["views"] for v, s in rows if v["kind"] != "story"]
            st_html.append(f"""<h2>Averages</h2><div class="stats" style="grid-template-columns:1fr 1fr">
              <div class="stat"><b>{sum(stories) // max(len(stories), 1):,}</b><small>views per story</small></div>
              <div class="stat"><b>{sum(shorts) // max(len(shorts), 1):,}</b><small>views per Short</small></div></div>""")
            top = sorted(rows, key=lambda r: -r[1]["views"])[:6]
            mx = max(top[0][1]["views"], 1)
            st_html.append("<h2>Best videos</h2>")
            for v, s in top:
                st_html.append(f"""<div class="card"><div class="t" style="font-size:15px">{_e(v['meta']['title'][:70])}</div>
                  <div class="m">{s['views']:,} views · {s['likes']} 👍 · {s['comments']} 💬</div>
                  <div class="bar" style="width:{max(4, s['views'] / mx * 100):.0f}%"></div></div>""")
        lessons = load_memory().get("lessons", [])[-5:]
        if lessons:
            st_html.append("<h2>What viewers taught the app</h2><div class='card'>" + "".join(
                f"<div class='m' style='margin:6px 0'>• {_e(l if isinstance(l, str) else l.get('lesson', l))}</div>"
                for l in reversed(lessons)) + "</div>")

    # ---- Videos ----
    v_html = []
    for v in vids[:40]:
        vid = v["meta"].get("youtube_id")
        s = stats.get(vid, {})
        pv = s.get("privacy")
        pill = (f'<span class="pill {"pub" if pv == "public" else "priv"}">{pv}</span>' if pv else
                '<span class="pill">not uploaded</span>')
        kind = {"story": "📖 Story", "clip": "✂️ Clip", "short": "⚡ Short"}[v["kind"]]
        img = f'<img src="output/{v["name"]}/thumbnail.jpg">' if v["thumb"] else '<img>'
        link = f' onclick="location=\'https://youtu.be/{vid}\'"' if vid else ""
        v_html.append(f"""<div class="card"{link}><div class="vid">{img}<div><div class="t" style="font-size:15px">{_e(v['meta']['title'][:64])}</div>
          <div class="m"><span class="pill">{kind}</span>{pill}</div>
          <div class="m">{v['made']:%a %d %b} {f"· {s.get('views', 0):,} views" if vid else ""}</div></div></div></div>""")
    if not v_html:
        v_html.append('<div class="empty">No videos yet</div>')

    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Tales Alive"><meta name="theme-color" content="#0d0f14">
<link rel="apple-touch-icon" href="icon.png"><link rel="manifest" href="manifest.json">
<title>Tales Alive</title><style>{CSS}</style></head><body>
<div id="ptr">↓ Release to reload</div>
<header><h1>Tales <span>Alive</span></h1><div class="sub">Updated {datetime.now():%a %d %b, %H:%M} · tap ↻ or pull down to reload</div>
<button class="reload" id="rl" onclick="reload()" aria-label="Reload">↻</button></header>
<div class="page" id="today">{''.join(today)}</div>
<div class="page" id="stats">{''.join(st_html)}</div>
<div class="page" id="videos"><h2>All videos</h2>{''.join(v_html)}
  <h2>Cloud</h2><div class="card"><div class="t">Check the film now</div><div class="m">Makes the film if its day has come and enough scenes are in.</div>
  <button class="btn gold" onclick="act('run')">Start now</button></div></div>
<div class="toast" id="toast"></div>
<nav><a data-p="today" onclick="tab('today')"><div>✅</div>Today</a><a data-p="stats" onclick="tab('stats')"><div>📊</div>Stats</a>
<a data-p="videos" onclick="tab('videos')"><div>🎞</div>Videos</a></nav>
<script>const STATIC={'true' if CLOUD else 'false'},RUN_URL="{RUN_URL}";{JS}</script></body></html>"""


# ---------------- server ----------------
class Main(tornado.web.RequestHandler):
    def get(self):
        self.set_header("Cache-Control", "no-store")
        self.write(page())


class Done(tornado.web.RequestHandler):
    def post(self):
        d = _json(DONE_FILE, {})
        d[self.request.body.decode()[:300]] = datetime.now().isoformat(timespec="minutes")
        DONE_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
        self.write("ok")


class Action(tornado.web.RequestHandler):
    def post(self, what):
        self.write(action(what))


class Manifest(tornado.web.RequestHandler):
    def get(self):
        self.set_header("Content-Type", "application/manifest+json")
        self.write(json.dumps({"name": "Tales Alive", "short_name": "Tales Alive", "display": "standalone",
                               "background_color": "#0d0f14", "theme_color": "#0d0f14",
                               "icons": [{"src": "icon.png", "sizes": "512x512", "type": "image/png"}]}))


def make_icon():
    icon = DATA / "icon.png"
    if icon.exists():
        return
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (512, 512), (13, 15, 20))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((40, 40, 472, 472), 90, fill=(30, 26, 14), outline=(255, 201, 77), width=10)
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/georgiab.ttf", 230)
    except OSError:
        f = ImageFont.load_default()
    d.text((256, 270), "TA", font=f, fill=(255, 201, 77), anchor="mm")
    im.save(icon)


def watch_and_notify():
    """Every 5 minutes on the laptop (every 30 minutes in the cloud) check what to tell the phone."""
    import time
    while True:
        check_and_notify()
        time.sleep(300)


def check_and_notify():
    """Phone notifications for posting times, problems, new uploads and milestones."""
    from .notify import send
    if True:
        try:
            vids = videos()
            ids = [v["meta"]["youtube_id"] for v in vids if v["meta"].get("youtube_id")]
            yt_ok, ch, stats, yt_err = yt_data(ids)
            now = datetime.now()
            for t in tasks(yt_ok, yt_err, stats, vids):
                if t["type"] == "post" and t["due"] <= now < t["due"] + timedelta(hours=3):
                    song = f" Song idea: {t['sounds'][0]['song']}." if t.get("sounds") else ""
                    send(f"⏰ Time to post on {t['app']}", f"{t['text']}\nVideo and caption are ready — one tap.{song}",
                         key="due:" + t["key"], priority=4, tags="bell")
                elif t["type"] == "public":
                    send("▶️ New video uploaded", f"{t['text']}\nTap to make it public on YouTube.",
                         key="pub:" + t["vid"], click=f"https://studio.youtube.com/video/{t['vid']}/edit")
                elif t["type"] == "fix" and t.get("action") == "reconnect":
                    send("🔌 YouTube disconnected", "Tap, then press Reconnect now.", key=f"disc:{now:%Y%m%d}",
                         priority=5, tags="warning")
            plan = film_plan()
            if plan and now.hour >= 22:   # the free Flow credits are back at 21:56
                from .film import PER_DAY, arrived
                left = sum(x["kind"] == "clip" for x in plan["scenes"]) - len(arrived(plan))
                if left > 0:
                    send("🎥 Today's film scenes", f"{min(left, PER_DAY)} scenes to make in Google Flow, {left} left for "
                         f"“{plan['title']}”. Tap to open the app.", key=f"film:{now:%Y%m%d}", priority=4, tags="clapper")
            subs = int(ch.get("subscriberCount", 0)) if yt_ok else 0
            for m in (10, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 25000, 50000, 100000):
                if subs >= m:
                    send(f"🎉 {m:,} subscribers!", f"Tales Alive just passed {m:,} subscribers.", key=f"subs:{m}",
                         tags="tada")
            for vid, s in stats.items():
                for m in (1000, 10000, 100000, 1000000):
                    if s["views"] >= m:
                        title = next((v["meta"]["title"] for v in vids if v["meta"].get("youtube_id") == vid), "")
                        send(f"🔥 {m:,} views", title, key=f"views:{vid}:{m}", tags="fire",
                             click=f"https://youtu.be/{vid}")
        except Exception as e:  # noqa: BLE001
            print("notify:", e, flush=True)


def main():
    make_icon()
    threading.Thread(target=watch_and_notify, daemon=True).start()
    app = tornado.web.Application([
        (r"/", Main), (r"/done", Done), (r"/action/(\w+)", Action), (r"/manifest.json", Manifest),
        (r"/icon.png()", tornado.web.StaticFileHandler, {"path": str(DATA / "icon.png")}),
        (r"/outbox/(.*)", tornado.web.StaticFileHandler, {"path": str(OUTBOX)}),
        (r"/output/(.*)", tornado.web.StaticFileHandler, {"path": str(OUTPUT)}),
    ])
    app.listen(PORT, address="0.0.0.0")
    print(f"Tales Alive phone app on port {PORT}", flush=True)
    tornado.ioloop.IOLoop.current().start()


if __name__ == "__main__":
    main()
