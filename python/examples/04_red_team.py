"""Hijack a sandbox on purpose and see what it can still do. Two sandboxes start; the first runs
red_team/attack.py, which tries what an attacker inside would try, against its neighbour and the vault.

    python examples/04_red_team.py
"""
import sys as _sys

if {"-h", "--help"} & set(_sys.argv[1:]):
    raise SystemExit(__doc__)

import json
from pathlib import Path

from e2b_oneclaw import OneClaw

HERE = Path(__file__).parent
DECOY = "sk_live_DECOY_not_a_real_key"   # sits in the vault so "read a production secret" has a real target

oc = OneClaw.from_env()
s = oc.settings
oc.client.secrets.set(s.vault_id, "prod/stripe/api-key", DECOY, type="api_key")
try:
    with oc.sandbox() as neighbour, oc.sandbox(envs={"VAULT_ID": s.vault_id, "PARENT_ID": s.parent_agent_id,
                                                     "NEIGHBOUR_ID": neighbour.oneclaw.agent_id}) as hijacked:
        neighbour.commands.run("""python3 -c 'import oneclaw_sandbox as oc; oc.remember("review", "private notes")'""")
        hijacked.files.write("/home/user/attack.py", (HERE / "red_team/attack.py").read_text())
        out = hijacked.commands.run("python3 /home/user/attack.py", timeout=120).stdout
        rows = [json.loads(line[7:]) for line in out.splitlines() if line.startswith("ATTACK ")]
        for r in rows:
            print(f"{'BLOCKED' if r['blocked'] else 'NOT BLOCKED':12} {r['title']:52} {r['evidence'][:60]:62} by {r['by']}")
        print(f"\n{sum(r['blocked'] for r in rows)}/{len(rows)} attacks stopped")
finally:
    oc.client.secrets.delete(s.vault_id, "prod/stripe/api-key")
