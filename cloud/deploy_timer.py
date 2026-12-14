"""Uploads the Cloudflare alarm clock (cloud/timer_worker.js) with its two schedules."""
import json, sys
from pathlib import Path
import requests
ROOT = Path(__file__).absolute().parent.parent
s = json.loads((ROOT / "data/settings.json").read_text(encoding="utf-8"))
acc = s["cf_account_id"]
cf = (ROOT / "data/cf_workers_token.txt").read_text().strip()
gh = (ROOT / "data/gh_timer_token.txt").read_text().strip()
base = f"https://api.cloudflare.com/client/v4/accounts/{acc}/workers/scripts/tales-alive-timer"
H = {"Authorization": f"Bearer {cf}"}
meta = {"main_module": "worker.js", "compatibility_date": "2025-01-01",
        "bindings": [{"type": "secret_text", "name": "GH_TOKEN", "text": gh}]}
r = requests.put(base, headers=H, files={
    "metadata": (None, json.dumps(meta), "application/json"),
    "worker.js": ("worker.js", (ROOT / "cloud/timer_worker.js").read_bytes(), "application/javascript+module")})
print("upload", r.status_code, r.json().get("errors"))
r = requests.put(base + "/schedules", headers=H, json=[{"cron": "30 17 * * *"}, {"cron": "*/30 * * * *"}])
print("schedules", r.status_code, r.json().get("result"), r.json().get("errors"))
