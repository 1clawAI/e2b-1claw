"""An AI data analyst: ask a question about a CSV, and the model writes and runs the analysis in a keyless sandbox.

    python python/examples/05_data_analyst.py                                    # the sample orders data
    python python/examples/05_data_analyst.py my.csv "What drives churn? Chart it."

Model-written code runs where there are no keys, and every free-text value in the data is screened by 1Claw first:
the sample has a customer note that tries to hijack the analyst, and it never reaches the model. The chart is saved
as out/chart.png under the directory you run it from (overwritten each run). The agent itself is agents/data_analyst.py.
"""
import argparse
import json
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

from e2b_oneclaw import OneClaw
from e2b_oneclaw.brand import print_banner

ROOT = Path(__file__).resolve().parents[2]
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("csv", nargs="?", type=Path, default=ROOT / "datasets/orders.csv", help="the data (default: datasets/orders.csv)")
ap.add_argument("question", nargs="?", default="Which region grew fastest from the first quarter to the last, and which "
                "product drove that growth? Chart quarterly revenue by region.")
args = ap.parse_args()
csv, question = args.csv, args.question
if not csv.is_file():
    raise SystemExit(f"No such file: {csv}")
con = Console()
chart = None


def show(line: str) -> None:
    global chart
    if not line.startswith("STEP "):
        return
    s = json.loads(line[5:])
    kind = s["kind"]
    if kind == "screened":
        con.print(f"  [green]✓[/] 1Claw screened {s['values_checked']} free-text values in {', '.join(s['text_columns']) or 'no columns'}")
        for w in s["withheld"]:
            con.print(f"  [bold red]⛔ withheld[/] [red]{w['why']}[/]  [dim]“{w['preview']}…”[/]")
    elif kind == "code":
        con.print(f"\n  [bold]💭 {s['thought']}[/]")
        con.print(Syntax(s["code"], "python", theme="ansi_dark", line_numbers=False, padding=(0, 2)))
    elif kind in ("result", "error"):
        style = "dim" if kind == "result" else "red"
        con.print(Text("  " + s["output"].replace("\n", "\n  ")[:1200], style=style))
    elif kind == "chart":
        chart = s["path"]
    elif kind == "answer":
        con.print()
        con.print(Panel(s["answer"], title="[bold green]Answer[/]", border_style="green", padding=(1, 2)))


class Lines:
    """E2B streams stdout in chunks; hand on whole lines only."""

    def __init__(self, fn):
        self.fn, self.buf = fn, ""

    def __call__(self, chunk):
        *lines, self.buf = (self.buf + str(chunk)).split("\n")
        for line in lines:
            if line.strip():
                self.fn(line.strip())


print_banner(con, subtitle="example · an AI data analyst whose code runs with no keys")
con.print(f"  [dim]data[/] {csv.name}   [dim]question[/] {question}\n")
oc = OneClaw.from_env()
with oc.sandbox(template="code-interpreter-v1", timeout=600) as sbx:   # pandas and matplotlib preinstalled
    keys = sbx.commands.run("env | grep -ciE 'key|token|secret' || true").stdout.strip()
    con.print(f"  [dim]sandbox[/] {sbx.sandbox_id} [dim]as 1Claw agent[/] {sbx.oneclaw.name}  "
              f"[dim]· credentials inside: {keys} · internet: 1Claw only[/]")
    sbx.files.write("/home/user/input.csv", csv.read_text())
    sbx.files.write("/home/user/data_analyst.py", (ROOT / "agents/data_analyst.py").read_text())
    sbx.commands.run(f"python3 /home/user/data_analyst.py /home/user/input.csv {json.dumps(question)}", timeout=540,
                     on_stdout=Lines(show))
    if chart:
        out = Path("out")
        out.mkdir(exist_ok=True)
        (out / "chart.png").write_bytes(bytes(sbx.files.read(chart, format="bytes")))
        con.print(f"  [green]✓[/] chart saved to [bold]{out / 'chart.png'}[/]")
