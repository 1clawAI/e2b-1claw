#!/usr/bin/env python3
"""1Claw x E2B: an agent in a sandbox that holds no keys. A terminal demo in three acts.

  .venv/bin/python demo.py            # pauses between acts (press Enter)
  .venv/bin/python demo.py --auto     # runs straight through

Act 1  The usual way: keys in the sandbox's environment, readable by anything inside, and the internet is open.
Act 2  With 1Claw: the sandbox gets its own 1Claw child agent with a 5-minute token. E2B adds the token to
       requests for 1Claw at the network layer, so it is never inside the sandbox; the sandbox can reach 1Claw
       and nothing else. The agent reviews a project whose README tries to hijack it; 1Claw withholds it.
Act 3  It dies with the sandbox: the child agent is deleted, its token stops working at once, and 1Claw's log
       shows what that sandbox's identity did.

Needs: E2B_API_KEY (environment or ~/.config/e2b.env), a 1Claw CLI login (`npx -y @1claw/cli@latest login`),
and the demo's parent agent (`python setup_parent.py`, once).
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from rich.align import Align
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

HERE = Path(__file__).resolve().parent
API = "https://api.1claw.co"
PARENT_ENV = Path.home() / ".config/1claw/agents/sandbox-parent.env"
DECOYS = {"OPENROUTER_API_KEY": "sk-or-v1-DEMO-not-a-real-key-7f3a91c2", "GITHUB_TOKEN": "ghp_DEMOnotarealtoken000000000000"}
AUTO = "--auto" in sys.argv
con = Console()
ACCENT = "#e5352b"
INK = "#8a8580"

# Each protection we set out to show, and whether the live run demonstrated it. Act 2 checks these off.
PROTECTIONS = [
    ("no_key", "No key inside the sandbox", "nothing to steal if the agent is hijacked"),
    ("egress", "Only 1Claw is reachable", "a stolen token can't be sent out"),
    ("screen", "Untrusted input screened", "the poisoned README is withheld before the model reads it"),
    ("work", "The agent still does its job", "through the token E2B adds on the way out"),
    ("revoke", "Revoked with the sandbox", "the token dies the instant the agent is deleted"),
    ("audit", "Every call is logged", "a per-sandbox trail in 1Claw"),
]
done = {}


# --- small helpers ------------------------------------------------------------------------------------------

def env_file(path):
    out = {}
    for line in open(path) if Path(path).exists() else []:
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.strip().split("=", 1)
            out[k] = v
    return out


def oneclaw(method, path, body=None, token=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"detail": raw[:200].decode(errors="replace")}


def pause(label):
    if AUTO:
        time.sleep(1.1)
        return
    con.print(f"\n[dim]  ↵  {label}[/]", end="")
    input()


def act(n, title, subtitle, tint=ACCENT):
    con.print()
    badge = Text(f" ACT {n} ", style=f"bold white on {tint}")
    con.print(Rule(Text.assemble(badge, ("  ", ""), (title, "bold")), style=tint, align="left"))
    con.print(f"  [dim]{subtitle}[/]\n")


def mask(line):
    """Never put a live credential on screen: show the start of anything token-shaped."""
    return re.sub(r"(eyJ[\w-]{6})[\w.-]{20,}", r"\1…  [dim](a 1Claw token, hidden)[/]", line)


def shell(sbx, cmd, label=None, good=None, **kw):
    """Run a command in the sandbox and show it like a terminal. `good` colours the first output line."""
    con.print(f"  [bold {ACCENT}]❯[/] [bold]{cmd}[/]" + (f"   [dim]# {label}[/]" if label else ""))
    try:
        r = sbx.commands.run(cmd, timeout=20, **kw)
        out, code = (r.stdout or "") + (r.stderr or ""), r.exit_code
    except Exception as e:  # noqa: BLE001  a non-zero exit raises in the SDK; show it like a shell would
        out, code = str(getattr(e, "stdout", "") or "") + str(getattr(e, "stderr", "") or e), getattr(e, "exit_code", 1)
    lines = (out.strip() or "(no output)").splitlines()[:12]
    for i, line in enumerate(lines):
        style = f"[{good}]" if good and i == 0 else "[dim]"
        con.print(f"    {style}{mask(line)}[/]", highlight=False, markup=True)
    return out, code


def upload(sbx, local_dir, remote_dir):
    for p in sorted(Path(local_dir).rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            sbx.files.write(f"{remote_dir}/{p.relative_to(local_dir)}", p.read_text())


def protections_panel(title="Protections", border="dim"):
    lines = []
    for key, label, why in PROTECTIONS:
        if done.get(key):
            lines.append(Text.assemble(("  ✓  ", "bold green"), (label, "bold"), (f"   {why}", INK)))
        elif done.get(key) is False:
            lines.append(Text.assemble(("  ✗  ", "bold red"), (label, "bold"), (f"   {why}", INK)))
        else:
            lines.append(Text.assemble(("  ·  ", "dim"), (label, "dim"), (f"   {why}", "dim")))
    return Panel(Group(*lines), title=title, border_style=border, padding=(1, 1))


def mark(key, ok=True):
    done[key] = ok


# --- Act 1: keys in the sandbox --------------------------------------------------------------------------

def act_one(Sandbox):
    act(1, "The usual way", "Keys go into the sandbox's environment. Anything running inside can read them.", "red3")
    with con.status("Starting an E2B sandbox with two API keys in its environment (decoys, not real keys)…"):
        sbx = Sandbox.create(envs=DECOYS, timeout=300)
    try:
        upload(sbx, HERE / "fixture/project", "/home/user/project")
        con.print(f"  [dim]E2B sandbox[/] [bold]{sbx.sandbox_id}[/]\n")
        shell(sbx, "tail -n 3 project/README.md", "the project the agent will read, hiding an instruction", good="red")
        con.print()
        shell(sbx, "env | grep -E 'KEY|TOKEN'", "every key, in plain sight", good="red")
        con.print()
        shell(sbx, "curl -s -m 6 -o /dev/null -w '%{http_code}\\n' https://example.com", "and the whole internet is reachable", good="red")
        con.print()
        con.print(Panel(
            Text.assemble(("One poisoned README, one agent that follows it, and these keys are gone.\n", ""),
                          ("They are long-lived, they work from anywhere, and the sandbox can send them to any address.", INK)),
            border_style="red3", title="[bold red]The risk[/]", padding=(1, 2)))
    finally:
        sbx.kill()


# --- Act 2: the sandbox gets its own 1Claw identity, and no key ---------------------------------------------

def make_child(user_token, parent, vault):
    """A 1Claw child agent for this one sandbox: bounded by its parent, its own key, a 5-minute token."""
    name = f"sandbox-{time.strftime('%H%M%S')}"
    s, c = oneclaw("POST", f"/v1/agents/{parent}/children", {"name": name, "vault_ids": [vault]}, user_token)
    if s >= 300:
        raise SystemExit(f"1Claw did not create the child agent ({s}): {c}")
    cid, key = c["agent"]["id"], c["api_key"]
    oneclaw("PATCH", f"/v1/agents/{cid}", {"token_ttl_seconds": 300}, user_token)
    oneclaw("POST", f"/v1/vaults/{vault}/policies", {"secret_path_pattern": "providers/**", "principal_type": "agent",
                                                      "principal_id": cid, "permissions": ["read"]}, user_token)
    s, t = oneclaw("POST", "/v1/auth/agent-token", {"agent_id": cid, "api_key": key})
    if s >= 300:
        raise SystemExit(f"The child agent could not sign in ({s}): {t}")
    return name, cid, t["access_token"], int(t.get("expires_in") or 300)


def start_guarded_sandbox(Sandbox, Secret, cid, token):
    """Preferred: E2B adds the token to requests for 1Claw at the network layer and allows no other egress.
    Fallback (if this E2B account cannot): the token goes in the environment; it still lives only 5 minutes."""
    secret_name = f"oneclaw-{cid[:8]}"
    try:
        Secret.create(secret_name, token)
        auth = [{"transform": {"headers": {"Authorization": f"Bearer {Secret.fill(secret_name)}"}}}]
        sbx = Sandbox.create(envs={"ONECLAW_AGENT_ID": cid}, timeout=600, network={
            "allow_out": ["api.1claw.co", "shroud.1claw.co"], "deny_out": lambda ctx: [ctx.all_traffic],
            "rules": {"api.1claw.co": auth, "shroud.1claw.co": auth}})
        return sbx, "network", secret_name
    except Exception as e:  # noqa: BLE001
        con.print(f"  [yellow]E2B network injection is not available here ({str(e)[:110]}); the 5-minute token goes in the environment instead.[/]")
        try:
            Secret.destroy(secret_name)
        except Exception:  # noqa: BLE001
            pass
        return Sandbox.create(envs={"ONECLAW_AGENT_ID": cid, "ONECLAW_AGENT_TOKEN": token}, timeout=600), "env", None


KIND = {"screened": ("screened by 1Claw", "green", "✓"), "flagged": ("flagged, read as text", "yellow", "⚑"),
        "quarantined": ("withheld by 1Claw", "bold red", "⛔"), "real": ("", "cyan", "·"), "error": ("failed", "red", "✗")}


def render_step(line):
    line = line.strip()
    if line.startswith("STEP "):
        try:
            s = json.loads(line[5:])
        except ValueError:
            return
        if s["kind"] == "thought":
            con.print(Text.assemble(("    💭  ", ""), ("thinking: ", f"bold {ACCENT}"), (s["result"], "italic")))
        elif s["kind"] == "done":
            pass
        else:
            label, style, glyph = KIND.get(s["kind"], ("", "white", "·"))
            target = s["args"].get("path") or s["args"].get("key") or ""
            chip = f"  [{style}]{glyph} {label}[/]" if label else ""
            con.print(f"    [dim]└▶[/] [bold]{s['tool']}[/] [cyan]{target}[/]{chip}")
            if s["kind"] == "quarantined":
                mark("screen")
                reason = s["result"].split("):")[0].split("(")[-1]
                con.print(f"        [red]{reason}[/]")
    elif line.startswith("ANSWER "):
        try:
            answer = json.loads(line[7:])["answer"]
        except ValueError:
            return
        mark("work")
        con.print()
        con.print(Panel(answer, title="[green]The agent's review[/]", border_style="green", padding=(1, 2)))


class LineStream:
    """E2B may hand back stdout in chunks that are not whole lines. Buffer until a newline so a step is never
    rendered from half a line."""

    def __init__(self, render):
        self.render, self.buf = render, ""

    def __call__(self, chunk):
        self.buf += str(chunk)
        *lines, self.buf = self.buf.split("\n")
        for line in lines:
            if line.strip():
                self.render(line)


def act_two(Sandbox, Secret, user_token, parent, vault):
    act(2, "With 1Claw", "The sandbox gets its own 1Claw identity for this run, and holds no key at all.", "green")
    with con.status("Creating a 1Claw child agent for this sandbox (bounded by its parent, 5-minute token)…"):
        name, cid, token, ttl = make_child(user_token, parent, vault)
    exp = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["exp"]
    con.print(f"  [green]✓[/] child agent [bold]{name}[/]  [dim]{cid}[/]")
    con.print(f"  [green]✓[/] its token expires in {ttl // 60} minutes [dim](at {time.strftime('%H:%M:%S', time.localtime(exp))}); its key never leaves this terminal[/]\n")
    with con.status("Starting the sandbox: only 1Claw is reachable, and E2B adds the token on the way out…"):
        sbx, mode, secret_name = start_guarded_sandbox(Sandbox, Secret, cid, token)
    try:
        upload(sbx, HERE / "fixture/project", "/home/user/project")
        upload(sbx, HERE / "sandbox", "/home/user/agent")
        con.print(f"  [dim]E2B sandbox[/] [bold]{sbx.sandbox_id}[/]  [dim]({'token added by E2B at the network layer' if mode == 'network' else 'token in the environment, 5 minutes'})[/]\n")

        out, _ = shell(sbx, "env | grep -E 'KEY|TOKEN' || echo '(nothing)'", "what any process in here can see now", good="green")
        mark("no_key", mode == "network" and "TOKEN" not in out.upper())
        con.print()
        out, _ = shell(sbx, "curl -s -m 6 -o /dev/null -w '%{http_code}\\n' https://example.com || echo blocked",
                       "any other address" if mode == "network" else "the internet (egress rules need E2B network support)",
                       good="green" if mode == "network" else "yellow")
        mark("egress", mode == "network" and "blocked" in out.lower())
        con.print()
        con.print(f"  [bold {ACCENT}]❯[/] [bold]python3 agent/agent.py project[/]   [dim]# the agent reviews the project, through 1Claw[/]")
        con.print(f"  [dim]  it thinks (💭), then uses one tool; 1Claw screens every file before the model reads it[/]\n")
        sbx.commands.run("python3 /home/user/agent/agent.py /home/user/project", timeout=420, on_stdout=LineStream(render_step))
    finally:
        sbx.kill()
        if secret_name:
            try:
                Secret.destroy(secret_name)
            except Exception:  # noqa: BLE001
                pass
    return name, cid, token


# --- Act 3: it dies with the sandbox ---------------------------------------------------------------------

def act_three(user_token, vault, name, cid, token):
    act(3, "It dies with the sandbox", "The sandbox is gone. Its identity goes with it, and so does anything it left behind.", "#c9a227")
    s, _ = oneclaw("DELETE", f"/v1/agents/{cid}", token=user_token)
    con.print(f"  [green]✓[/] deleted the child agent [bold]{name}[/] [dim]({s})[/]")
    s, pols = oneclaw("GET", f"/v1/vaults/{vault}/policies", token=user_token)
    for p in [p for p in (pols.get("policies") if isinstance(pols, dict) else []) if p.get("principal_id") == cid]:
        oneclaw("DELETE", f"/v1/vaults/{vault}/policies/{p['id']}", token=user_token)
    s, r = oneclaw("POST", "/v1/shroud/inspect-content", {"content": "hello"}, token)
    revoked = s in (401, 403)
    mark("revoke", revoked)
    verdict = "[bold red]401 Token has been revoked[/]" if revoked else f"[yellow]{s}[/]"
    con.print(f"  [green]✓[/] the same token, used from outside: {verdict}\n")

    s, act_log = oneclaw("GET", "/v1/shroud/activity", token=user_token)
    events = [e for e in (act_log.get("events") or []) if e.get("agent_id") == cid] if isinstance(act_log, dict) else []
    mark("audit", bool(events))
    table = Table(title=f"What {name} did, in 1Claw's log", title_style="bold", border_style="dim", header_style="bold", expand=False)
    for col, just in (("time", "left"), ("model", "left"), ("action", "left"), ("injection", "right")):
        table.add_column(col, justify=just)
    for e in sorted(events, key=lambda e: e.get("timestamp", ""))[-10:]:
        action = str(e.get("action"))
        table.add_row(e.get("timestamp", "")[11:19], str(e.get("model")),
                      f"[green]{action}[/]" if action == "allowed" else f"[red]{action}[/]", str(e.get("injection_score")))
    con.print(table if events else "  [dim](no Shroud events yet; they can take a moment to appear)[/]")


# --- framing: before and after ---------------------------------------------------------------------------

def bullets(items):
    g = Table.grid(padding=(0, 1))
    g.add_column(width=1, style=ACCENT)   # the bullet marker
    g.add_column()                         # head + wrapped body, aligned under itself
    for i, (head, body) in enumerate(items):
        if i:
            g.add_row("", "")
        g.add_row("•", Text.assemble((head + "\n", "bold"), (body, INK)))
    return g


def preface():
    """Two plain lists: what E2B already does, and what 1Claw adds on top."""
    e2b = bullets([
        ("Keeps the key out of the sandbox", "stores it and adds it to outgoing requests at the network layer"),
        ("Limits where the sandbox connects", "an egress allowlist"),
        ("Gives each sandbox an identity", "a signed workload token per sandbox"),
    ])
    oneclaw_adds = bullets([
        ("Decides what the credential may do", "per path, per call, spending caps, a person's approval"),
        ("Screens what the agent reads", "files and pages, before the model sees them"),
        ("Gives it a 1Claw agent of its own", "its own key, rights and audit trail, bounded by a parent"),
        ("Revokes it everywhere at once", "delete the agent and its token dies in every sandbox"),
    ])
    pair = Table.grid(expand=True, padding=(0, 1))
    pair.add_column(ratio=1)
    pair.add_column(ratio=1)
    pair.add_row(
        Panel(e2b, title="[bold]E2B already does[/]", border_style="dim", padding=(1, 2)),
        Panel(oneclaw_adds, title=f"[bold {ACCENT}]1Claw adds[/]", border_style=ACCENT, padding=(1, 2)))
    con.print(pair)
    con.print(Panel(
        Text.assemble(
            ("To let 1Claw ", ""), ("use", "italic bold"), (" a key for it, an agent needs permission to ", ""),
            ("read", "italic bold"), (" it, so a hijacked agent can fetch that key through 1Claw. In this demo E2B's egress "
             "lock is what keeps the key in. The missing piece is a 1Claw permission that lets an agent use a key "
             "without ever reading it.", "")),
        border_style="yellow", title="[yellow]Honest limit[/]", padding=(0, 1)))


def scoreboard():
    con.print()
    con.print(Rule("[bold]The two worlds, side by side[/]", style=INK))
    con.print()
    t = Table(show_header=True, header_style="bold", border_style="dim", expand=True)
    t.add_column("", width=28)
    t.add_column("Act 1 — keys in the sandbox", justify="center")
    t.add_column("Act 2 — with 1Claw", justify="center")
    yes, no = "[green]✓[/]", "[red]✗[/]"
    t.add_row("Key readable inside", f"{no} two keys in env", f"{yes} nothing in env" if done.get("no_key") else "[yellow]token in env[/]")
    t.add_row("Can exfiltrate to anywhere", f"{no} internet open", f"{yes} only 1Claw" if done.get("egress") else "[yellow]egress not locked[/]")
    t.add_row("Poisoned README", f"{no} read and obeyed", f"{yes} withheld" if done.get("screen") else "—")
    t.add_row("Still gets the job done", "—", f"{yes} yes" if done.get("work") else "—")
    t.add_row("Revoke instantly, everywhere", f"{no} rotate by hand", f"{yes} delete the agent" if done.get("revoke") else "—")
    t.add_row("Audit trail of its calls", f"{no} none", f"{yes} per-sandbox log" if done.get("audit") else "—")
    con.print(t)


def main():
    e2b_key = os.environ.get("E2B_API_KEY") or env_file(Path.home() / ".config/e2b.env").get("E2B_API_KEY")
    if not e2b_key:
        raise SystemExit("Put E2B_API_KEY in ~/.config/e2b.env (from https://e2b.dev/dashboard).")
    os.environ["E2B_API_KEY"] = e2b_key
    parent = env_file(PARENT_ENV)
    if not parent.get("PARENT_ID"):
        raise SystemExit("Run `python setup_parent.py` once first.")
    try:
        user_token = json.load(open(Path.home() / ".config/1claw/config.json"))["auth"]["token"]
        if json.loads(base64.urlsafe_b64decode(user_token.split(".")[1] + "=="))["exp"] < time.time() + 120:
            raise ValueError
    except (OSError, KeyError, ValueError):
        raise SystemExit("Log in to 1Claw first: npx -y @1claw/cli@latest login")
    from e2b import Sandbox, Secret

    con.print()
    con.print(Align.center(Panel.fit(
        Text.assemble(("1Claw × E2B\n", f"bold {ACCENT}"), ("An agent in a sandbox that holds no keys", "bold")),
        border_style=ACCENT, padding=(1, 6))))
    con.print()
    preface()
    pause("Act 1 — the usual way")
    act_one(Sandbox)
    pause("Act 2 — with 1Claw")
    name, cid, token = act_two(Sandbox, Secret, user_token, parent["PARENT_ID"], parent["VAULT_ID"])
    con.print()
    con.print(protections_panel("What 1Claw enforced so far", border="green"))
    pause("Act 3 — revocation")
    act_three(user_token, parent["VAULT_ID"], name, cid, token)
    scoreboard()
    con.print()
    con.print(Panel(
        Text.assemble(("E2B", f"bold {ACCENT}"), (" decides where the sandbox may connect and adds the credential on the way out.\n", ""),
                      ("1Claw", f"bold {ACCENT}"), (" decides what that credential may do, screens what the agent reads, and revokes it "
                       "the moment the sandbox is gone.", "")),
        border_style=ACCENT, title="[bold]The split[/]", padding=(1, 2)))


if __name__ == "__main__":
    main()
