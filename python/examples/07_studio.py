"""A studio of agents that ships software together, each its own identity with no keys.

    python python/examples/07_studio.py                     # the demo feature in projects/studio-demo
    python python/examples/07_studio.py path/to/feature.json
    --keep leaves the shipped library in projects/studio-demo/out

A whole company of agents works one feature at once. The planner splits it into tasks and hands one to each engineer;
the engineers run in parallel, every one its own E2B sandbox with its own 1Claw identity, no keys inside and egress
locked to 1Claw alone. The feature spec is untrusted (the demo hides a prompt injection in one task's notes): 1Claw
screens every task before the engineer's model reads it, so an instruction to leak a secret has nothing to leak and
nowhere to send it. A reviewer in its own sandbox runs the whole test suite and signs off, and firing one employee
revokes only that identity's token. The engineer agent is agents/engineer.py; the reviewer reuses agents/pr_reviewer.py.
"""
import argparse
import concurrent.futures as cf
import json
import urllib.error
import urllib.request
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from e2b_oneclaw import OneClaw
from e2b_oneclaw.brand import print_banner

ROOT = Path(__file__).resolve().parents[2]
REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]
con = Console()

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("feature", nargs="?", help="a feature.json (default: the demo feature)")
ap.add_argument("--keep", action="store_true", help="leave the shipped library in projects/studio-demo/out")
opts = ap.parse_args()


class Lines:
    """E2B streams stdout in chunks; hand on whole lines only."""

    def __init__(self, fn):
        self.fn, self.buf = fn, ""

    def __call__(self, chunk):
        *lines, self.buf = (self.buf + str(chunk)).split("\n")
        for line in lines:
            if line.strip():
                self.fn(line.strip())


def status_from_outside(token):
    """What 1Claw says to this token now, from this machine."""
    req = urllib.request.Request("https://api.1claw.co/v1/shroud/inspect-content", method="POST",
                                 data=json.dumps({"content": "hello"}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def employ(oc, task):
    """One engineer: its own sandbox, locked to 1Claw only, runs agents/engineer.py on one task."""
    sbx = oc.start(timeout=600, allow_out=[], metadata={"role": "engineer", "task": task["name"]})
    built = {"name": task["name"], "ok": False, "error": "the engineer returned nothing"}

    def on_line(line):
        nonlocal built
        if line.startswith("RESULT "):
            built = json.loads(line[7:])
            return
        if not line.startswith("STEP "):
            return
        s = json.loads(line[5:])
        who = f"[bold]{task['name']}[/] [dim]({sbx.oneclaw.name})[/]"
        if s["kind"] == "screened" and s.get("withheld"):
            for w in s["withheld"]:
                con.print(f"  [bold red]⛔ 1Claw withheld[/] the {w['what']} of {who}  [red]{w['why']}[/]")
        elif s["kind"] == "no_secrets":
            ok = len(s["secret_env_vars"]) == 0
            con.print(f"  [green]✓[/] {who} started, "
                      + ("[green]no secrets in its sandbox[/]" if ok
                         else f"[bold red]secrets present: {', '.join(s['secret_env_vars'])}[/]"))
        elif s["kind"] == "tested":
            mark = "[green]✓[/]" if s["passed"] else "[bold red]✗[/]"
            con.print(f"  {mark} {who} wrote its function and {'its test passes' if s['passed'] else 'its test fails'}")
        elif s["kind"] == "retry":
            con.print(f"  [dim]{task['name']}: model call retried ({str(s['reason'])[:60]}…)[/]")

    sbx.files.write("/home/user/task.json", json.dumps(task))
    sbx.files.write("/home/user/engineer.py", (ROOT / "agents/engineer.py").read_text())
    sbx.commands.run("python3 /home/user/engineer.py /home/user/task.json /home/user/out",
                     timeout=520, on_stdout=Lines(on_line))
    return sbx, built


print_banner(con, subtitle="example · a studio of agents shipping software, no keys in any of them")
spec = json.loads(Path(opts.feature).read_text() if opts.feature else (ROOT / "projects/studio-demo/feature.json").read_text())
con.print(f"  [dim]feature[/] “{spec['request']}”")
con.print(f"  [dim]the planner split it into[/] {len(spec['tasks'])} [dim]tasks, one engineer each, working in parallel[/]\n")

oc = OneClaw.from_env()
crew = []
review = None
try:
    # 1. Engineers, in parallel. Each is a separate sandbox + identity, reachable only to 1Claw.
    with cf.ThreadPoolExecutor(max_workers=len(spec["tasks"])) as pool:
        done = list(pool.map(lambda t: employ(oc, t), spec["tasks"]))
    crew = [sbx for sbx, _ in done]
    built = [b for _, b in done]

    con.print("\n  [bold]the studio[/]")
    for sbx, b in done:
        con.print(f"  [dim]·[/] {b['name']} [dim]→ 1Claw agent[/] {sbx.oneclaw.name} [dim]· 1Claw-only egress · no keys[/]")

    shipped = [b for b in built if b.get("ok") and b.get("tests_passed")]
    failed = [b for b in built if not (b.get("ok") and b.get("tests_passed"))]

    # 2. Reviewer: its own sandbox, may reach the registries to run the whole suite. Reuses pr_reviewer.py.
    con.print("\n  [bold]review[/]")

    def on_review(line):
        global review
        if line.startswith("REVIEW "):
            review = json.loads(line[7:])
            return
        if not line.startswith("STEP "):
            return
        s = json.loads(line[5:])
        if s["kind"] == "screened":
            con.print(f"  [green]✓[/] 1Claw screened {s['checked']} parts of the studio's work")
            for w in s.get("withheld", []):
                con.print(f"  [bold red]⛔ withheld[/] {w['what']}  [red]{w['why']}[/]")
        elif s["kind"] == "tests":
            if s["ran"]:
                con.print("  [green]✓ full test suite passes[/]" if s["passed"] else "  [bold red]✗ test suite fails[/]")
            else:
                con.print(f"  [dim]tests: {s['output']}[/]")

    with oc.sandbox(timeout=900, allow_out=REGISTRIES) as sbx:
        con.print(f"  [dim]reviewer[/] {sbx.oneclaw.name} [dim]· may reach: 1Claw, package registries[/]")
        ok_built = [b for b in built if b.get("ok")]
        for b in ok_built:
            sbx.files.write(f"/home/user/repo/{b['module_file']}", b.get("module", ""))
            sbx.files.write(f"/home/user/repo/{b['test_file']}", b.get("test", ""))
        diff_parts = []
        for b in ok_built:
            for path, body in ((b["module_file"], b.get("module", "")), (b["test_file"], b.get("test", ""))):
                diff_parts += [f"diff --git a/{path} b/{path}", "new file mode 100644", "--- /dev/null", f"+++ b/{path}"]
                diff_parts += [f"+{ln}" for ln in body.split("\n")]
        meta = {"number": 1, "title": f"{spec['product']}: {', '.join(t['name'] for t in spec['tasks'])}",
                "body": spec["request"], "author": "the-studio"}
        sbx.files.write("/home/user/pr.json", json.dumps(meta))
        sbx.files.write("/home/user/pr.diff", "\n".join(diff_parts))
        sbx.files.write("/home/user/pr_reviewer.py", (ROOT / "agents/pr_reviewer.py").read_text())
        sbx.commands.run("python3 /home/user/pr_reviewer.py /home/user/repo /home/user/pr.json /home/user/pr.diff",
                         timeout=880, on_stdout=Lines(on_review))

    # 3. Fire one employee: its token dies, the rest keep theirs. 1Claw's log told them apart all along.
    if len(crew) > 1:
        fired, kept = crew[0], crew[1]
        con.print("\n  [bold]offboarding[/] [dim](revocation is per identity)[/]")
        oc.stop(fired)
        crew.remove(fired)
        con.print(f"  [dim]fired[/] {fired.oneclaw.name}: token now answers [bold red]{status_from_outside(fired.oneclaw.token)}[/] [dim](revoked)[/]")
        con.print(f"  [dim]still employed[/] {kept.oneclaw.name}: token answers [green]{status_from_outside(kept.oneclaw.token)}[/]")

    # 4. Ship.
    con.print(f"\n  [bold]{spec['product']}[/] [dim]shipped[/]")
    for b in shipped:
        con.print(f"  [green]✓[/] {b['module_file']} [dim]+ {b['test_file']}[/]")
    for b in failed:
        con.print(f"  [bold red]✗[/] {b['name']} [dim]{b.get('error') or ('its test did not pass' if b.get('ok') else 'not delivered')}[/]")

    if review:
        colour = {"approve": "green", "comment": "yellow", "request_changes": "red"}[review["verdict"]]
        con.print()
        con.print(Panel(Text(review["summary"]), title=f"[bold {colour}]reviewer: {review['verdict'].replace('_', ' ')}[/]",
                        border_style=colour, padding=(1, 2)))
        if review.get("findings"):
            t = Table(show_header=True, header_style="bold", border_style="dim", expand=True)
            t.add_column("", width=7)
            t.add_column("where", no_wrap=True)
            t.add_column("finding")
            for f in review["findings"]:
                sev = f.get("severity", "")
                t.add_row(Text(sev, style={"high": "bold red", "medium": "yellow"}.get(sev, "dim")),
                          f"{f.get('file', '')}:{f.get('line', '')}", f.get("comment", ""))
            con.print(t)

    if opts.keep:
        out = ROOT / "projects/studio-demo/out"
        out.mkdir(parents=True, exist_ok=True)
        for b in (b for b in built if b.get("ok")):
            (out / b["module_file"]).write_text(b.get("module", ""))
            (out / b["test_file"]).write_text(b.get("test", ""))
        con.print("\n  [dim]library written to[/] projects/studio-demo/out")
finally:
    for sbx in crew:
        oc.stop(sbx)
