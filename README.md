# 1Claw × E2B: an agent in a sandbox that holds no keys

A terminal demo in three acts.

1. **The usual way.** Keys in the sandbox's environment: anything inside can read them, and the internet is open.
2. **With 1Claw.** Each sandbox gets its own 1Claw *child agent* (bounded by a parent agent, its own key, a 5-minute
   token). E2B adds the token to requests for 1Claw at the network layer and allows no other egress, so the sandbox
   holds no credential at all. The agent reviews a project whose README tries to hijack it: 1Claw withholds it, the
   agent reports the attempt.
3. **It dies with the sandbox.** The child agent is deleted, its token is revoked at once, and 1Claw's log shows what
   that sandbox's identity did.

## What each side does

| | E2B already does | 1Claw adds |
|---|---|---|
| Keep a key out of the sandbox | Stores it and adds it to outgoing requests at the network layer | Same for model calls (Shroud) and API calls (Execution Intents), from its vault |
| Limit where the sandbox connects | An egress allowlist | No: 1Claw does not control the network |
| Identity per sandbox | A signed workload token per sandbox | A child agent per sandbox: its own key, rights and audit trail |
| Rules on what a call may do | Only which host gets the header | Per path, per call, spending caps, a person's approval |
| Screen what the agent reads | No | 1Claw judges files and pages before the model sees them |
| Revoke it | Kill the sandbox or change the secret | Delete the agent: its token dies everywhere, at once |

**Not guaranteed yet.** To let 1Claw *use* a key for it, an agent needs permission to *read* it, so a hijacked agent
can fetch that key through 1Claw. In this demo, E2B's egress lock is what stops a key from leaving. The missing piece
is a 1Claw permission that lets an agent use a key without ever reading it.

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
