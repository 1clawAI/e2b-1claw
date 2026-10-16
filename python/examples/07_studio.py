"""A studio of agents that builds a program together, collaborating on a 1Claw whiteboard.

    python python/examples/07_studio.py                     # the demo feature in projects/maze-studio
    python python/examples/07_studio.py path/to/feature.json
    --watch shows a live grid: one tile per sandbox, the team working in parallel
    --keep leaves the shipped library in <project>/out

A real team, not a crowd. An **architect** decomposes the feature into modules with a dependency graph; the
**engineers** build them in dependency order, each in its own E2B sandbox with its own 1Claw identity and no keys,
building on the real source of the modules they depend on; an **integrator** wires the finished modules into a
working program and runs it; a **reviewer** signs off and can send one module back for a fix. Firing an employee
revokes only its token. They coordinate on a whiteboard in 1Claw memory (each agent a board only it and the host
can touch — every entry an audited write). The task text is untrusted and 1Claw screens it, so an instruction
smuggled into a module's notes is withheld before any model reads it. Agents: agents/architect.py,
agents/engineer.py, agents/integrator.py; the reviewer reuses agents/pr_reviewer.py.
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
DEFAULT_FEATURE = ROOT / "projects/maze-studio/feature.json"
con = Console()

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("feature", nargs="?", help="a feature.json (default: the maze demo)")
ap.add_argument("--watch", action="store_true", help="live grid: one tile per sandbox, the team working in parallel")
ap.add_argument("--keep", action="store_true", help="leave the shipped library in <project>/out")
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
    except (OSError, ValueError, KeyError):
        return None


class Whiteboard:
    """The studio's shared record, kept in 1Claw agent memory. Each agent gets a board (its own memory namespace)
    that only it and the studio host can touch: the host posts each agent its brief, the agent reads it and posts
    its result back, and the host reads every board to assemble the record. Every entry is an audited memory write.
    Best-effort: a studio whose agents have no memory still ships, just without the board.

    The natural fit is one shared namespace every member writes into. That path is blocked by a server-side bug
    (shared writes land under a nil agent id that violates the agent_memory foreign key and 500s), so the studio
    keeps a per-agent board the host aggregates instead. See the README; the fix is filed with 1Claw."""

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
        """Post an entry to one agent's board. The first entry that lands marks the board live."""
        if not self.auth:
            return
        try:
            self._call("PUT", f"/v1/agents/{agent_id}/memory/{self.ns}/{key}",
                       {"value": json.dumps(value), "tier": "durable"})
            self.live = True
        except (urllib.error.URLError, OSError, ValueError):
            pass  # best effort: this org's agents may have no memory enabled


# ── running an agent in a sandbox (the STEP/RESULT line protocol) ───────────────────────────────────────────────

def start_engineer(oc, task, board_ns):
    """Hire one engineer: its own sandbox, locked to 1Claw only, with a board (its own 1Claw memory namespace)."""
    return oc.start(timeout=600, allow_out=[], envs={"ONECLAW_BOARD": board_ns},
                    memory_enabled=True, memory_namespaces=[board_ns],
                    metadata={"role": "engineer", "task": task["name"]})


def run_engineer(sbx, task, reporter):
    """Run the engineer agent: it writes its module + test (building on any dependencies), runs it, posts its note."""
    built = {"name": task["name"], "ok": False, "error": "the engineer returned nothing"}

    def on_line(line):
        nonlocal built
        if line.startswith("RESULT "):
            built = json.loads(line[7:])
        elif line.startswith("STEP "):
            reporter.engineer_step(task["name"], sbx.oneclaw.name, json.loads(line[5:]))

    sbx.files.write("/home/user/task.json", json.dumps(task))
    sbx.files.write("/home/user/engineer.py", (ROOT / "agents/engineer.py").read_text())
    sbx.commands.run("python3 /home/user/engineer.py /home/user/task.json /home/user/out",
                     timeout=520, on_stdout=Lines(on_line))
    reporter.engineer_result(task["name"], built)
    return built


def run_architect(oc, feature, board, reporter):
    """The studio's first employee: decompose the feature into a module graph. Returns {ok, modules, integration}."""
    result = {}
    ident = {"name": "architect"}

    def on_line(line):
        if line.startswith("RESULT "):
            result.clear()
            result.update(json.loads(line[7:]))
        elif line.startswith("STEP "):
            reporter.architect_step(ident["name"], json.loads(line[5:]))

    with oc.sandbox(timeout=400, allow_out=[], envs={"ONECLAW_BOARD": board.ns},
                    memory_enabled=True, memory_namespaces=[board.ns],
                    metadata={"role": "architect"}) as sbx:
        ident["name"] = sbx.oneclaw.name
        reporter.architect_start(sbx.oneclaw.name)
        board.post(sbx.oneclaw.agent_id, "brief", {"by": "studio", "role": "architect", "request": feature["request"]})
        sbx.files.write("/home/user/feature.json", json.dumps(feature))
        sbx.files.write("/home/user/architect.py", (ROOT / "agents/architect.py").read_text())
        sbx.commands.run("python3 /home/user/architect.py /home/user/feature.json /home/user/out",
                         timeout=360, on_stdout=Lines(on_line))
    return result


def run_integrator(oc, modules_src, integration, driver, reporter):
    """Assemble the finished modules and run the end-to-end demo. Returns {ok, demo_output, ...}."""
    job = {"modules": modules_src, "integration": integration, "driver": driver}
    result = {"ok": False}

    def on_line(line):
        if line.startswith("RESULT "):
            result.clear()
            result.update(json.loads(line[7:]))
        elif line.startswith("STEP "):
            reporter.integrator_step(json.loads(line[5:]))

    with oc.sandbox(timeout=400, allow_out=[], metadata={"role": "integrator"}) as sbx:
        reporter.integrator_start(sbx.oneclaw.name)
        sbx.files.write("/home/user/job.json", json.dumps(job))
        sbx.files.write("/home/user/integrator.py", (ROOT / "agents/integrator.py").read_text())
        sbx.commands.run("python3 /home/user/integrator.py /home/user/job.json /home/user/out",
                         timeout=360, on_stdout=Lines(on_line))
    reporter.integrator_result(result)
    return result


def run_reviewer(oc, feature, built, reporter):
    """Reviewer in its own sandbox; may reach the registries to run the whole suite. Reuses pr_reviewer.py."""
    review = {}
    ok_built = [b for b in built.values() if b.get("ok")]

    def on_line(line):
        if line.startswith("REVIEW "):
            review.clear()
            review.update(json.loads(line[7:]))
        elif line.startswith("STEP "):
            reporter.reviewer_step(json.loads(line[5:]))

    with oc.sandbox(timeout=900, allow_out=REGISTRIES, metadata={"role": "reviewer"}) as sbx:
        reporter.reviewer_start(sbx.oneclaw.name)
        files = []
        for b in ok_built:
            sbx.files.write(f"/home/user/repo/{b['module_file']}", b.get("module", ""))
            sbx.files.write(f"/home/user/repo/{b['test_file']}", b.get("test", ""))
            files += [(b["module_file"], b.get("module", "")), (b["test_file"], b.get("test", ""))]
        diff_parts = []
        for path, body in files:
            diff_parts += [f"diff --git a/{path} b/{path}", "new file mode 100644", "--- /dev/null", f"+++ b/{path}"]
            diff_parts += [f"+{ln}" for ln in body.split("\n")]
        meta = {"number": 1, "title": f"{feature['product']}: {', '.join(b['name'] for b in ok_built)}",
                "body": feature["request"], "author": "the-studio"}
        sbx.files.write("/home/user/pr.json", json.dumps(meta))
        sbx.files.write("/home/user/pr.diff", "\n".join(diff_parts))
        sbx.files.write("/home/user/pr_reviewer.py", (ROOT / "agents/pr_reviewer.py").read_text())
        sbx.commands.run("python3 /home/user/pr_reviewer.py /home/user/repo /home/user/pr.json /home/user/pr.diff",
                         timeout=880, on_stdout=Lines(on_line))
    return review or None


def layers(modules):
    """Topologically layer the modules so each layer depends only on earlier ones (parallel within a layer)."""
    by = {m["name"]: m for m in modules}
    done, out, remaining = set(), [], list(by)
    while remaining:
        layer = [n for n in remaining if all(d in done for d in by[n].get("depends_on", []))]
        if not layer:  # a cycle slipped through validation: run whatever is left together
            layer = remaining[:]
        out.append([by[n] for n in layer])
        done |= set(layer)
        remaining = [n for n in remaining if n not in done]
    return out


# ── the plain (streamed) view and the live grid share this reporter interface ───────────────────────────────────

class Plain:
    """Prints each event as a line, in order — the default view."""

    def architect_start(self, ident):
        con.print(f"\n  [bold]architect[/] {ident} [dim]· decomposing the feature · 1Claw-only · no keys[/]")

    def architect_step(self, ident, s):
        if s["kind"] == "screened" and s.get("withheld"):
            for w in s["withheld"]:
                con.print(f"  [bold red]⛔ 1Claw withheld[/] the {w['what']}  [red]{w['why']}[/]")
        elif s["kind"] == "planned":
            edges = [f"{m['name']}→{d}" for m in s["modules"] for d in m["depends_on"]]
            con.print(f"  [green]✓[/] planned {len(s['modules'])} modules: "
                      + ", ".join(m["name"] for m in s["modules"])
                      + (f" [dim]({', '.join(edges)})[/]" if edges else ""))

    def design(self, modules, source):
        if source == "fallback":
            con.print("  [dim]using the baked-in design (the module names must match the integration driver)[/]")

    def hire(self, name, ident, depends_on):
        dep = f" [dim](builds on {', '.join(depends_on)})[/]" if depends_on else ""
        con.print(f"  [dim]·[/] [bold]{name}[/] [dim]→[/] {ident}{dep}")

    def board(self, ns, enabled):
        con.print(f"  [dim]whiteboard[/] {ns} [dim]· 1Claw agent memory, only the studio; every post audited[/]"
                  if enabled else "  [dim]whiteboard skipped (agents have no memory enabled); shipping without it[/]")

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
        elif s["kind"] == "deps":
            con.print(f"  [dim]🔗 {who} building on {', '.join(s['uses'])}[/]")
        elif s["kind"] == "tested":
            mark = "[green]✓[/]" if s["passed"] else "[bold red]✗[/]"
            con.print(f"  {mark} {who} {'tests pass' if s['passed'] else 'tests fail'}")
        elif s["kind"] == "retry":
            con.print(f"  [dim]{task}: model call retried ({str(s['reason'])[:60]}…)[/]")

    def engineer_result(self, task, result): pass

    def fix_start(self, name, comments):
        con.print(f"\n  [bold yellow]fix[/] the reviewer asked [bold]{name}[/] to change: [dim]{comments[0][:80]}…[/]")

    def integrator_start(self, ident):
        con.print(f"\n  [bold]integrate[/] {ident} [dim]· wiring the modules into one program · no keys[/]")

    def integrator_step(self, s):
        if s["kind"] == "assembled":
            con.print(f"  [dim]🔧 assembled {', '.join(s['modules'])}[/]")
        elif s["kind"] == "ran":
            con.print("  [green]✓ the modules run together — maze rendered[/]" if s["ok"]
                      else "  [bold red]✗ the assembled modules did not run end to end[/]")

    def integrator_result(self, result): pass

    def reviewer_start(self, ident):
        con.print(f"\n  [bold]review[/] {ident} [dim]· may reach: 1Claw, package registries[/]")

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


# Phase → (progress, label, colour). The board/build gap (the model thinking) is animated.
PHASES = {
    "waiting": (0.0, "waiting", "dim"),
    "queued": (0.03, "queued", "dim"),
    "starting": (0.08, "starting", "dim"),
    "screened": (0.14, "screened", "yellow"),
    "secured": (0.24, "no keys · secured", "green"),
    "deps": (0.34, "building on deps", "cyan"),
    "building": (0.55, "building…", "cyan"),
    "fixing": (0.6, "fixing…", "yellow"),
    "tests_pass": (0.92, "tests pass", "green"),
    "tests_fail": (0.92, "tests fail", "red"),
    "posted": (1.0, "shipped", "green"),
}
ACTIVE = {"starting", "screened", "secured", "deps", "building", "fixing"}


class Dashboard:
    """A live grid: the architect, then one tile per engineer sandbox building in dependency order, then the
    integrator and reviewer — the studio's team working in parallel. Rendered by rich.Live."""

    def __init__(self, product, request, modules, board_ns, plan_source):
        self.product, self.request, self.board_ns, self.board_on = product, request, board_ns, False
        self.plan_source = plan_source
        self.architect = None       # [ident, detail]
        self.integrator = None      # [ident, detail, ok]
        self.reviewer = None        # [ident, detail, verdict]
        self.order = [m["name"] for m in modules]
        self.t = {m["name"]: {"ident": "", "depends_on": m.get("depends_on", []),
                              "phase": "waiting" if m.get("depends_on") else "queued",
                              "withheld": [], "secrets": None, "since": time.monotonic(), "module_file": None}
                  for m in modules}

    # ---- event sink ----
    def architect_start(self, ident):
        self.architect = [ident, "decomposing the feature"]

    def architect_step(self, ident, s):
        if not self.architect:
            self.architect = [ident, ""]
        self.architect[0] = ident
        if s["kind"] == "screened" and s.get("withheld"):
            self.architect[1] = "⛔ withheld an injection in the request"
        elif s["kind"] == "planned":
            self.architect[1] = "planned " + ", ".join(m["name"] for m in s["modules"])

    def design(self, modules, source):
        self.plan_source = source

    def hire(self, name, ident, depends_on):
        st = self.t[name]
        st["ident"], st["phase"], st["since"] = ident, "starting", time.monotonic()

    def board(self, ns, enabled):
        self.board_ns, self.board_on = ns, enabled

    def engineer_step(self, task, ident, s):
        st = self.t[task]
        k = s["kind"]
        if k == "screened":
            st["withheld"] = [w["what"] for w in s.get("withheld", [])]
            if st["phase"] in ("starting", "queued", "waiting"):
                st["phase"] = "screened"
        elif k == "no_secrets":
            st["secrets"] = s["secret_env_vars"]
            st["phase"] = "secured"
        elif k == "deps":
            st["phase"], st["since"] = "deps", time.monotonic()
        elif k == "retry":
            st["since"] = time.monotonic()
            st["phase"] = "building"
        elif k == "tested":
            st["phase"] = "tests_pass" if s["passed"] else "tests_fail"
        elif k == "board_seen" and st["phase"] in ("secured", "deps"):
            st["phase"], st["since"] = "building", time.monotonic()

    def engineer_result(self, task, result):
        self.t[task]["module_file"] = result.get("module_file")
        if result.get("ok") and result.get("tests_passed") and self.t[task]["phase"] != "tests_fail":
            self.t[task]["phase"] = "posted"

    def fix_start(self, name, comments):
        self.t[name]["phase"], self.t[name]["since"] = "fixing", time.monotonic()

    def integrator_start(self, ident):
        self.integrator = [ident, "wiring the modules together", None]

    def integrator_step(self, s):
        if not self.integrator:
            return
        if s["kind"] == "assembled":
            self.integrator[1] = f"assembled {len(s['modules'])} modules"
        elif s["kind"] == "ran":
            self.integrator[1] = "maze rendered" if s["ok"] else "did not run end to end"
            self.integrator[2] = bool(s["ok"])

    def integrator_result(self, result):
        if self.integrator:
            self.integrator[2] = bool(result.get("ok"))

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

    # ---- rendering ----
    def _bar(self, st):
        prog, _, colour = PHASES[st["phase"]]
        if st["phase"] in ("building", "fixing"):
            prog = 0.4 + 0.5 * (1 - math.exp(-(time.monotonic() - st["since"]) / 7))
        filled = max(0, min(10, round(prog * 10)))
        return Text("▓" * filled, style=colour) + Text("░" * (10 - filled), style="dim")

    def _tile(self, name, st):
        _, label, colour = PHASES[st["phase"]]
        if st["phase"] in ("building", "fixing"):
            label = ("building" if st["phase"] == "building" else "fixing") + "." * (1 + int(time.monotonic() * 2) % 3)
        waiting = st["phase"] == "waiting"
        border = colour if (st["phase"] in ACTIVE or st["phase"] in ("posted", "tests_fail")) and not waiting else "dim"
        body = Text()
        body.append(f"{st['ident'] or '—'}\n", style="dim")
        if st["withheld"]:
            body.append(f"⛔ withheld: {', '.join(st['withheld'])}\n", style="red")
        elif st["secrets"] == []:
            body.append("1Claw-only · no keys\n", style="green")
        elif st["depends_on"]:
            body.append(f"builds on {', '.join(st['depends_on'])}\n", style="dim")
        else:
            body.append("foundation module\n", style="dim")
        if waiting:
            tick = "· "
        elif st["phase"] in ("tests_pass", "posted"):
            tick = "✓ "
        elif st["phase"] == "tests_fail":
            tick = "✗ "
        else:
            tick = "▸ "
        body.append(tick + label + "\n", style=colour)
        body.append_text(self._bar(st))
        return Panel(body, title=f"[bold]{name}[/]", border_style=border, padding=(0, 1))

    def __rich__(self):
        working = sum(1 for st in self.t.values() if st["phase"] in ACTIVE)
        head = Text()
        head.append(f"  1CLAW STUDIO · {self.product}", style="bold")
        head.append(f"        ● {working} building\n", style="cyan" if working else "dim")
        if self.architect:
            head.append(f"  architect {self.architect[0]}  ", style="dim")
            head.append(f"{self.architect[1]}\n", style="cyan")
        head.append(f"  {self.request[:96]}{'…' if len(self.request) > 96 else ''}\n", style="dim")

        tiles = Columns([self._tile(n, self.t[n]) for n in self.order], equal=True, expand=True)
        rows = []
        for n in self.order:
            st = self.t[n]
            colour = PHASES[st["phase"]][2]
            status = st["phase"].replace("_", " ") + (f" ({st['module_file']})" if st["module_file"] else "")
            rows.append(Text(f"   • {n:<10} → ", style="dim") + Text(status, style=colour))
        board_title = (f"  whiteboard {self.board_ns}  (1Claw memory · every entry audited)"
                       if self.board_on else "  whiteboard pending (agents' memory)")
        parts = [head, tiles, Text(board_title, style="dim"), *rows]
        if self.integrator:
            ident, detail, ok = self.integrator
            tone = "green" if ok else ("red" if ok is False and "not" in detail else "cyan")
            parts.append(Text("\n  integrate  ", style="bold") + Text(f"{ident}  ", style="dim") + Text(detail, style=tone))
        if self.reviewer:
            ident, detail, verdict = self.reviewer
            rt = Text("  review     ", style="bold") + Text(f"{ident}  ", style="dim") + Text(detail, style="cyan")
            if verdict:
                rt += Text(f"  → {verdict}", style="bold")
            parts.append(rt)
        return Group(*parts)


# ── the run ─────────────────────────────────────────────────────────────────────────────────────────────────────

print_banner(con, subtitle="example · a studio of agents building a program together")
feature = json.loads(Path(opts.feature).read_text() if opts.feature else DEFAULT_FEATURE.read_text())
project_dir = Path(opts.feature).resolve().parent if opts.feature else DEFAULT_FEATURE.parent
con.print(f"  [dim]feature[/] “{feature['request']}”\n")

oc = OneClaw.from_env()
board = Whiteboard(f"studio-{int(time.time() * 1000):x}")
crew = []          # engineer sandboxes kept alive for the offboarding demo
review = None
svg = None
built = {}
try:
    # Phase 1 — the architect decomposes the feature into a module graph (falls back to the baked-in design).
    # It runs before the grid exists, so its few lines print as a preamble in both views.
    arch = run_architect(oc, feature, board, Plain())
    expected = {m["name"] for m in feature["design"]["modules"]}
    if arch.get("ok") and arch.get("modules") and {m["name"] for m in arch["modules"]} == expected:
        modules = arch["modules"]  # the architect really decomposed it, and its module set matches what we can wire
        integration = arch.get("integration") or feature["design"]["integration"]
        plan_source = "architect"
    else:
        modules = feature["design"]["modules"]  # keep the known-good design so the pieces are guaranteed to fit
        integration = feature["design"]["integration"]
        plan_source = "fallback"
    sig_of = {m["name"]: m.get("signature", "") for m in modules}

    reporter = (Dashboard(feature["product"], feature["request"], modules, board.ns, plan_source)
                if opts.watch else Plain())
    reporter.design(modules, plan_source)
    live = Live(reporter, console=con, auto_refresh=True, refresh_per_second=8) if opts.watch else nullcontext()

    board_announced = False
    with live:
        # Phase 2 — engineers build in dependency order: a layer at a time, each dependent handed the real
        # source of what it builds on.
        for li, layer in enumerate(layers(modules)):
            def do(module):
                deps = [{"name": d, "signature": sig_of.get(d, ""), "source": built[d]["module"]}
                        for d in module.get("depends_on", []) if built.get(d, {}).get("ok")]
                task = {"name": module["name"], "signature": module.get("signature", ""),
                        "description": module.get("description", ""), "examples": module.get("examples", []),
                        "notes": module.get("notes", ""), "depends_on": module.get("depends_on", []),
                        "role": "engineer", "dependencies": deps}
                sbx = start_engineer(oc, task, board.ns)
                reporter.hire(module["name"], sbx.oneclaw.name, module.get("depends_on", []))
                board.post(sbx.oneclaw.agent_id, "brief", {"by": "architect", "task": module["name"],
                                                           "signature": task["signature"], "depends_on": task["depends_on"]})
                return module["name"], sbx, run_engineer(sbx, task, reporter)

            with cf.ThreadPoolExecutor(max_workers=len(layer)) as pool:
                results = list(pool.map(do, layer))
            for nm, sbx, b in results:
                built[nm] = b
                if li == 0:          # free the foundation sandbox before the dependents run (keep concurrency low)
                    oc.stop(sbx)
                else:
                    crew.append(sbx)
            if not board_announced:
                reporter.board(board.ns, board.enabled)
                board_announced = True

        # Phase 3 — the integrator wires the finished modules into one program and runs it.
        ok_src = [{"name": n, "source": b.get("module", "")} for n, b in built.items() if b.get("ok")]
        integ = run_integrator(oc, ok_src, integration, feature["design"].get("driver", ""), reporter)
        if integ.get("ok"):
            svg = integ.get("demo_output")

        # Phase 4 — the reviewer signs off, and may send one module back for a single fix.
        review = run_reviewer(oc, feature, built, reporter)
        reporter.reviewer_result(review)

        if review and review.get("verdict") == "request_changes":
            file_to_mod = {b["module_file"]: n for n, b in built.items() if b.get("ok")}
            target = next((f for f in review.get("findings", []) if f.get("file") in file_to_mod), None)
            if target:
                nm = file_to_mod[target["file"]]
                mod = next(m for m in modules if m["name"] == nm)
                comments = [f["comment"] for f in review["findings"] if f.get("file") == target["file"]]
                deps = [{"name": d, "signature": sig_of.get(d, ""), "source": built[d]["module"]}
                        for d in mod.get("depends_on", []) if built.get(d, {}).get("ok")]
                reporter.fix_start(nm, comments)
                fix_task = {"name": nm, "signature": mod.get("signature", ""), "description": mod.get("description", ""),
                            "examples": mod.get("examples", []), "notes": "", "mode": "fix", "role": "engineer",
                            "current_source": built[nm].get("module", ""), "review_comments": comments, "dependencies": deps}
                fix_sbx = start_engineer(oc, fix_task, board.ns)
                fixed = run_engineer(fix_sbx, fix_task, reporter)
                oc.stop(fix_sbx)
                if fixed.get("ok") and fixed.get("tests_passed"):
                    built[nm] = fixed
                    ok_src = [{"name": n, "source": b.get("module", "")} for n, b in built.items() if b.get("ok")]
                    integ = run_integrator(oc, ok_src, integration, feature["design"].get("driver", ""), reporter)
                    if integ.get("ok"):
                        svg = integ.get("demo_output")

        if board.enabled:
            for sbx in crew:
                board.post(sbx.oneclaw.agent_id, "shipped",
                           {"by": "studio", "verdict": review["verdict"] if review else None,
                            "rendered": bool(svg)})

    # Phase 5 — fire one employee: its token dies, the rest keep theirs. 1Claw told them apart all along.
    if len(crew) > 1:
        fired, kept = crew[0], crew[1]
        con.print("\n  [bold]offboarding[/] [dim](revocation is per identity)[/]")
        oc.stop(fired)
        crew.remove(fired)
        con.print(f"  [dim]fired[/] {fired.oneclaw.name}: token now answers [bold red]{status_from_outside(fired.oneclaw.token)}[/] [dim](revoked)[/]")
        con.print(f"  [dim]still employed[/] {kept.oneclaw.name}: token answers [green]{status_from_outside(kept.oneclaw.token)}[/]")

    # Phase 6 — ship.
    shipped = [b for b in built.values() if b.get("ok") and b.get("tests_passed")]
    failed = [b for b in built.values() if not (b.get("ok") and b.get("tests_passed"))]
    con.print(f"\n  [bold]{feature['product']}[/] [dim]shipped[/] [dim]({plan_source}'s design)[/]")
    for b in shipped:
        con.print(f"  [green]✓[/] {b['module_file']} [dim]+ {b['test_file']}[/]")
    for b in failed:
        con.print(f"  [bold red]✗[/] {b['name']} [dim]{b.get('error') or 'its test did not pass'}[/]")

    if svg:
        out = project_dir / "out"
        out.mkdir(parents=True, exist_ok=True)
        (out / "maze.svg").write_text(svg)
        con.print(f"  [green]✓[/] the modules run together [dim]→[/] {out.relative_to(ROOT)}/maze.svg [dim](open it)[/]")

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
        out = project_dir / "out"
        out.mkdir(parents=True, exist_ok=True)
        for b in shipped:
            (out / b["module_file"]).write_text(b.get("module", ""))
            (out / b["test_file"]).write_text(b.get("test", ""))
        con.print(f"\n  [dim]library written to[/] {out.relative_to(ROOT)}")
finally:
    for sbx in crew:
        oc.stop(sbx)
