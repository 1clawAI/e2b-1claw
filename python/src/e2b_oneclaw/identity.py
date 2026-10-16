"""One 1Claw child agent per sandbox: bounded by a parent agent, its own key, a short-lived token.

The child's API key never leaves this process. Only its token goes to E2B, which adds it to the sandbox's requests
for 1Claw at the network layer. Deleting the child revokes that token everywhere at once.
"""
from __future__ import annotations

import base64
import json
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .config import API


class OneClawError(RuntimeError):
    pass


def _check(resp, what):
    if resp.error:
        raise OneClawError(f"1Claw could not {what} ({resp.meta.status}): {resp.error.message}")
    return resp.data or {}


@dataclass
class SandboxIdentity:
    """The 1Claw agent one sandbox acts as. `token` is what E2B injects; `api_key` stays on the host."""

    agent_id: str
    name: str
    vault_id: str
    token: str = field(repr=False)
    api_key: str = field(repr=False)
    expires_at: float = 0.0
    policy_ids: list[str] = field(default_factory=list)

    @property
    def seconds_left(self) -> int:
        return max(0, int(self.expires_at - time.time()))


def _token_exp(token: str) -> float:
    return float(json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["exp"])


def mint_token(agent_id: str, api_key: str) -> str:
    """Exchange the child's key for a fresh token (no SDK client state involved, so it is safe from threads)."""
    req = urllib.request.Request(f"{API}/v1/auth/agent-token", method="POST",
                                 data=json.dumps({"agent_id": agent_id, "api_key": api_key}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())["access_token"]
    except urllib.error.HTTPError as e:
        raise OneClawError(f"the sandbox's agent could not sign in ({e.code}): {e.read()[:200].decode(errors='replace')}") from None


def create_identity(client, parent_agent_id: str, vault_id: str, *, name: str | None = None,
                    token_ttl_seconds: int = 300, secret_paths: tuple[str, ...] = ("providers/**",),
                    description: str = "", memory_enabled: bool = False,
                    memory_namespaces: list[str] | None = None) -> SandboxIdentity:
    """Create a child agent for one sandbox.

    `secret_paths` are the vault paths the child may use. Shroud needs the model provider's key, so the default is
    `providers/**`; give the child nothing else unless the sandbox needs it. Set `memory_enabled` to give the child
    durable 1Claw memory, which it needs to read or write a whiteboard (off by default). `memory_namespaces` restricts
    that memory to the given namespaces; otherwise enabling memory allowlists only the child's own `child:<id>`."""
    name = name or f"e2b-{time.strftime('%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    created = _check(client.agents.create_child(parent_agent_id, name, description=description or "E2B sandbox",
                                                vault_ids=[vault_id]), "create the sandbox's child agent")
    agent_id, api_key = created["agent"]["id"], created["api_key"]
    identity = SandboxIdentity(agent_id, name, vault_id, token="", api_key=api_key)
    try:
        # A child's token lifetime (and memory, if the caller wants a whiteboard) can only be set after it exists.
        update = {"token_ttl_seconds": token_ttl_seconds}
        if memory_enabled:
            update["memory_enabled"] = True
        if memory_namespaces is not None:
            update["memory_namespace_allowlist"] = memory_namespaces
        _check(client.agents.update(agent_id, **update), "set the token lifetime")
        for path in secret_paths:
            pol = _check(client.policies.create(vault_id, principal_type="agent", principal_id=agent_id,
                                                secret_path_pattern=path, permissions=["read"]), f"grant {path}")
            identity.policy_ids.append(pol.get("id") or (pol.get("policy") or {}).get("id"))
        identity.token = mint_token(agent_id, api_key)
        identity.expires_at = _token_exp(identity.token)
    except Exception:
        revoke_identity(client, identity)
        raise
    return identity


def revoke_identity(client, identity: SandboxIdentity) -> None:
    """Delete the child agent (its token stops working at once) and the vault policies made for it."""
    client.agents.delete(identity.agent_id)
    for pid in [p for p in identity.policy_ids if p]:
        client.policies.delete(identity.vault_id, pid)
