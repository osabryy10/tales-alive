"""Uploads the clip box (cloud/clips_worker.js) and keeps its address and code in data/settings.json."""
import json, secrets
from pathlib import Path
import requests
ROOT = Path(__file__).absolute().parent.parent
F = ROOT / "data/settings.json"
s = json.loads(F.read_text(encoding="utf-8"))
A = f"https://api.cloudflare.com/client/v4/accounts/{s['cf_account_id']}"
H = {"Authorization": "Bearer " + (ROOT / "data/cf_workers_token.txt").read_text().strip()}
ns = {n["title"]: n["id"] for n in requests.get(A + "/storage/kv/namespaces?per_page=100", headers=H, timeout=30).json()["result"]}
kv = ns.get("tales_clips") or requests.post(A + "/storage/kv/namespaces", headers=H, json={"title": "tales_clips"}, timeout=30).json()["result"]["id"]
if not s.get("film_key"):   # 12 easy characters, no look-alikes
    s["film_key"] = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(12))
sub = requests.get(A + "/workers/subdomain", headers=H, timeout=30).json()["result"]["subdomain"]
s["film_box"] = f"https://tales-alive-clips.{sub}.workers.dev"
meta = {"main_module": "worker.js", "compatibility_date": "2025-01-01", "bindings": [
    {"type": "kv_namespace", "name": "CLIPS", "namespace_id": kv},
    {"type": "secret_text", "name": "FILM_KEY", "text": s["film_key"]}]}
r = requests.put(A + "/workers/scripts/tales-alive-clips", headers=H, timeout=60, files={
    "metadata": (None, json.dumps(meta), "application/json"),
    "worker.js": ("worker.js", (ROOT / "cloud/clips_worker.js").read_bytes(), "application/javascript+module")})
print("upload", r.status_code, r.json().get("errors"))
r = requests.post(A + "/workers/scripts/tales-alive-clips/subdomain", headers=H, json={"enabled": True}, timeout=30)
print("address", r.status_code, r.json().get("errors"))
F.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
