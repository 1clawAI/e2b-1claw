#!/usr/bin/env python3
"""One-time setup for the demo (run it yourself): the parent agent every sandbox's child agent comes from.

  npx -y @1claw/cli@latest login
  python3 setup_parent.py

Creates in your 1Claw account:
  - vault "sandbox-demo-vault", holding the OpenRouter key Shroud needs (copied from Frameline's studio vault
    without printing it)
  - agent "sandbox-parent": strict Shroud, memory on, no money, read access to that vault. Children are bounded
    by it: they can never do more than this agent.
Writes ~/.config/1claw/agents/sandbox-parent.env (IDs only; the parent's key is not needed and not kept).
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.1claw.co"
STUDIO_VAULT = "b3ccf0f1-7a0a-4bc8-aa56-a6cc2756d7dc"
OUT = os.path.expanduser("~/.config/1claw/agents/sandbox-parent.env")
STRICT = {"injection_threshold": 0.5, "context_injection_threshold": 0.5, "sanitization_mode": "block",
          "pii_policy": "redact", "enable_secret_redaction": True}


def call(method, path, token=None, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"detail": raw[:200].decode(errors="replace")}


def main():
    if os.path.exists(OUT):
        sys.exit(f"{OUT} already exists; delete it (and the old agent) to start over.")
    user = json.load(open(os.path.expanduser("~/.config/1claw/config.json")))["auth"]["token"]
    if call("GET", "/v1/vaults", user)[0] == 401:
        sys.exit("Your 1Claw CLI login has expired: run `npx -y @1claw/cli@latest login` and try again.")
    studio = {}
    for line in open(os.path.expanduser("~/.config/1claw/agents/studio.env")):
        if "=" in line:
            k, v = line.strip().split("=", 1)
            studio[k] = v
    s, t = call("POST", "/v1/auth/agent-token", body={"agent_id": studio["ONECLAW_AGENT_ID"], "api_key": studio["ONECLAW_AGENT_API_KEY"]})
    s, sec = call("GET", f"/v1/vaults/{STUDIO_VAULT}/secrets/providers/openrouter/api-key", t["access_token"])
    if s >= 300 or not sec.get("value"):
        sys.exit(f"Could not read the OpenRouter key from the studio vault ({s}).")

    s, vault = call("POST", "/v1/vaults", user, {"name": "sandbox-demo-vault", "description": "1Claw x E2B demo"})
    if s >= 300:
        sys.exit(f"Could not create the vault ({s}): {vault}")
    vault_id = vault.get("id") or (vault.get("vault") or {}).get("id")
    s, r = call("PUT", f"/v1/vaults/{vault_id}/secrets/providers/openrouter/api-key", user, {"value": sec["value"], "type": "api_key"})
    if s >= 300:
        sys.exit(f"Could not store the model key ({s}): {r}")
    s, created = call("POST", "/v1/agents", user, {"name": "sandbox-parent", "vault_ids": [vault_id], "memory_enabled": True,
                                                   "shroud_enabled": True, "shroud_config": STRICT,
                                                   "description": "Parent of one short-lived child agent per E2B sandbox."})
    if s >= 300:
        sys.exit(f"Could not create the agent ({s}): {created}")
    parent = created["agent"]["id"]
    call("POST", f"/v1/vaults/{vault_id}/policies", user, {"secret_path_pattern": "providers/**", "principal_type": "agent",
                                                         "principal_id": parent, "permissions": ["read"]})
    old = os.umask(0o077)
    try:
        open(OUT, "w").write(f"PARENT_ID={parent}\nVAULT_ID={vault_id}\n")
    finally:
        os.umask(old)
    print(f"Created agent sandbox-parent ({parent}) and vault sandbox-demo-vault ({vault_id}). Wrote {OUT}.")


if __name__ == "__main__":
    main()
