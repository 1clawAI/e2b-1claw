/**
 * One 1Claw child agent per sandbox: bounded by a parent agent, its own key, a short-lived token.
 *
 * The child's API key never leaves this process. Only its token goes to E2B, which adds it to the sandbox's requests
 * for 1Claw at the network layer. Deleting the child revokes that token everywhere at once.
 */
import { randomBytes } from "node:crypto";
import { API, jwtExp } from "./config.js";

export class OneClawError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
  }
}

/** The part of the 1Claw SDK client this module uses: its authenticated HTTP layer. */
export interface OneclawHttp {
  http: { request<T>(method: string, path: string, options?: { body?: unknown }): Promise<{ data: T | null; error: { message: string } | null; meta?: { status: number } }> };
}

export interface SandboxIdentity {
  agentId: string;
  name: string;
  vaultId: string;
  /** What E2B injects. Never pass it into the sandbox. */
  token: string;
  /** The child's own key; stays in this process. */
  apiKey: string;
  expiresAt: number;
  policyIds: string[];
}

async function call<T>(client: OneclawHttp, method: string, path: string, what: string, body?: unknown): Promise<T> {
  const r = await client.http.request<T>(method, path, body === undefined ? undefined : { body });
  if (r.error) throw new OneClawError(`1Claw could not ${what} (${r.meta?.status ?? "?"}): ${r.error.message}`, r.meta?.status);
  return (r.data ?? {}) as T;
}

/** Exchange the child's key for a fresh token (a plain request, so it is safe to call from a refresh timer). */
export async function mintToken(agentId: string, apiKey: string): Promise<string> {
  const res = await fetch(`${API}/v1/auth/agent-token`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_id: agentId, api_key: apiKey }),
  });
  if (!res.ok) throw new OneClawError(`the sandbox's agent could not sign in (${res.status}): ${(await res.text()).slice(0, 200)}`, res.status);
  return ((await res.json()) as { access_token: string }).access_token;
}

export interface IdentityOptions {
  name?: string;
  tokenTtlSeconds?: number;
  /** Vault paths the child may use. Shroud needs the model provider's key, hence the default. */
  secretPaths?: string[];
  description?: string;
  /** Give the child durable 1Claw memory (off by default). Needed to read or write a whiteboard. */
  memoryEnabled?: boolean;
  /** Restrict the child's memory to these namespaces. Enabling memory otherwise allowlists only its own `child:<id>`. */
  memoryNamespaces?: string[];
}

export async function createIdentity(client: OneclawHttp, parentAgentId: string, vaultId: string, opts: IdentityOptions = {}): Promise<SandboxIdentity> {
  const d = new Date(); // local time, like the Python package's names
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
  const name = opts.name ?? `e2b-${stamp}-${randomBytes(2).toString("hex")}`;
  // The TypeScript SDK has no helper for child agents yet, so this goes through its authenticated HTTP layer.
  const created = await call<{ agent: { id: string }; api_key: string }>(client, "POST", `/v1/agents/${parentAgentId}/children`,
    "create the sandbox's child agent", { name, description: opts.description ?? "E2B sandbox", vault_ids: [vaultId] });
  const identity: SandboxIdentity = { agentId: created.agent.id, name, vaultId, token: "", apiKey: created.api_key, expiresAt: 0, policyIds: [] };
  try {
    // A child's token lifetime (and memory, if the caller wants a whiteboard) can only be set after it exists.
    const patch: Record<string, unknown> = { token_ttl_seconds: opts.tokenTtlSeconds ?? 300 };
    if (opts.memoryEnabled) patch.memory_enabled = true;
    if (opts.memoryNamespaces) patch.memory_namespace_allowlist = opts.memoryNamespaces;
    await call(client, "PATCH", `/v1/agents/${identity.agentId}`, "set the token lifetime", patch);
    for (const path of opts.secretPaths ?? ["providers/**"]) {
      const pol = await call<{ id?: string; policy?: { id: string } }>(client, "POST", `/v1/vaults/${vaultId}/policies`, `grant ${path}`,
        { secret_path_pattern: path, principal_type: "agent", principal_id: identity.agentId, permissions: ["read"] });
      const id = pol.id ?? pol.policy?.id;
      if (id) identity.policyIds.push(id);
    }
    identity.token = await mintToken(identity.agentId, identity.apiKey);
    identity.expiresAt = jwtExp(identity.token);
  } catch (e) {
    await revokeIdentity(client, identity);
    throw e;
  }
  return identity;
}

/** Delete the child agent (its token stops working at once) and the vault policies made for it. */
export async function revokeIdentity(client: OneclawHttp, identity: SandboxIdentity): Promise<void> {
  await client.http.request("DELETE", `/v1/agents/${identity.agentId}`);
  for (const id of identity.policyIds) await client.http.request("DELETE", `/v1/vaults/${identity.vaultId}/policies/${id}`);
}
