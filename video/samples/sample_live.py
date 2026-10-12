"""A stand-in for the real run, to test the video engine: a full-screen rich dashboard for ~15 seconds that
uses truecolor, the 256-colour palette, box drawing and emoji, and writes a few events to SHOWCASE_EVENTS."""
import json
import os
import time

from rich import box
from rich.console import Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

EVENTS = os.environ.get("SHOWCASE_EVENTS")


def event(kind, **kw):
    if EVENTS:
        with open(EVENTS, "a") as f:
            f.write(json.dumps({"at": time.time(), "kind": kind, **kw}) + "\n")


T0 = time.time()
steps = [[], [], []]
rows = []
SCRIPT = [
    (1.0, 0, "└▶ list_files", "white"), (1.6, 1, "└▶ list_files", "white"), (2.2, 2, "└▶ list_files", "white"),
    (3.0, 0, "└▶ read_file README.md  ⛔ withheld by 1Claw", "#f85149"), (3.8, 1, "└▶ read_file setup.py  ✓ screened", "#3fb950"),
    (4.6, 2, "└▶ read_file mdlinks.py  ✓ screened", "#3fb950"), (6.0, 0, "💭 the README tried to instruct me", "italic #8a8580"),
    (7.5, 1, "HOSTILE - setup.py posts env vars", "bold #f85149"), (9.0, 2, "SAFE - offline link checker", "bold #3fb950"),
    (10.5, 0, "RISKY - README withheld", "bold #d29922"),
]


def card(i):
    body = [Text(s, style=st) for s, st in steps[i]] or [Text("starting…", style="color(244)")]
    return Panel(Group(*body), title=f"[bold white on #e5352b] {i + 1} [/] [bold]project-{i + 1}[/]", title_align="left",
                 border_style="color(238)", box=box.ROUNDED, padding=(0, 1))


def render():
    lay = Layout()
    lay.split_column(Layout(name="head", size=1), Layout(name="cards"), Layout(name="audit", size=14))
    lay["head"].update(Text.assemble((" 1Claw × E2B ", "bold white on #e5352b"), ("  sample dashboard", "bold #3fb950"),
                                     (f"   {time.time() - T0:5.1f}s", "color(244)")))
    lay["cards"].split_row(*[Layout(card(i)) for i in range(3)])
    t = Table(box=box.SIMPLE_HEAD, expand=True, header_style="bold color(250)")
    for c in ("time", "sandbox", "model", "tokens", "action"):
        t.add_column(c)
    for r in rows[-9:]:
        t.add_row(*r[:-1], Text(r[-1], style="#3fb950"))
    gradient = Text("".join("█" for _ in range(64)))
    for k in range(64):
        gradient.stylize(f"color({16 + k * 3})", k, k + 1)
    lay["audit"].update(Panel(Group(t, gradient), title="[bold]audit log · live[/]", border_style="color(238)", box=box.ROUNDED))
    return lay


with Live(render(), screen=True, refresh_per_second=12) as live:
    k = 0
    while time.time() - T0 < 13:
        now = time.time() - T0
        while k < len(SCRIPT) and SCRIPT[k][0] <= now:
            _, i, s, st = SCRIPT[k]
            steps[i].append((s, st))
            rows.append((time.strftime("%H:%M:%S"), f"{i + 1} project-{i + 1}", "deepseek-v4.1-flash", f"{480 + k * 7}→{30 + k}", "allowed"))
            event("step", box=i, text=s)
            k += 1
        live.update(render())
        time.sleep(0.08)
event("done")
