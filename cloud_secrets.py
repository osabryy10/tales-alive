"""Sends the app's keys to GitHub's encrypted secrets (they never go into the code).
  python cloud_secrets.py            -> all keys (first setup) and switches the cloud schedule on
  python cloud_secrets.py reconnect  -> signs in to YouTube again, then updates only the YouTube key"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).absolute().parent
DATA = ROOT / "data"
REPO = "osabryy10/tales-alive"
GH = r"C:\Program Files\GitHub CLI\gh.exe"
PHONE_URL = "https://osabryy10.github.io/tales-alive/"


def put(name: str, value: str):
    r = subprocess.run([GH, "secret", "set", name, "-R", REPO], input=value.encode("utf-8"), capture_output=True)
    print(("OK   " if r.returncode == 0 else "FAIL ") + name, r.stderr.decode(errors="ignore").strip()[:200])


if len(sys.argv) > 1 and sys.argv[1] == "settings-only":
    s = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    put("TALES_SECRETS", json.dumps(s, ensure_ascii=False))
elif len(sys.argv) > 1 and sys.argv[1] == "reconnect":
    subprocess.run([str(ROOT / ".venv" / "Scripts" / "python.exe"), "connect_youtube.py"], cwd=ROOT, check=True)
    put("YT_TOKEN", (DATA / "youtube_token.json").read_text(encoding="utf-8"))
else:
    s = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    s["phone_url"] = PHONE_URL
    (DATA / "settings.json").write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    put("TALES_SECRETS", json.dumps(s, ensure_ascii=False))
    put("YT_TOKEN", (DATA / "youtube_token.json").read_text(encoding="utf-8"))
    put("CLIENT_SECRET", (DATA / "client_secret.json").read_text(encoding="utf-8"))
    for wf in ("daily.yml", "tick.yml"):
        subprocess.run([GH, "workflow", "enable", wf, "-R", REPO])
print("\nAll done — you can close this window.")
