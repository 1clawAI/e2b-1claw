"""`e2b-oneclaw-setup`: run once. Creates, in your 1Claw account:

  - a vault holding your model provider's key (Shroud uses it for the sandboxes; they never see it)
  - a parent agent with strict guardrails. Every sandbox gets a child of it, and a child can never do more than
    its parent.

and writes their IDs to .env. Your provider key is read from the environment (OPENROUTER_API_KEY, OPENAI_API_KEY,
ANTHROPIC_API_KEY, GOOGLE_API_KEY) or asked for without echoing; it is never printed or written to disk here.

With --token-billing there is no provider key at all: 1Claw calls the model on its own account and bills your 1Claw
organisation per token (turn LLM token billing on in the 1Claw dashboard first). The vault stays empty and the
sandboxes get no vault access, so there is no model key for a hijacked sandbox to read.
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
# Under 1Claw token billing. OpenRouter is not offered there; these two were tested with a live call.
TOKEN_BILLING_MODEL = {"openai": "gpt-4o-mini", "google": "gemini-2.5-flash"}
# Under token billing 1Claw pays for model calls, so a hijacked sandbox's spending lands on your 1Claw invoice: give
# every sandbox a daily budget unless told otherwise.
TOKEN_BILLING_DAILY_BUDGET = 5.0


def limits(model: str, any_model: bool, daily_budget: float | None) -> dict:
    """The spending guardrails, as Shroud settings on the parent agent; every sandbox's agent inherits them.

    Both were tested live: a model outside the list gets 403, and a call that could take the day's spending past the
    budget gets 429 (checked before the call, against what it could cost at its max_tokens, so allow a few cents).
    Shroud's per-minute limit is not used: in testing it was not a reliable cap."""
    out: dict = {"allowed_models": None if any_model else [model]}
    if daily_budget is not None:
        out["daily_budget_usd"] = daily_budget or None  # 0 removes the budget
    return out


def set_limits(settings: Settings, model: str, any_model: bool, daily_budget: float | None) -> None:
    """Apply the guardrails to the parent agent this .env names (merged into its existing Shroud settings)."""
    client = settings.oneclaw_client()
    r = client.agents.get(settings.parent_agent_id)
    if r.error:
        sys.exit(f"Could not read the parent agent ({r.meta.status}): {r.error.message}")
    current = (r.data.get("agent") or r.data).get("shroud_config") or {}
    merged = {k: v for k, v in current.items() if v is not None} | limits(model, any_model, daily_budget)
    u = client.agents.update(settings.parent_agent_id, shroud_config={k: v for k, v in merged.items() if v is not None})
    if u.error:
        sys.exit(f"Could not update the parent agent ({u.meta.status}): {u.error.message}")
    print(f"✓ Sandboxes may call {'any model' if any_model else model}"
          + (f", up to ${merged['daily_budget_usd']:g} a day each" if merged.get("daily_budget_usd") else ", with no daily budget")
          + ". New sandboxes get this; running ones keep what they started with.")


def check_token_billing(client) -> None:
    """Stop before creating anything if 1Claw will not pay for model calls."""
    r = client.billing.llm_token_billing()
    if r.error:
        sys.exit(f"Could not read the 1Claw LLM token billing status ({r.meta.status}): {r.error.message}")
    if not (r.data.get("enabled") and r.data.get("inference_allowed")):
        sys.exit("1Claw LLM token billing is not on for this organisation. Turn it on in the 1Claw dashboard (Billing), "
                 "or run setup without --token-billing to use your own provider key.")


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
    print(f"✓ Stored the new {provider} key in vault {settings.vault_id}. Next: e2b-oneclaw-verify")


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
    ap.add_argument("--provider", choices=sorted(PROVIDERS),
                    help="the model provider Shroud calls (default: openrouter, or openai with --token-billing)")
    ap.add_argument("--model", help="the model the sandboxes call (default for openrouter: deepseek/deepseek-v4.1-flash; "
                                    "with --token-billing, openai: gpt-4o-mini, google: gemini-2.5-flash)")
    ap.add_argument("--token-billing", action="store_true",
                    help="no provider key: 1Claw calls the model and bills your 1Claw organisation per token")
    ap.add_argument("--name", default="e2b-sandboxes", help="name for the vault and the parent agent")
    ap.add_argument("--env-file", default=".env")
    ap.add_argument("--update-key", action="store_true",
                    help="replace the provider key in the vault this .env already names (nothing else changes)")
    ap.add_argument("--daily-budget", type=float, metavar="USD",
                    help=f"most a sandbox may spend on model calls per day (default: {TOKEN_BILLING_DAILY_BUDGET:g} under "
                         "--token-billing, none otherwise; 0 removes it)")
    ap.add_argument("--any-model", action="store_true",
                    help="let sandboxes call any model (default: only the model chosen here)")
    ap.add_argument("--set-limits", action="store_true",
                    help="apply --model / --any-model / --daily-budget to the parent agent this .env already names")
    args = ap.parse_args(argv)

    if args.set_limits:
        load_dotenv(args.env_file)
        try:
            settings = Settings.from_env()
        except ConfigError as e:
            sys.exit(str(e))
        model = args.model or os.environ.get("ONECLAW_MODEL")
        if not model and not args.any_model:
            sys.exit("Pass --model (or set ONECLAW_MODEL) for the model sandboxes may call, or --any-model.")
        return set_limits(settings, model, args.any_model, args.daily_budget)

    if args.update_key:
        load_dotenv(args.env_file)
        try:
            settings = Settings.from_env()
        except ConfigError as e:
            sys.exit(str(e))
        if settings.token_billing:
            sys.exit(f"{args.env_file} uses 1Claw token billing (ONECLAW_BILLING=token): there is no provider key to replace.")
        return update_key(settings, os.environ.get("ONECLAW_PROVIDER") or args.provider or "openrouter", args.env_file)

    if args.token_billing:
        args.provider = args.provider or "openai"
        if args.provider == "openrouter":
            sys.exit("OpenRouter is not available under 1Claw token billing. Use --provider openai or google, "
                     "or drop --token-billing to use your own OpenRouter key.")
    args.provider = args.provider or "openrouter"
    model = args.model or (TOKEN_BILLING_MODEL if args.token_billing else DEFAULT_MODEL).get(args.provider)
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

    from rich.console import Console
    from rich.panel import Panel
    from rich.text import Text

    from .brand import DIM, print_banner

    con = Console()
    client = settings.oneclaw_client()
    if args.token_billing:
        print_banner(con, subtitle="e2b-oneclaw-setup · 1Claw token billing: no model key anywhere, and the parent agent")
        check_token_billing(client)
        key = None
    else:
        print_banner(con, subtitle="e2b-oneclaw-setup · a vault for your model key, and the parent agent every sandbox comes from")
        key = os.environ.get(PROVIDERS[args.provider]) or getpass.getpass(f"  {args.provider} API key (not echoed): ").strip()
        if not key:
            sys.exit("No provider key given.")
        with con.status(f"  Checking the key with {args.provider}…", spinner="dots"):
            check_key(args.provider, key)
    made = {}

    def done(what, detail=""):
        con.print(Text.assemble(("  ✓  ", "bold green"), (what, ""), (f"  {detail}" if detail else "", DIM)))

    def ok(resp, what):
        if resp.error:
            # Undo what this run created, so a failed setup leaves nothing behind (and no stored key).
            if made.get("parent"):
                client.agents.delete(made["parent"])
            if made.get("vault"):
                client.vaults.delete(made["vault"])
            sys.exit(f"Could not {what} ({resp.meta.status}): {resp.error.message}" + (" Nothing was left behind." if made else ""))
        return resp.data or {}

    vault = ok(client.vaults.create(name=f"{args.name}-vault", description="Secrets for E2B sandboxes (used through 1Claw)"), "create the vault")
    made["vault"] = vault_id = vault.get("id") or (vault.get("vault") or {}).get("id")
    done(f"Created vault {args.name}-vault", vault_id + (" · empty: 1Claw token billing needs no model key" if not key else ""))
    if key:
        ok(client.secrets.set(vault_id, f"providers/{args.provider}/api-key", key, type="api_key"), "store the provider key")
        done(f"Stored your {args.provider} key in it", f"providers/{args.provider}/api-key · never printed, never on disk here")
    budget = args.daily_budget if args.daily_budget is not None else (TOKEN_BILLING_DAILY_BUDGET if args.token_billing else None)
    guardrails = {k: v for k, v in limits(model, args.any_model, budget).items() if v is not None}
    parent = ok(client.agents.create(name=f"{args.name}-parent", description="Parent of one short-lived child agent per E2B sandbox",
                                     shroud_enabled=True, shroud_config=STRICT | guardrails, vault_ids=[vault_id]), "create the parent agent")
    made["parent"] = parent_id = (parent.get("agent") or parent)["id"]
    ok(client.agents.update(parent_id, memory_enabled=True), "turn on agent memory")
    done(f"Created parent agent {args.name}-parent", f"{parent_id} · strict screening, memory on")
    done(f"Sandboxes may call {'any model' if args.any_model else model}",
         f"up to ${budget:g} a day each" if budget else "no daily budget (add one with --set-limits --daily-budget USD)")
    if key:
        ok(client.policies.create(vault_id, principal_type="agent", principal_id=parent_id, secret_path_pattern="providers/**",
                                  permissions=["read"]), "let the parent use the provider key")
        done("Let it use the provider key through 1Claw", "vault policy on providers/**")
    values = {"ONECLAW_PARENT_AGENT_ID": parent_id, "ONECLAW_VAULT_ID": vault_id, "ONECLAW_PROVIDER": args.provider, "ONECLAW_MODEL": model}
    if not key:
        values["ONECLAW_BILLING"] = "token"
    write_env(Path(args.env_file), values)
    done(f"Wrote the IDs to {args.env_file}", f"provider {args.provider} · model {model}" + (" · 1Claw token billing" if not key else ""))
    con.print()
    con.print(Panel(Text.assemble(("Ready. ", "bold green"), ("Next:  ", DIM), ("e2b-oneclaw-verify", "bold"),
                                  ("   then   ", DIM), ("python examples/01_hello.py", "bold")),
                    border_style="green", expand=False, padding=(0, 2)))


if __name__ == "__main__":
    main()
