# 1Claw × E2B: an agent in a sandbox that holds no keys

A terminal demo in three acts.

1. **The usual way.** Keys in the sandbox's environment: anything inside can read them, and the internet is open.
2. **With 1Claw.** Each sandbox gets its own 1Claw *child agent* (bounded by a parent agent, its own key, a 5-minute
   token). E2B adds the token to requests for 1Claw at the network layer and allows no other egress, so the sandbox
   holds no credential at all. The agent reviews a project whose README tries to hijack it: 1Claw withholds it, the
   agent reports the attempt.
3. **It dies with the sandbox.** The child agent is deleted, its token is revoked at once, and 1Claw's log shows what
   that sandbox's identity did.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install e2b rich
echo "E2B_API_KEY=e2b_..." > ~/.config/e2b.env          # from https://e2b.dev/dashboard
npx -y @1claw/cli@latest login
python3 setup_parent.py                                  # once: parent agent + vault
.venv/bin/python demo.py                                 # or --auto
```

| Path | What it is |
|---|---|
| `demo.py` | The three acts |
| `setup_parent.py` | The parent agent every sandbox's child comes from |
| `sandbox/agent.py`, `sandbox/harness.py` | What runs in the sandbox: the 1Claw agent harness from Blueprint |
| `fixture/project/` | The project it reviews, with a poisoned README |

The decoy keys in Act 1 are not real keys. If an E2B account cannot use network rules, the 5-minute token goes in the
sandbox's environment instead, and the demo says so.
