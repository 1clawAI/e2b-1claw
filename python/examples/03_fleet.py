"""Many sandboxes, one identity each. Revoking one leaves the others working, and 1Claw's log tells them apart.

    python examples/03_fleet.py
"""
import sys as _sys

if {"-h", "--help"} & set(_sys.argv[1:]):
    raise SystemExit(__doc__)

import concurrent.futures as cf
import json
import urllib.error
import urllib.request

from e2b_oneclaw import OneClaw


def status_from_outside(token):
    """What 1Claw says to this token now, from this machine."""
    req = urllib.request.Request("https://api.1claw.co/v1/shroud/inspect-content", method="POST",
                                 data=json.dumps({"content": "hello"}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


oc = OneClaw.from_env()
with cf.ThreadPoolExecutor() as pool:
    fleet = list(pool.map(lambda i: oc.start(name=None, timeout=300), range(3)))
try:
    for sbx in fleet:
        print(f"{sbx.sandbox_id}  →  1Claw agent {sbx.oneclaw.name}")

    victim = fleet[1]
    print(f"\nstopping {victim.sandbox_id} …")
    oc.stop(victim)
    for sbx in fleet:
        print(f"{sbx.oneclaw.name}: token answers {status_from_outside(sbx.oneclaw.token)}"
              + ("   (revoked with its sandbox)" if sbx is victim else ""))
finally:
    for sbx in fleet:
        oc.stop(sbx)
