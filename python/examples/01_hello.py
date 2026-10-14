"""The smallest useful thing: a model call from inside an E2B sandbox that holds no key.

    python examples/01_hello.py
"""
import sys as _sys

if {"-h", "--help"} & set(_sys.argv[1:]):
    raise SystemExit(__doc__)

from e2b_oneclaw import OneClaw

oc = OneClaw.from_env()

with oc.sandbox() as sbx:
    print(f"sandbox {sbx.sandbox_id} runs as 1Claw agent {sbx.oneclaw.name}")

    # Nothing secret in here: no API key, no 1Claw token.
    print(sbx.commands.run("env | grep -ciE 'key|token' || true").stdout.strip(), "credentials in the environment")

    # Yet the model call works: E2B adds the sandbox's 1Claw token on the way out, and 1Claw Shroud adds the model key.
    reply = sbx.commands.run("""python3 -c 'import oneclaw_sandbox as oc; print(oc.chat("Say hello in five words."))'""")
    print("model:", reply.stdout.strip())

# Leaving the block killed the sandbox and deleted its 1Claw agent, so its token no longer works anywhere.
