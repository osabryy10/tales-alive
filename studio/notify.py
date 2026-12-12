"""Phone notifications through the free ntfy app (App Store: "ntfy"). The app subscribes to a private random
topic; the laptop posts short messages to it. Only video titles and status lines are ever sent."""
import json
import secrets

import requests

from .config import DATA, load_settings, save_settings

SENT = DATA / "notified.json"


def topic() -> str:
    s = load_settings()
    if not s.get("ntfy_topic"):
        s["ntfy_topic"] = "talesalive-" + secrets.token_hex(8)
        save_settings(s)
    return s["ntfy_topic"]


def send(title: str, message: str, key: str = "", priority: int = 3, click: str = "", tags: str = "") -> bool:
    """Sends one notification. With a key, the same notification is never sent twice."""
    sent = json.loads(SENT.read_text(encoding="utf-8")) if SENT.exists() else {}
    if key and key in sent:
        return False
    s = load_settings()
    click = click or s.get("phone_url", "")
    headers = {"Title": title.encode("utf-8"), "Priority": str(priority)}
    if click:
        headers["Click"] = click
    if tags:
        headers["Tags"] = tags
    try:
        r = requests.post(f"https://ntfy.sh/{topic()}", data=message.encode("utf-8"), headers=headers, timeout=20)
        ok = r.ok
    except Exception:  # noqa: BLE001
        ok = False
    if ok and key:
        sent[key] = 1
        SENT.write_text(json.dumps(dict(list(sent.items())[-500:]), indent=0), encoding="utf-8")
    return ok
