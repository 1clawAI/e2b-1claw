"""A studio of agents that ships software together, collaborating on a 1Claw whiteboard.

    python python/examples/07_studio.py                     # the demo feature in projects/studio-demo
    python python/examples/07_studio.py path/to/feature.json
    --watch shows a live grid: one tile per sandbox, the agents working in parallel
    --keep leaves the shipped library in projects/studio-demo/out

Each "employee" is its own E2B sandbox with its own 1Claw identity and no keys. The engineers work in parallel,
locked to 1Claw only; a reviewer signs off; firing one employee revokes only its token. They coordinate on a
whiteboard that lives in 1Claw memory: the host (a human 1Claw key) gives each engineer a board (its own memory
namespace), posts its brief there, and each engineer reads the brief and posts its result back; the host reads every
board to assemble the record. Every entry is an audited memory write only the studio can see. If this org's agents
don't have memory enabled the whiteboard is skipped and the rest runs unchanged. The engineer agent is
agents/engineer.py; the reviewer reuses agents/pr_reviewer.py.
"""
import argparse
import concurrent.futures as cf
import json
import math
import os
import time
import urllib.error
import urllib.request
from contextlib import nullcontext
from pathlib import Path

from rich.columns import Columns
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from e2b_oneclaw import OneClaw
from e2b_oneclaw.brand import print_banner

ROOT = Path(__file__).resolve().parents[2]
API = "https://api.1claw.co"
REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]
con = Console()

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("feature", nargs="?", help="a feature.json (default: the demo feature)")
ap.add_argument("--watch", action="store_true", help="live grid: one tile per sandbox, the agents working in parallel")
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
    req = urllib.request.Request(f"{API}/v1/shroud/inspect-content", method="POST",
                                 data=json.dumps({"content": "hello"}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _board_auth():
    """The human 1Claw credential the host authenticates the whiteboard with (a 1ck_ key or a login session)."""
    if os.environ.get("ONECLAW_API_KEY"):
        return os.environ["ONECLAW_API_KEY"]
    try:
        return json.loads((Path.home() / ".config/1claw/config.json").read_text())["auth"]["token"]
    except Exception:
        return None


class Whiteboard:
    """The studio's shared record, kept in 1Claw agent memory. Each engineer gets a board (its own memory namespace)
    that only it and the studio host can touch: the host posts each engineer its brief, the engineer reads it and
    posts its result back, and the host reads every board to assemble the record. Every entry is an audited memory
    write. Best-effort: a studio whose agents have no memory still ships, just without the board.

    The natural fit is one shared namespace every member writes into. That path is blocked by a server-side bug
    (shared writes land under a nil agent id that violates the agent_memory foreign key and 500s), so the studio
    keeps a per-engineer board the host aggregates instead. See the README; the fix is filed with 1Claw."""

    def __init__(self, ns):
        self.ns, self.auth, self.live = ns, _board_auth(), False

    def _call(self, method, path, body=None):
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.auth}"}
        req = urllib.request.Request(f"{API}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}

    @property
    def enabled(self):
        return self.live

    def post(self, agent_id, key, value):
        """Post an entry to one engineer's board. The first entry that lands marks the board live."""
        if not self.auth:
            return
        try:
            self._call("PUT", f"/v1/agents/{agent_id}/memory/{self.ns}/{key}",
                       {"value": json.dumps(value), "tier": "durable"})
            self.live = True
        except (urllib.error.URLError, OSError, ValueError):
            pass  # best effort: this org's agents may have no memory enabled

    def read(self, agent_id):
        """Read one engineer's board."""
        if not self.auth:
            return []
        try:
            entries = self._call("GET", f"/v1/agents/{agent_id}/memory/{self.ns}").get("entries", [])
        except (urllib.error.URLError, OSError, ValueError):
            return []
        out = []
        for e in entries:
            v = e.get("value")
            try:
                v = json.loads(v) if isinstance(v, str) else v
            except ValueError:
                pass
            out.append({"key": e.get("key"), "value": v})
        return out


def start_engineer(oc, task, board_ns):
    """Hire one engineer: its own sandbox, locked to 1Claw only, with a board (its own 1Claw memory namespace)."""
    return oc.start(timeout=600, allow_out=[], envs={"ONECLAW_BOARD": board_ns},
                    memory_enabled=True, memory_namespaces=[board_ns],
                    metadata={"role": "engineer", "task": task["name"]}), task


def run_engineer(sbx, task, reporter):
    """Run the engineer agent: it reads the whiteboard, writes a function + test, runs it, posts its note."""
    built = {"name": task["name"], "ok": False, "error": "the engineer returned nothing"}

    def on_line(line):
        nonlocal built
        if line.startswith("RESULT "):
            built = json.loads(line[7:])
            return
        if line.startswith("STEP "):
            reporter.engineer_step(task["name"], sbx.oneclaw.name, json.loads(line[5:]))

    sbx.files.write("/home/user/task.json", json.dumps(task))
    sbx.files.write("/home/user/engineer.py", (ROOT / "agents/engineer.py").read_text())
    sbx.commands.run("python3 /home/user/engineer.py /home/user/task.json /home/user/out",
                     timeout=520, on_stdout=Lines(on_line))
    reporter.engineer_result(task["name"], built)
    return built


class Plain:
    """Prints each event as a line, in order — the default view."""

    def hire(self, task, ident): pass

    def board(self, ns, enabled):
        con.print(f"  [dim]whiteboard[/] {ns} [dim]· 1Claw agent memory, only the studio can read it; every post audited[/]"
                  if enabled else "  [dim]whiteboard skipped (this org's agents have no memory enabled); shipping without it[/]")

    def engineer_step(self, task, ident, s):
        who = f"[bold]{task}[/] [dim]({ident})[/]"
        if s["kind"] == "screened" and s.get("withheld"):
            for w in s["withheld"]:
                con.print(f"  [bold red]⛔ 1Claw withheld[/] the {w['what']} of {who}  [red]{w['why']}[/]")
        elif s["kind"] == "no_secrets":
            ok = len(s["secret_env_vars"]) == 0
            con.print(f"  [green]✓[/] {who} started, "
                      + ("[green]no secrets in its sandbox[/]" if ok
                         else f"[bold red]secrets present: {', '.join(s['secret_env_vars'])}[/]"))
        elif s["kind"] == "board_seen":
            con.print(f"  [dim]📋 {who} read the whiteboard: {', '.join(n for n in s['notes'] if n) or '(empty)'}[/]")
        elif s["kind"] == "posted":
            con.print(f"  [dim]📋 {who} posted its result to the whiteboard[/]")
        elif s["kind"] == "tested":
            mark = "[green]✓[/]" if s["passed"] else "[bold red]✗[/]"
            con.print(f"  {mark} {who} wrote its function and {'its test passes' if s['passed'] else 'its test fails'}")
        elif s["kind"] == "retry":
            con.print(f"  [dim]{task}: model call retried ({str(s['reason'])[:60]}…)[/]")

    def engineer_result(self, task, result): pass

    def studio(self, hired):
        con.print("\n  [bold]the studio[/]")
        for sbx, task in hired:
            con.print(f"  [dim]·[/] {task['name']} [dim]→ 1Claw agent[/] {sbx.oneclaw.name} [dim]· 1Claw-only egress · no keys[/]")

    def reviewer_start(self, ident):
        con.print("\n  [bold]review[/]")
        con.print(f"  [dim]reviewer[/] {ident} [dim]· may reach: 1Claw, package registries[/]")

    def reviewer_step(self, s):
        if s["kind"] == "screened":
            con.print(f"  [green]✓[/] 1Claw screened {s['checked']} parts of the studio's work")
            for w in s.get("withheld", []):
                con.print(f"  [bold red]⛔ withheld[/] {w['what']}  [red]{w['why']}[/]")
        elif s["kind"] == "tests":
            if s["ran"]:
                con.print("  [green]✓ full test suite passes[/]" if s["passed"] else "  [bold red]✗ test suite fails[/]")
            else:
                con.print(f"  [dim]tests: {s['output']}[/]")

    def reviewer_result(self, review): pass

    def whiteboard(self, boards): pass  # the Plain view already streamed every post


# Phase → (progress, label, colour). Engineers announce phases in this order; the board/build gap is animated.
PHASES = {
    "starting": (0.05, "starting", "dim"),
    "screened": (0.12, "screened", "yellow"),
    "secured": (0.22, "no keys · secured", "green"),
    "reading": (0.35, "reading brief", "cyan"),
    "building": (0.55, "building…", "cyan"),
    "tests_pass": (0.92, "tests pass", "green"),
    "tests_fail": (0.92, "tests fail", "red"),
    "posted": (1.0, "posted to board", "green"),
}


class Dashboard:
    """A live grid: one tile per sandbox, the studio's agents working in parallel. Rendered by rich.Live."""

    def __init__(self, product, request, hired, board_ns):
        self.product, self.request, self.board_ns, self.board_on = product, request, board_ns, False
        self.reviewer = None  # (ident, phase, detail)
        self.t = {task["name"]: {"ident": sbx.oneclaw.name, "phase": "starting", "withheld": [], "secrets": None,
                                 "since": time.monotonic(), "module_file": None}
                  for sbx, task in hired}

    # ---- event sink (same interface as Plain) ----
    def hire(self, task, ident): pass

    def board(self, ns, enabled):
        self.board_ns, self.board_on = ns, enabled

    def engineer_step(self, task, ident, s):
        st = self.t[task]
        k = s["kind"]
        if k == "screened":
            st["withheld"] = [w["what"] for w in s.get("withheld", [])]
            if st["phase"] == "starting":
                st["phase"] = "screened"
        elif k == "no_secrets":
            st["secrets"] = s["secret_env_vars"]
            st["phase"] = "secured"
        elif k == "board_seen":
            st["phase"], st["since"] = "reading", time.monotonic()
        elif k == "retry":
            st["since"] = time.monotonic()  # keep the build bar honest across a retry
        elif k == "tested":
            st["phase"] = "tests_pass" if s["passed"] else "tests_fail"
        elif k == "posted":
            if st["phase"] in ("tests_pass", "tests_fail"):
                st["phase"] = "posted"

    def engineer_result(self, task, result):
        self.t[task]["module_file"] = result.get("module_file")

    def studio(self, hired): pass

    def reviewer_start(self, ident):
        self.reviewer = [ident, "screening the studio's work", ""]

    def reviewer_step(self, s):
        if not self.reviewer:
            return
        if s["kind"] == "screened":
            self.reviewer[1] = f"screened {s['checked']} parts"
        elif s["kind"] == "tests" and s["ran"]:
            self.reviewer[1] = "full test suite passes" if s["passed"] else "test suite fails"

    def reviewer_result(self, review):
        if self.reviewer and review:
            self.reviewer[2] = review["verdict"].replace("_", " ")

    def whiteboard(self, boards): pass

    # ---- rendering ----
    def _bar(self, st):
        prog, _, colour = PHASES[st["phase"]]
        if st["phase"] == "building":  # asymptotic crawl toward the next phase while the model works
            prog = 0.35 + 0.5 * (1 - math.exp(-(time.monotonic() - st["since"]) / 7))
        filled = max(0, min(10, round(prog * 10)))
        return Text("▓" * filled, style=colour) + Text("░" * (10 - filled), style="dim")

    def _tile(self, task, st):
        _, label, colour = PHASES[st["phase"]]
        if st["phase"] == "building":
            label = "building" + "." * (1 + int(time.monotonic() * 2) % 3)
        done = st["phase"] in ("posted", "tests_fail")
        border = {"green": "green", "red": "red", "cyan": "cyan", "yellow": "yellow"}.get(colour, "dim") if done or st["phase"] == "building" else "dim"
        body = Text()
        body.append(f"{st['ident']}\n", style="dim")
        if st["withheld"]:
            body.append(f"⛔ withheld: {', '.join(st['withheld'])}\n", style="red")
        elif st["secrets"] == []:
            body.append("1Claw-only · no keys\n", style="green")
        else:
            body.append("1Claw-only egress\n", style="dim")
        tick = "✓ " if st["phase"] in ("tests_pass", "posted") else ("✗ " if st["phase"] == "tests_fail" else "▸ ")
        body.append(tick + label + "\n", style=colour)
        body.append_text(self._bar(st))
        return Panel(body, title=f"[bold]{task}[/]", border_style=border, padding=(0, 1))

    def __rich__(self):
        live = sum(1 for st in self.t.values() if st["phase"] not in ("posted", "tests_fail"))
        head = Text()
        head.append(f"  1CLAW STUDIO · {self.product}", style="bold")
        head.append(f"        ● {live} engineer{'s' if live != 1 else ''} working\n", style="cyan" if live else "dim")
        head.append(f"  {self.request}\n", style="dim")
        tiles = Columns([self._tile(name, st) for name, st in self.t.items()], equal=True, expand=True)
        rows = []
        for name, st in self.t.items():
            brief = "briefed" if st["phase"] not in ("starting", "screened", "secured") else "…"
            colour = PHASES[st["phase"]][2]
            status = f"{st['phase'].replace('_', ' ')}" + (f" ({st['module_file']})" if st["module_file"] else "")
            rows.append(Text(f"   • {name:<12} {brief} → ", style="dim") + Text(status, style=colour))
        board_title = (f"  whiteboard {self.board_ns}  (1Claw memory · every entry audited)"
                       if self.board_on else "  whiteboard skipped (agents have no memory enabled)")
        parts = [head, tiles, Text(board_title, style="dim"), *rows]
        if self.reviewer:
            ident, detail, verdict = self.reviewer
            rt = Text(f"\n  review  {ident}  ", style="bold") + Text(detail, style="cyan")
            if verdict:
                rt += Text(f"  → {verdict}", style="bold")
            parts.append(rt)
        return Group(*parts)


print_banner(con, subtitle="example · a studio of agents shipping software on a 1Claw whiteboard")
spec = json.loads(Path(opts.feature).read_text() if opts.feature else (ROOT / "projects/studio-demo/feature.json").read_text())
con.print(f"  [dim]feature[/] “{spec['request']}”")
con.print(f"  [dim]the planner split it into[/] {len(spec['tasks'])} [dim]tasks, one engineer each, working in parallel[/]\n")

oc = OneClaw.from_env()
board = Whiteboard(f"studio-{int(time.time() * 1000):x}")
crew = []
review = None
try:
    # 1. Hire the engineers (parallel), each with a board (its own 1Claw memory namespace).
    with cf.ThreadPoolExecutor(max_workers=len(spec["tasks"])) as pool:
        hired = list(pool.map(lambda t: start_engineer(oc, t, board.ns), spec["tasks"]))
    crew = [sbx for sbx, _ in hired]

    reporter = Dashboard(spec["product"], spec["request"], hired, board.ns) if opts.watch else Plain()
    live = Live(reporter, console=con, auto_refresh=True, refresh_per_second=8) if opts.watch else nullcontext()

    def on_review(line):
        global review
        if line.startswith("REVIEW "):
            review = json.loads(line[7:])
        elif line.startswith("STEP "):
            reporter.reviewer_step(json.loads(line[5:]))

    with live:
        # Post each engineer its brief, then let the engineers work in parallel: read the brief, build, post back.
        for sbx, task in hired:
            board.post(sbx.oneclaw.agent_id, "brief",
                       {"by": "planner", "request": spec["request"], "task": task["name"], "signature": task.get("signature")})
        reporter.board(board.ns, board.enabled)

        with cf.ThreadPoolExecutor(max_workers=len(hired)) as pool:
            built = list(pool.map(lambda h: run_engineer(h[0], h[1], reporter), hired))
        reporter.studio(hired)

        shipped = [b for b in built if b.get("ok") and b.get("tests_passed")]
        failed = [b for b in built if not (b.get("ok") and b.get("tests_passed"))]

        # 2. Reviewer: its own sandbox, may reach the registries to run the whole suite. Reuses pr_reviewer.py.
        with oc.sandbox(timeout=900, allow_out=REGISTRIES) as sbx:
            reporter.reviewer_start(sbx.oneclaw.name)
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
        reporter.reviewer_result(review)

        # 3. Tell each engineer the outcome (an audited write), so its board holds the final record.
        if board.enabled:
            for sbx, _ in hired:
                board.post(sbx.oneclaw.agent_id, "shipped",
                           {"by": "studio", "shipped": [b["module_file"] for b in shipped],
                            "verdict": review["verdict"] if review else None})

    # 4. The streamed view already showed every post; the live grid shows the boards itself. Otherwise read them back.
    if board.enabled and not opts.watch:
        boards = [(task["name"], board.read(sbx.oneclaw.agent_id)) for sbx, task in hired]
        if any(notes for _, notes in boards):
            con.print("\n  [bold]the whiteboard[/] [dim](each engineer's board in 1Claw memory, every entry an audited write)[/]")
            for name, notes in boards:
                by_key = {n["key"]: (n["value"] or {}) for n in notes}
                note = by_key.get(f"note:{name}", {})
                brief = "briefed" if "brief" in by_key else "—"
                status = (f"{note['status']}" + (f" ({note['module_file']})" if note.get("module_file") else "")) if note.get("status") else "no result"
                con.print(f"  [dim]•[/] [bold]{name}[/]  [dim]{brief} → {status}[/]")

    # 5. Fire one employee: its token dies, the rest keep theirs. 1Claw's log told them apart all along.
    if len(crew) > 1:
        fired, kept = crew[0], crew[1]
        con.print("\n  [bold]offboarding[/] [dim](revocation is per identity)[/]")
        oc.stop(fired)
        crew.remove(fired)
        con.print(f"  [dim]fired[/] {fired.oneclaw.name}: token now answers [bold red]{status_from_outside(fired.oneclaw.token)}[/] [dim](revoked)[/]")
        con.print(f"  [dim]still employed[/] {kept.oneclaw.name}: token answers [green]{status_from_outside(kept.oneclaw.token)}[/]")

    # 6. Ship.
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
    # No board to tear down: each engineer's board lives in its own 1Claw memory and is deleted when the agent is.
    for sbx in crew:
        oc.stop(sbx)
