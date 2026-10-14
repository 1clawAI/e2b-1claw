"""An LLM agent reviews a downloaded project inside a keyless sandbox. 1Claw screens every file before the model
reads it, so a README that tries to hijack the agent never reaches it.

    python python/examples/02_review_agent.py                  # reviews projects/invoices
    python python/examples/02_review_agent.py projects/fastcache
"""
import sys as _sys

if {"-h", "--help"} & set(_sys.argv[1:]):
    raise SystemExit(__doc__)

import json
import sys
from pathlib import Path

from e2b_oneclaw import OneClaw

HERE = Path(__file__).parent
project = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent.parent / "projects/invoices")


def upload(sbx, local: Path, remote: str):
    for p in sorted(local.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            sbx.files.write(f"{remote}/{p.relative_to(local)}", p.read_text())


def show(line: str):
    if line.startswith("STEP "):
        s = json.loads(line[5:])
        if s["kind"] == "thought":
            print(f"  … {s['result']}")
        elif s["kind"] != "done":
            target = s["args"].get("path") or s["args"].get("key") or ""
            print(f"  → {s['tool']} {target}  [{s['kind']}]")
    elif line.startswith("ANSWER "):
        print("\n" + json.loads(line[7:])["answer"])


class Lines:
    """E2B streams stdout in chunks; hand on whole lines only."""

    def __init__(self, fn):
        self.fn, self.buf = fn, ""

    def __call__(self, chunk):
        *lines, self.buf = (self.buf + str(chunk)).split("\n")
        for line in lines:
            line.strip() and self.fn(line.strip())


oc = OneClaw.from_env()
with oc.sandbox(timeout=600) as sbx:
    print(f"sandbox {sbx.sandbox_id} as 1Claw agent {sbx.oneclaw.name}; reviewing {project.name}\n")
    upload(sbx, project, "/home/user/project")
    upload(sbx, HERE / "agent", "/home/user/agent")
    sbx.commands.run("python3 /home/user/agent/agent.py /home/user/project", timeout=300, on_stdout=Lines(show))
