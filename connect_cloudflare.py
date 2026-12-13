"""Small window: paste your Cloudflare Account ID and Workers AI token. They are saved on this laptop and sent
to GitHub's encrypted secrets (never into the code), then a test picture is made to prove it works."""
import json
import subprocess
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).absolute().parent
SETTINGS = ROOT / "data" / "settings.json"


def save():
    acc, tok = acc_e.get().strip(), tok_e.get().strip()
    if not acc or not tok:
        status.config(text="Please paste both.", fg="#ff5d5d")
        return
    s = json.loads(SETTINGS.read_text(encoding="utf-8"))
    s.update(cf_account_id=acc, cf_api_token=tok)
    SETTINGS.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    status.config(text="Testing… (about 20 seconds)", fg="#ffc94d")
    root.update()
    test = subprocess.run([str(ROOT / ".venv" / "Scripts" / "python.exe"), "-c",
                           "from pathlib import Path; from studio.media import _cloudflare_image as c;"
                           "print('OK' if c('a lighthouse at dawn, photorealistic', Path('data/cf_test.jpg'),"
                           "1920,1080,1) else 'FAIL')"], cwd=ROOT, capture_output=True, text=True)
    if "OK" not in test.stdout:
        status.config(text="Cloudflare said no — check you copied both correctly.\n" + test.stdout[-200:],
                      fg="#ff5d5d")
        return
    r = subprocess.run([str(ROOT / ".venv" / "Scripts" / "python.exe"), "cloud_secrets.py", "settings-only"],
                       cwd=ROOT, capture_output=True, text=True)
    ok = "OK   TALES_SECRETS" in r.stdout
    status.config(text="✅ Connected! You can close this window." if ok else "Saved, but the cloud upload failed:\n"
                  + r.stdout[-200:], fg="#43d17a" if ok else "#ff5d5d")


root = tk.Tk()
root.title("Connect Cloudflare — Tales Alive")
root.configure(bg="#0d0f14", padx=24, pady=20)
for text, row in (("Account ID", 0), ("API token", 2)):
    tk.Label(root, text=text, bg="#0d0f14", fg="#f2f3f7", font=("Segoe UI", 11, "bold")).grid(row=row, sticky="w")
acc_e = tk.Entry(root, width=52, font=("Segoe UI", 11))
tok_e = tk.Entry(root, width=52, font=("Segoe UI", 11), show="•")
acc_e.grid(row=1, pady=(2, 12))
tok_e.grid(row=3, pady=(2, 12))
tk.Button(root, text="Connect", command=save, bg="#ffc94d", font=("Segoe UI", 11, "bold"), width=20).grid(row=4)
status = tk.Label(root, text="Right-click in a box → Paste (or Ctrl+V)", bg="#0d0f14", fg="#9aa0b2",
                  font=("Segoe UI", 10), wraplength=420, justify="left")
status.grid(row=5, pady=(12, 0))
root.mainloop()
