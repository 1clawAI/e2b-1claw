"""E2B sandboxes that hold no keys: each gets its own 1Claw identity, injected by E2B at the network layer.

    from e2b_oneclaw import OneClaw

    oc = OneClaw.from_env()
    with oc.sandbox() as sbx:                       # an e2b.Sandbox
        sbx.commands.run("python3 -c 'import oneclaw_sandbox as oc; print(oc.chat(\"hi\"))'")
    # on exit: sandbox killed, its 1Claw agent deleted (token revoked), E2B secret destroyed
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import Settings
from .identity import SandboxIdentity, _token_exp, create_identity, mint_token, revoke_identity

ONECLAW_HOSTS = ("api.1claw.co", "shroud.1claw.co")
HELPER = Path(__file__).parent / "inside" / "oneclaw_sandbox.py"
HELPER_DIR = "/home/user/.oneclaw"
log = logging.getLogger(__name__)


class OneClaw:
    """Hands out E2B sandboxes, each acting as its own short-lived 1Claw child agent."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = settings.oneclaw_client()
        self._live: dict[str, tuple] = {}

    @classmethod
    def from_env(cls, env_file: str | os.PathLike | None = None) -> OneClaw:
        """Settings from the environment and the nearest .env (or `env_file`)."""
        return cls(Settings.from_env(env_file=env_file))

    @contextmanager
    def sandbox(self, *, template: str | None = None, timeout: int = 300, token_ttl_seconds: int = 300,
                allow_out: Iterable[str] = (), envs: dict[str, str] | None = None,
                secret_paths: tuple[str, ...] | None = None, name: str | None = None,
                install_helper: bool = True, memory_enabled: bool = False,
                memory_namespaces: list[str] | None = None, **create_kwargs) -> Iterator[object]:
        """A sandbox whose only credential is a 1Claw token that E2B adds on the way out.

        allow_out   extra hosts the sandbox may reach (for example "pypi.org"); by default only 1Claw.
        timeout     the sandbox's lifetime in seconds. If it outlives the token, the token is refreshed in the
                    background (E2B's stored secret is updated; nothing changes inside the sandbox).
        secret_paths vault paths the child may read. Defaults to `providers/**` (Shroud needs the provider key),
                    or to none at all under 1Claw token billing, where no provider key is stored.
        The yielded object is a normal e2b.Sandbox with an extra `.oneclaw` attribute (a SandboxIdentity)."""
        sbx = self.start(template=template, timeout=timeout, token_ttl_seconds=token_ttl_seconds, allow_out=allow_out,
                         envs=envs, secret_paths=secret_paths, name=name, install_helper=install_helper,
                         memory_enabled=memory_enabled, memory_namespaces=memory_namespaces, **create_kwargs)
        try:
            yield sbx
        finally:
            self.stop(sbx)

    def start(self, *, template=None, timeout=300, token_ttl_seconds=300, allow_out=(), envs=None,
              secret_paths=None, name=None, install_helper=True, memory_enabled=False,
              memory_namespaces=None, **create_kwargs):
        """Like `sandbox()` without the `with`: call `stop(sbx)` yourself."""
        from e2b import Sandbox, Secret

        s = self.settings
        if secret_paths is None:
            secret_paths = () if s.token_billing else ("providers/**",)
        timings, t = {}, time.monotonic()
        identity = create_identity(self.client, s.parent_agent_id, s.vault_id, name=name,
                                   token_ttl_seconds=token_ttl_seconds, secret_paths=secret_paths,
                                   memory_enabled=memory_enabled, memory_namespaces=memory_namespaces)
        timings["1Claw agent"], t = time.monotonic() - t, time.monotonic()
        secret_name = f"oneclaw-{identity.agent_id[:8]}-{secrets.token_hex(3)}"
        sbx = None
        try:
            Secret.create(secret_name, identity.token, metadata={"oneclaw_agent_id": identity.agent_id})
            timings["E2B secret"], t = time.monotonic() - t, time.monotonic()
            inject = [{"transform": {"headers": {"Authorization": f"Bearer {Secret.fill(secret_name)}"}}}]
            # E2B adds the token by re-signing HTTPS with its own CA, installed in the system store. Node ships its own CA
            # list and would reject those connections, so point it at the system bundle too (Python and curl use it already).
            env = {"ONECLAW_AGENT_ID": identity.agent_id, "NODE_EXTRA_CA_CERTS": "/etc/ssl/certs/ca-certificates.crt",
                   **{k: os.environ[k] for k in ("ONECLAW_PROVIDER", "ONECLAW_MODEL") if os.environ.get(k)}, **(envs or {})}
            if install_helper:
                env["PYTHONPATH"] = HELPER_DIR + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            sbx = Sandbox.create(
                template, timeout=timeout, envs=env,
                metadata={"oneclaw_agent_id": identity.agent_id, "oneclaw_agent": identity.name, **create_kwargs.pop("metadata", {})},
                network={"allow_out": [*ONECLAW_HOSTS, *allow_out], "deny_out": lambda ctx: [ctx.all_traffic],
                         "rules": {host: inject for host in ONECLAW_HOSTS}},
                **create_kwargs)
            timings["E2B sandbox"], t = time.monotonic() - t, time.monotonic()
            self.client.agents.update(identity.agent_id, description=f"E2B sandbox {sbx.sandbox_id}")
            if install_helper:
                sbx.files.write(f"{HELPER_DIR}/oneclaw_sandbox.py", HELPER.read_text())
            timings["setup inside"] = time.monotonic() - t
        except Exception:
            self._cleanup(sbx, identity, secret_name)
            raise
        sbx.oneclaw = identity
        sbx.oneclaw_timings = timings  # seconds per startup step, for diagnosing a slow start
        stop = threading.Event()
        if timeout > token_ttl_seconds * 0.8:
            threading.Thread(target=self._refresh, args=(identity, secret_name, stop), daemon=True).start()
        self._live[sbx.sandbox_id] = (identity, secret_name, stop)
        return sbx

    def stop(self, sbx) -> None:
        """Kill the sandbox and revoke its identity. Safe to call twice."""
        entry = self._live.pop(sbx.sandbox_id, None)
        if entry:
            identity, secret_name, stop = entry
            stop.set()
            self._cleanup(sbx, identity, secret_name)

    def _refresh(self, identity: SandboxIdentity, secret_name: str, stop: threading.Event) -> None:
        from e2b import Secret

        while not stop.wait(max(30, (identity.expires_at - time.time()) / 2)):
            try:
                token = mint_token(identity.agent_id, identity.api_key)
                Secret.update(secret_name, token)
                identity.token, identity.expires_at = token, _token_exp(token)
            except Exception as e:  # noqa: BLE001  try again at the next tick; the old token is still valid until then
                log.warning("could not refresh the token for %s: %s", identity.name, e)

    def _cleanup(self, sbx, identity: SandboxIdentity, secret_name: str) -> None:
        from e2b import Secret

        for step in (lambda: sbx and sbx.kill(), lambda: revoke_identity(self.client, identity),
                     lambda: Secret.destroy(secret_name)):
            try:
                step()
            except Exception as e:  # noqa: BLE001  keep going: the remaining steps still matter
                log.warning("cleanup step failed for %s: %s", identity.name, e)
