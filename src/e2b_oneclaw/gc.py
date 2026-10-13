"""`e2b-oneclaw-gc`: delete child agents whose sandbox is gone.

`OneClaw.sandbox()` cleans up after itself, but a host process that crashes or is killed cannot. Run this from a
cron job or at startup: any child of the parent agent with no running E2B sandbox is deleted, which revokes its
token. Use --dry-run to see what it would do.
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

from .config import ConfigError, Settings


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="e2b-oneclaw-gc", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--min-age", type=int, default=120,
                    help="only delete children older than this many seconds, so a sandbox that is still starting is safe (default 120)")
    args = ap.parse_args(argv)
    try:
        s = Settings.from_env()
    except ConfigError as e:
        sys.exit(str(e))
    from e2b import Sandbox

    client = s.oneclaw_client()
    running, pages = set(), Sandbox.list()
    while pages.has_next:
        running |= {(info.metadata or {}).get("oneclaw_agent_id") for info in pages.next_items()}
    resp = client.agents.list_children(s.parent_agent_id)
    if resp.error:
        sys.exit(f"Could not list the parent's children ({resp.meta.status}): {resp.error.message}")
    children = resp.data.get("agents", resp.data) if isinstance(resp.data, dict) else resp.data or []
    def age(c):
        try:
            return time.time() - datetime.fromisoformat(c["created_at"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            return float("inf")
    orphans = [c for c in children if c["id"] not in running and age(c) >= args.min_age]
    policies = (client.policies.list(s.vault_id).data or {}).get("policies", [])
    for c in orphans:
        print(f"  {'·  would delete' if args.dry_run else '✗  deleted'}  {c.get('name')}  ({c['id']})")
        if not args.dry_run:
            client.agents.delete(c["id"])
            for p in policies:
                if p.get("principal_id") == c["id"]:
                    client.policies.delete(s.vault_id, p["id"])
    young = sum(1 for c in children if c["id"] not in running and age(c) < args.min_age)
    print(f"  {len(children)} child agents: {len(children) - len(orphans) - young} with a running sandbox, "
          f"{young} too new to judge, {len(orphans)} orphaned" + (" (dry run: nothing deleted)" if args.dry_run and orphans else "") + ".")


if __name__ == "__main__":
    main()
