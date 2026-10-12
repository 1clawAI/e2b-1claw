"""`e2b-oneclaw-setup`: run once. Creates, in your 1Claw account:

  - a vault holding your model provider's key (Shroud uses it for the sandboxes; they never see it)
  - a parent agent with strict guardrails. Every sandbox gets a child of it, and a child can never do more than
    its parent.

and writes their IDs to .env. Your provider key is read from the environment (OPENROUTER_API_KEY, OPENAI_API_KEY,
ANTHROPIC_API_KEY, GOOGLE_API_KEY) or asked for without echoing; it is never printed or written to disk here.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from .config import ConfigError, Settings, load_dotenv

STRICT = {"injection_threshold": 0.5, "context_injection_threshold": 0.5, "sanitization_mode": "block",
          "pii_policy": "redact", "enable_secret_redaction": True}
PROVIDERS = {"openrouter": "OPENROUTER_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
             "google": "GOOGLE_API_KEY"}
# The default model per provider. Only models this starter has been tested with are listed; for the others, pass
# --model with a model name your provider account can use.
DEFAULT_MODEL = {"openrouter": "deepseek/deepseek-v4.1-flash"}


def check_key(provider: str, key: str) -> None:
    """Catch a mistyped or revoked key before it is stored. Only OpenRouter has a cheap check here; for other
    providers, e2b-oneclaw-verify makes a real model call."""
    if provider != "openrouter":
        return
    req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
    try:
        urllib.request.urlopen(req, timeout=20).close()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            sys.exit(f"OpenRouter does not accept that key ({e.code}). Check it at https://openrouter.ai/settings/keys "
                     "and paste it again: the prompt does not echo, so a partial paste is easy to miss.")
    except OSError:
        pass  # OpenRouter unreachable from here: e2b-oneclaw-verify will still catch a bad key


def update_key(settings: Settings, provider: str, env_file: str) -> None:
    key = os.environ.get(PROVIDERS[provider]) or getpass.getpass(f"new {provider} API key (not echoed): ").strip()
    if not key:
        sys.exit("No provider key given.")
    check_key(provider, key)
    r = settings.oneclaw_client().secrets.set(settings.vault_id, f"providers/{provider}/api-key", key, type="api_key")
    if r.error:
        sys.exit(f"Could not store the key ({r.meta.status}): {r.error.message}")
    print(f"Stored the new {provider} key in vault {settings.vault_id}. Next: e2b-oneclaw-verify")


def write_env(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text().splitlines() if path.exists() else []
    lines = [ln for ln in lines if ln.split("=", 1)[0].strip() not in values]
    lines += [f"{k}={v}" for k, v in values.items()]
    old = os.umask(0o077)
    try:
        path.write_text("\n".join(lines) + "\n")
    finally:
        os.umask(old)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="e2b-oneclaw-setup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", choices=sorted(PROVIDERS), default="openrouter", help="the model provider Shroud calls (default: openrouter)")
    ap.add_argument("--model", help="the model the sandboxes call (default for openrouter: deepseek/deepseek-v4.1-flash)")
    ap.add_argument("--name", default="e2b-sandboxes", help="name for the vault and the parent agent")
    ap.add_argument("--env-file", default=".env")
    ap.add_argument("--update-key", action="store_true",
                    help="replace the provider key in the vault this .env already names (nothing else changes)")
    args = ap.parse_args(argv)

    if args.update_key:
        load_dotenv(args.env_file)
        try:
            settings = Settings.from_env()
        except ConfigError as e:
            sys.exit(str(e))
        return update_key(settings, os.environ.get("ONECLAW_PROVIDER") or args.provider, args.env_file)

    model = args.model or DEFAULT_MODEL.get(args.provider)
    if not model:
        sys.exit(f"Pass --model with a {args.provider} model name your account can use (for example the one your app uses today).")
    load_dotenv(args.env_file)
    try:
        settings = Settings.from_env(require_parent=False)
    except ConfigError as e:
        sys.exit(str(e))
    if settings.parent_agent_id and settings.vault_id:
        sys.exit(f"{args.env_file} already names a parent agent and vault. To replace the provider key, run "
                 "`e2b-oneclaw-setup --update-key`; to start over, remove those two lines.")

    key = os.environ.get(PROVIDERS[args.provider]) or getpass.getpass(f"{args.provider} API key (not echoed): ").strip()
    if not key:
        sys.exit("No provider key given.")
    check_key(args.provider, key)
    client = settings.oneclaw_client()
    made = {}

    def ok(resp, what):
        if resp.error:
            # Undo what this run created, so a failed setup leaves nothing behind (and no stored key).
            if made.get("parent"):
                client.agents.delete(made["parent"])
            if made.get("vault"):
                client.vaults.delete(made["vault"])
            sys.exit(f"Could not {what} ({resp.meta.status}): {resp.error.message}" + (" Nothing was left behind." if made else ""))
        return resp.data or {}

    vault = ok(client.vaults.create(name=f"{args.name}-vault", description="Model keys for E2B sandboxes (used by 1Claw Shroud)"), "create the vault")
    made["vault"] = vault_id = vault.get("id") or (vault.get("vault") or {}).get("id")
    ok(client.secrets.set(vault_id, f"providers/{args.provider}/api-key", key, type="api_key"), "store the provider key")
    parent = ok(client.agents.create(name=f"{args.name}-parent", description="Parent of one short-lived child agent per E2B sandbox",
                                     shroud_enabled=True, shroud_config=STRICT, vault_ids=[vault_id]), "create the parent agent")
    made["parent"] = parent_id = (parent.get("agent") or parent)["id"]
    ok(client.agents.update(parent_id, memory_enabled=True), "turn on agent memory")
    ok(client.policies.create(vault_id, principal_type="agent", principal_id=parent_id, secret_path_pattern="providers/**",
                              permissions=["read"]), "let the parent use the provider key")
    write_env(Path(args.env_file), {"ONECLAW_PARENT_AGENT_ID": parent_id, "ONECLAW_VAULT_ID": vault_id,
                                    "ONECLAW_PROVIDER": args.provider, "ONECLAW_MODEL": model})
    print(f"Created vault {args.name}-vault ({vault_id}) and parent agent {args.name}-parent ({parent_id}).")
    print(f"Wrote their IDs, the provider ({args.provider}) and model ({model}) to {args.env_file}. Next: e2b-oneclaw-verify")


if __name__ == "__main__":
    main()
