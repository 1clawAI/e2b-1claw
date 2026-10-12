"""Download the launch video's music and sound effects (listed in assets.json) into this folder.

They are Mixkit assets under Mixkit's free licences; they are fetched rather than committed because those licences
do not allow redistributing the files themselves."""
import json
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
assets = json.loads((HERE / "assets.json").read_text())
for group in ("music", "sfx"):
    for name, a in assets[group].items():
        out = HERE / group / f"{name}.mp3"
        out.parent.mkdir(exist_ok=True)
        if not out.exists():
            req = urllib.request.Request(a["url"], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                out.write_bytes(r.read())
        print(f"{group}/{name}.mp3  {a['title']}")
