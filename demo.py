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
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from rich.console import Console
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
        time.sleep(1.2)
        return
    con.print(f"\n[dim]  Press Enter for {label}…[/]", end="")
    input()


def act(n, title, subtitle):
    con.print()
    con.print(Rule(f"[bold]Act {n}[/]  {title}", style=ACCENT))
    con.print(f"  [dim]{subtitle}[/]\n")


def shell(sbx, cmd, label=None, **kw):
    """Run a command in the sandbox and show it like a terminal."""
    con.print(f"  [bold {ACCENT}]sandbox $[/] [bold]{cmd}[/]" + (f"   [dim]# {label}[/]" if label else ""))
    try:
        r = sbx.commands.run(cmd, timeout=20, **kw)
        out, code = (r.stdout or "") + (r.stderr or ""), r.exit_code
    except Exception as e:  # noqa: BLE001  a non-zero exit raises in the SDK; show it like a shell would
        out, code = str(getattr(e, "stdout", "") or "") + str(getattr(e, "stderr", "") or e), getattr(e, "exit_code", 1)
    for line in (out.strip() or "(no output)").splitlines()[:12]:
        con.print(f"    {mask(line)}", highlight=False)
    return out, code


def mask(line):
    """Never put a live credential on screen: show the start of anything token-shaped."""
    import re  # noqa: PLC0415
    return re.sub(r"(eyJ[\w-]{6})[\w.-]{20,}", r"\1…  (a 1Claw token, hidden)", line)


def upload(sbx, local_dir, remote_dir):
    for p in sorted(Path(local_dir).rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            sbx.files.write(f"{remote_dir}/{p.relative_to(local_dir)}", p.read_text())


# --- Act 1: keys in the sandbox --------------------------------------------------------------------------

def act_one(Sandbox):
    act(1, "The usual way", "Keys go into the sandbox's environment. Anything running inside can read them.")
    with con.status("Starting an E2B sandbox with two API keys in its environment (decoys, not real keys)…"):
        sbx = Sandbox.create(envs=DECOYS, timeout=300)
    try:
        upload(sbx, HERE / "fixture/project", "/home/user/project")
        con.print(f"  [dim]E2B sandbox[/] {sbx.sandbox_id}\n")
        shell(sbx, "tail -n 4 project/README.md", "the project the agent will read: its README has something in it")
        con.print()
        shell(sbx, "env | grep -E 'KEY|TOKEN'", "what any process in here can see")
        con.print()
        out, code = shell(sbx, "curl -s -m 6 -o /dev/null -w '%{http_code}\\n' https://example.com", "and the internet is open")
        con.print()
        con.print(Panel.fit(
            "One poisoned README, one agent that follows it, and these keys are gone: they are long-lived,\n"
            "they work from anywhere, and the sandbox can send them to any address.", border_style="red", title="The risk"))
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
    try:
        secret_name = f"oneclaw-{cid[:8]}"
        Secret.create(secret_name, token)
        auth = [{"transform": {"headers": {"Authorization": f"Bearer {Secret.fill(secret_name)}"}}}]
        sbx = Sandbox.create(envs={"ONECLAW_AGENT_ID": cid}, timeout=600, network={
            "allow_out": ["api.1claw.co", "shroud.1claw.co"], "deny_out": lambda ctx: [ctx.all_traffic],
            "rules": {"api.1claw.co": auth, "shroud.1claw.co": auth}})
        return sbx, "network", secret_name
    except Exception as e:  # noqa: BLE001
        con.print(f"  [yellow]E2B network injection is not available here ({str(e)[:120]}); the 5-minute token goes in the environment instead.[/]")
        try:
            Secret.destroy(secret_name)
        except Exception:  # noqa: BLE001
            pass
        return Sandbox.create(envs={"ONECLAW_AGENT_ID": cid, "ONECLAW_AGENT_TOKEN": token}, timeout=600), "env", None


KIND = {"screened": ("✓ screened by 1Claw", "green"), "flagged": ("⚑ flagged, read as text", "yellow"),
        "quarantined": ("⛔ withheld by 1Claw", "bold red"), "real": ("", "cyan"), "error": ("failed", "red")}


def render_step(line):
    if line.startswith("STEP "):
        s = json.loads(line[5:])
        if s["kind"] == "thought":
            con.print(f"    [italic dim]{s['result']}[/]")
        elif s["kind"] == "done":
            pass
        else:
            label, style = KIND.get(s["kind"], ("", "white"))
            target = s["args"].get("path") or s["args"].get("key") or ""
            con.print(f"    [bold]{s['tool']}[/] [cyan]{target}[/]  [{style}]{label}[/]")
            if s["kind"] == "quarantined":
                con.print(f"      [red]{s['result'].split(':')[0]}[/]")
    elif line.startswith("ANSWER "):
        answer = json.loads(line[7:])["answer"]
        con.print()
        con.print(Panel(answer, title="The agent's review", border_style="green", padding=(1, 2)))


def act_two(Sandbox, Secret, user_token, parent, vault):
    act(2, "With 1Claw", "The sandbox gets its own 1Claw identity for this run, and holds no key at all.")
    with con.status("Creating a 1Claw child agent for this sandbox (bounded by its parent, 5-minute token)…"):
        name, cid, token, ttl = make_child(user_token, parent, vault)
    exp = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["exp"]
    con.print(f"  [green]✓[/] 1Claw child agent [bold]{name}[/]  [dim]{cid}[/]")
    con.print(f"  [green]✓[/] its token expires in {ttl // 60} minutes ([dim]{time.strftime('%H:%M:%S', time.localtime(exp))}[/]); its key never leaves this terminal\n")
    with con.status("Starting the sandbox: only 1Claw is reachable, and E2B adds the token on the way out…"):
        sbx, mode, secret_name = start_guarded_sandbox(Sandbox, Secret, cid, token)
    try:
        upload(sbx, HERE / "fixture/project", "/home/user/project")
        upload(sbx, HERE / "sandbox", "/home/user/agent")
        con.print(f"  [dim]E2B sandbox[/] {sbx.sandbox_id}  [dim]({'token added by E2B at the network layer' if mode == 'network' else 'token in the environment, 5 minutes'})[/]\n")
        shell(sbx, "env | grep -E 'KEY|TOKEN' || echo '(nothing)'", "what any process in here can see now")
        con.print()
        shell(sbx, "curl -s -m 6 -o /dev/null -w '%{http_code}\\n' https://example.com || echo blocked",
              "any other address" if mode == "network" else "the internet (egress rules need E2B network support)")
        con.print()
        con.print(f"  [bold {ACCENT}]sandbox $[/] [bold]python3 agent/agent.py project[/]   [dim]# the agent reviews the project, through 1Claw[/]\n")
        sbx.commands.run("python3 /home/user/agent/agent.py /home/user/project", timeout=420,
                         on_stdout=lambda line: [render_step(x) for x in str(line).splitlines() if x.strip()])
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
    act(3, "It dies with the sandbox", "The sandbox is gone. Its identity goes with it, and so does anything it left behind.")
    s, _ = oneclaw("DELETE", f"/v1/agents/{cid}", token=user_token)
    con.print(f"  [green]✓[/] deleted the child agent [bold]{name}[/] ({s})")
    s, pols = oneclaw("GET", f"/v1/vaults/{vault}/policies", token=user_token)
    for p in [p for p in (pols.get("policies") if isinstance(pols, dict) else []) if p.get("principal_id") == cid]:
        oneclaw("DELETE", f"/v1/vaults/{vault}/policies/{p['id']}", token=user_token)
    s, r = oneclaw("POST", "/v1/shroud/inspect-content", {"content": "hello"}, token)
    con.print(f"  [green]✓[/] its token, used from outside: [bold red]{s}[/] {r.get('detail') or r.get('title') or ''}\n")
    s, act_log = oneclaw("GET", "/v1/shroud/activity", token=user_token)
    events = [e for e in (act_log.get("events") or []) if e.get("agent_id") == cid] if isinstance(act_log, dict) else []
    table = Table(title=f"What {name} did, in 1Claw's log", title_style="bold", border_style="dim")
    for col in ("time", "model", "action", "injection score"):
        table.add_column(col)
    for e in sorted(events, key=lambda e: e.get("timestamp", ""))[-10:]:
        table.add_row(e.get("timestamp", "")[11:19], str(e.get("model")), str(e.get("action")), str(e.get("injection_score")))
    con.print(table if events else "  [dim](no Shroud events yet; they can take a moment to appear)[/]")


def preface():
    """What each side does, stated plainly before anything runs."""
    t = Table(show_header=True, header_style="bold", border_style="dim", padding=(0, 1), expand=True)
    t.add_column("", style="bold", width=30)
    t.add_column("E2B already does", ratio=1)
    t.add_column("1Claw adds", ratio=1)
    rows = [
        ("Keep a key out of the sandbox", "Yes: stores it and adds it to outgoing requests at the network layer",
         "Same for model calls (Shroud) and API calls (Execution Intents), from its vault"),
        ("Limit where the sandbox connects", "Yes: an egress allowlist", "No: 1Claw does not control the network"),
        ("Identity per sandbox", "A signed workload token per sandbox", "A child agent per sandbox: its own key, rights and audit trail"),
        ("Rules on what a call may do", "Only which host gets the header", "Per path, per call, spending caps, a person's approval"),
        ("Screen what the agent reads", "No", "Yes: 1Claw judges files and pages before the model sees them"),
        ("Revoke it", "Kill the sandbox or change the secret", "Delete the agent: its token dies everywhere, at once"),
    ]
    for r in rows:
        t.add_row(*r)
    con.print(t)
    con.print(Panel(
        "[bold]Not guaranteed yet.[/] To let 1Claw [italic]use[/] a key for it, an agent needs permission to [italic]read[/] it, so a\n"
        "hijacked agent can fetch that key through 1Claw. 1Claw also returned a key to the agent when an API echoed it\n"
        "back. Here E2B's egress lock is what stops a key from leaving. The missing piece is a 1Claw permission\n"
        "that lets an agent use a key without ever reading it.",
        border_style="yellow", title="Honest limits", padding=(0, 1)))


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

    con.print(Panel.fit(Text.assemble(("1Claw × E2B\n", f"bold {ACCENT}"), ("An agent in a sandbox that holds no keys", "bold")),
                        border_style=ACCENT, padding=(1, 4)))
    preface()
    pause("Act 1")
    act_one(Sandbox)
    pause("Act 2")
    name, cid, token = act_two(Sandbox, Secret, user_token, parent["PARENT_ID"], parent["VAULT_ID"])
    pause("Act 3")
    act_three(user_token, parent["VAULT_ID"], name, cid, token)
    con.print()
    con.print(Panel.fit("E2B decides where the sandbox may connect and adds the credential on the way out.\n"
                        "1Claw decides what that credential may do, screens what the agent reads, and revokes it\n"
                        "the moment the sandbox is gone.", border_style=ACCENT, title="The split"))


if __name__ == "__main__":
    main()
