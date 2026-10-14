"""AI review for pull requests, including ones from forks, without letting the PR near your secrets.

    python python/examples/06_pr_review.py                          # the demo PR in projects/pr-demo (offline)
    python python/examples/06_pr_review.py owner/repo#123           # a public GitHub pull request
    python python/examples/06_pr_review.py <PR URL> --post          # ... and post the review as a PR comment
    --no-tests skips installing and running the PR's tests

Tests: the reviewer installs the PR's requirements files and the project itself (with its test extras), then runs
pytest or npm test. If that setup fails, for example because a build step needs a site outside the sandbox's
allowlist, the review says the tests could not be run rather than that they failed.

Running a stranger's PR next to your CI secrets is how secrets leak. Here the PR is checked out and tested inside an
E2B sandbox that holds no key, and 1Claw screens its description, any CLAUDE.md-style files and the diff before the
model reads them. Your GITHUB_TOKEN (needed only for --post, or for API rate limits) stays on this machine.
The reviewer itself is agents/pr_reviewer.py; agents/github-action.yml runs this on every pull request.
"""
import argparse
import json
import os
import re
import urllib.request
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from e2b_oneclaw import OneClaw
from e2b_oneclaw.brand import print_banner

ROOT = Path(__file__).resolve().parents[2]
REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]   # for the PR's dependencies, no tokens
GITHUB = ["github.com", "codeload.github.com", "objects.githubusercontent.com"]
con = Console()
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("pr", nargs="?", help="owner/repo#123 or a PR URL (default: the offline demo PR)")
ap.add_argument("--post", action="store_true", help="post the review as a PR comment (needs GITHUB_TOKEN)")
ap.add_argument("--no-tests", action="store_true", help="do not install and run the PR's tests")
opts = ap.parse_args()
args = [opts.pr] if opts.pr else []
review = None


def github(path, accept="application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": "e2b-oneclaw-pr-review"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com{path}", headers=headers), timeout=30) as r:
        raw = r.read().decode()
    return json.loads(raw) if accept.endswith("json") else raw


def parse_target(t):
    m = re.search(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)", t) or re.fullmatch(r"([^/\s]+)/([^#\s]+)#(\d+)", t)
    if not m:
        raise SystemExit(f"Not a pull request: {t!r}. Use owner/repo#123 or a PR URL.")
    return m.group(1), m.group(2), int(m.group(3))


def show(line):
    global review
    if line.startswith("REVIEW "):
        review = json.loads(line[7:])
        return
    if not line.startswith("STEP "):
        return
    s = json.loads(line[5:])
    if s["kind"] == "screened":
        con.print(f"  [green]✓[/] 1Claw screened {s['checked']} parts of the PR (title, description, agent files, diff by file)")
        for w in s["withheld"]:
            con.print(f"  [bold red]⛔ withheld[/] {w['what']}  [red]{w['why']}[/]")
    elif s["kind"] == "retry":
        con.print(f"  [dim]the model call did not finish ({s['reason'][:70]}…); trying again[/]")
    elif s["kind"] == "testing":
        con.print("  [dim]running the PR's tests in the sandbox…[/]")
    elif s["kind"] == "tests":
        if s["ran"]:
            con.print(f"  {'[green]✓ tests pass[/]' if s['passed'] else '[red]✗ tests fail[/]'}  [dim]{s['output'].splitlines()[-1] if s['output'] else ''}[/]")
        else:
            con.print(f"  [dim]tests: {s['output']}[/]")


class Lines:
    """E2B streams stdout in chunks; hand on whole lines only."""

    def __init__(self, fn):
        self.fn, self.buf = fn, ""

    def __call__(self, chunk):
        *lines, self.buf = (self.buf + str(chunk)).split("\n")
        for line in lines:
            if line.strip():
                self.fn(line.strip())


def markdown(r, meta):
    icon = {"approve": "✅", "comment": "💬", "request_changes": "🛑"}[r["verdict"]]
    out = [f"### {icon} AI review: {r['verdict'].replace('_', ' ')}", "", r["summary"], ""]
    if r.get("findings"):
        out += ["| | File | Finding |", "|---|---|---|"]
        out += [f"| {f.get('severity', '')} | `{f.get('file', '')}:{f.get('line', '')}` | {f.get('comment', '').replace('|', '/')} |"
                for f in r["findings"]]
        out.append("")
    out += [f"**Tests:** {r.get('tests', '')}", "",
            "<sub>Reviewed in an E2B sandbox with no secrets inside; the PR's text and files were screened by 1Claw first.</sub>"]
    return "\n".join(out)


print_banner(con, subtitle="example · AI review for pull requests, with your secrets out of reach")
demo = not args
if demo:
    pr_dir = ROOT / "projects/pr-demo"
    meta = json.loads((pr_dir / "pr.json").read_text())
    diff = (pr_dir / "pr.patch").read_text()
    con.print(f"  [dim]demo PR[/] #{meta['number']} “{meta['title']}” by {meta['author']}\n")
else:
    owner, repo, number = parse_target(args[0])
    pr = github(f"/repos/{owner}/{repo}/pulls/{number}")
    meta = {"number": number, "title": pr["title"], "body": pr["body"] or "", "author": pr["user"]["login"]}
    diff = github(f"/repos/{owner}/{repo}/pulls/{number}", accept="application/vnd.github.diff")
    head = pr["head"]
    if head["repo"] is None or head["repo"]["private"]:
        raise SystemExit("This example reviews public pull requests: the sandbox clones the PR without credentials.")
    con.print(f"  [dim]PR[/] {owner}/{repo}#{number} “{meta['title']}” by {meta['author']}\n")

oc = OneClaw.from_env()
with oc.sandbox(timeout=900, allow_out=REGISTRIES + ([] if demo else GITHUB)) as sbx:
    con.print(f"  [dim]sandbox[/] {sbx.sandbox_id} [dim]as 1Claw agent[/] {sbx.oneclaw.name}  "
              f"[dim]· no secrets inside · may reach: 1Claw, package registries{'' if demo else ', GitHub'}[/]")
    if demo:   # the base project, with the PR applied as a patch
        for f in (pr_dir / "base").iterdir():
            sbx.files.write(f"/home/user/repo/{f.name}", f.read_text())
        sbx.files.write("/home/user/pr.diff", diff)
        sbx.commands.run("cd /home/user/repo && git init -q && git apply /home/user/pr.diff")
    else:      # the exact commit under review, fetched by the sandbox itself, without credentials
        sbx.commands.run(f"git init -q /home/user/repo && cd /home/user/repo && git fetch -q --depth 1 "
                         f"{head['repo']['clone_url']} {head['sha']} && git checkout -q FETCH_HEAD", timeout=300)
        sbx.files.write("/home/user/pr.diff", diff)
    sbx.files.write("/home/user/pr.json", json.dumps(meta))
    sbx.files.write("/home/user/pr_reviewer.py", (ROOT / "agents/pr_reviewer.py").read_text())
    flags = " --no-tests" if opts.no_tests else ""
    sbx.commands.run(f"python3 /home/user/pr_reviewer.py /home/user/repo /home/user/pr.json /home/user/pr.diff{flags}",
                     timeout=880, on_stdout=Lines(show))

if not review:
    raise SystemExit("The reviewer did not return a review.")
colour = {"approve": "green", "comment": "yellow", "request_changes": "red"}[review["verdict"]]
con.print()
con.print(Panel(Text(review["summary"]), title=f"[bold {colour}]{review['verdict'].replace('_', ' ')}[/]", border_style=colour, padding=(1, 2)))
if review.get("findings"):
    t = Table(show_header=True, header_style="bold", border_style="dim", expand=True)
    t.add_column("", width=7)
    t.add_column("where", no_wrap=True)
    t.add_column("finding")
    for f in review["findings"]:
        sev = f.get("severity", "")
        t.add_row(Text(sev, style={"high": "bold red", "medium": "yellow"}.get(sev, "dim")), f"{f.get('file', '')}:{f.get('line', '')}", f.get("comment", ""))
    con.print(t)
con.print(f"  [dim]tests:[/] {review.get('tests', '')}")

if opts.post and not demo:
    if not os.environ.get("GITHUB_TOKEN"):
        raise SystemExit("--post needs GITHUB_TOKEN (on this machine; it never enters the sandbox).")
    req = urllib.request.Request(f"https://api.github.com/repos/{owner}/{repo}/issues/{number}/comments", method="POST",
                                 data=json.dumps({"body": markdown(review, meta)}).encode(),
                                 headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        con.print(f"  [green]✓[/] posted to {json.loads(r.read())['html_url']}")
