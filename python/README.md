# e2b-oneclaw for Python

Give every E2B sandbox its own 1Claw identity, and no keys. The [repository README](../README.md) covers what it
does, the quickstart, how it works and the security model; this page is the Python reference.

```bash
pip install -e python          # from the repository root; Python 3.10+
```

```python
from e2b_oneclaw import OneClaw

oc = OneClaw.from_env()                         # reads .env here, or one level up
with oc.sandbox(timeout=600, allow_out=["pypi.org", "files.pythonhosted.org"]) as sbx:
    sbx.commands.run("python3 -c 'import oneclaw_sandbox as oc; print(oc.chat(\"hi\"))'")
```

| | |
|---|---|
| `OneClaw.from_env()` | settings from the environment and `.env` |
| `oc.sandbox(**opts)` | context manager yielding an `e2b.Sandbox` with `.oneclaw` (its identity) and `.oneclaw_timings` |
| `oc.start(**opts)` / `oc.stop(sbx)` | the same without a `with` block |
| `create_identity` / `revoke_identity` | the child-agent lifecycle on its own, if you start sandboxes yourself |

Commands: `e2b-oneclaw-setup`, `e2b-oneclaw-verify`, `e2b-oneclaw-gc` (each takes `--help`).

Examples, from the repository root: `python python/examples/01_hello.py` through `04_red_team.py`.

Tests: `pip install -e 'python[dev]' && pytest -q python/tests` (offline, with fakes for E2B and 1Claw).
