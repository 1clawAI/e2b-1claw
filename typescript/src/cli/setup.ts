#!/usr/bin/env node
/**
 * `e2b-oneclaw-setup`: run once. Creates, in your 1Claw account:
 *
 *   - a vault holding your model provider's key (Shroud uses it for the sandboxes; they never see it)
 *   - a parent agent with strict guardrails. Every sandbox gets a child of it, and a child can never do more than
 *     its parent.
 *
 * and writes their IDs to .env (the same format the Python package uses). The provider key is read from the
 * environment (OPENROUTER_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY, GOOGLE_API_KEY) or asked for without echoing.
 *
 *   e2b-oneclaw-setup [--provider openrouter|openai|anthropic|google] [--model M] [--name N] [--env-file F] [--update-key]
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { banner, colour } from "../brand.js";
import { ConfigError, loadDotenv, oneclawClient, settingsFromEnv } from "../config.js";
import type { OneclawHttp } from "../identity.js";

const STRICT = { injection_threshold: 0.5, context_injection_threshold: 0.5, sanitization_mode: "block", pii_policy: "redact", enable_secret_redaction: true };
const PROVIDERS: Record<string, string> = { openrouter: "OPENROUTER_API_KEY", openai: "OPENAI_API_KEY", anthropic: "ANTHROPIC_API_KEY", google: "GOOGLE_API_KEY" };
// Only models this starter has been tested with; for other providers, pass --model.
const DEFAULT_MODEL: Record<string, string> = { openrouter: "deepseek/deepseek-v4.1-flash" };

function fail(msg: string): never {
  console.error(msg);
  process.exit(1);
}

/** Ask without echoing what is typed or pasted. */
function askHidden(question: string): Promise<string> {
  return new Promise((resolve) => {
    const stdin = process.stdin;
    process.stdout.write(question);
    if (!stdin.isTTY) {
      let data = "";
      stdin.on("data", (d) => (data += d)).on("end", () => resolve(data.trim()));
      return;
    }
    let value = "";
    stdin.setRawMode(true);
    stdin.resume();
    stdin.setEncoding("utf8");
    const onData = (chunk: string) => {
      for (const ch of chunk) {
        if (ch === "\r" || ch === "\n") {
          stdin.setRawMode(false);
          stdin.pause();
          stdin.off("data", onData);
          process.stdout.write("\n");
          return resolve(value.trim());
        }
        if (ch === "\u0003") process.exit(130); // Ctrl-C
        value = ch === "\u007f" ? value.slice(0, -1) : value + ch;
      }
    };
    stdin.on("data", onData);
  });
}

/** Catch a mistyped or revoked key before it is stored (OpenRouter has a cheap check; others are caught by verify). */
async function checkKey(provider: string, key: string): Promise<void> {
  if (provider !== "openrouter") return;
  try {
    const res = await fetch("https://openrouter.ai/api/v1/key", { headers: { Authorization: `Bearer ${key}` } });
    if (res.status === 401 || res.status === 403) {
      fail(`OpenRouter does not accept that key (${res.status}). Check it at https://openrouter.ai/settings/keys and paste it again: `
        + "the prompt does not echo, so a partial paste is easy to miss.");
    }
  } catch {
    // OpenRouter unreachable from here: e2b-oneclaw-verify will still catch a bad key.
  }
}

function writeEnv(path: string, values: Record<string, string>): void {
  const keep = existsSync(path) ? readFileSync(path, "utf8").split("\n").filter((l) => l.trim() && !(l.split("=")[0].trim() in values)) : [];
  writeFileSync(path, [...keep, ...Object.entries(values).map(([k, v]) => `${k}=${v}`)].join("\n") + "\n", { mode: 0o600 });
}

async function main(): Promise<void> {
  const { values: args } = parseArgs({
    options: {
      provider: { type: "string", default: "openrouter" }, model: { type: "string" }, name: { type: "string", default: "e2b-sandboxes" },
      "env-file": { type: "string", default: ".env" }, "update-key": { type: "boolean", default: false }, help: { type: "boolean", short: "h" },
    },
  });
  if (args.help) return void console.log(readFileSync(new URL(import.meta.url), "utf8").split("*/")[0].replace(/^#!.*\n\/\*\*\n?/, "").replace(/^ \* ?/gm, ""));
  const provider = args.provider!;
  if (!(provider in PROVIDERS)) fail(`--provider must be one of ${Object.keys(PROVIDERS).join(", ")}`);
  const envFile = args["env-file"]!;
  loadDotenv(envFile);
  const c = colour();
  const done = (what: string, detail = "") => console.log(`  ${c.green("✓")}  ${what}${detail ? `  ${c.dim(detail)}` : ""}`);

  if (args["update-key"]) {
    let s;
    try { s = settingsFromEnv(); } catch (e) { fail((e as Error).message); }
    const p = process.env.ONECLAW_PROVIDER || provider;
    const key = process.env[PROVIDERS[p]] || (await askHidden(`  new ${p} API key (not echoed): `));
    if (!key) fail("No provider key given.");
    await checkKey(p, key);
    const client = oneclawClient(s) as unknown as OneclawHttp;
    const r = await client.http.request("PUT", `/v1/vaults/${s.vaultId}/secrets/providers/${p}/api-key`, { body: { value: key, type: "api_key" } });
    if (r.error) fail(`Could not store the key (${r.meta?.status}): ${r.error.message}`);
    return done(`Stored the new ${p} key in vault ${s.vaultId}.`, "Next: e2b-oneclaw-verify");
  }

  const model = args.model ?? DEFAULT_MODEL[provider];
  if (!model) fail(`Pass --model with a ${provider} model name your account can use (for example the one your app uses today).`);
  let settings;
  try { settings = settingsFromEnv({ requireParent: false }); } catch (e) { fail(e instanceof ConfigError ? e.message : String(e)); }
  if (settings.parentAgentId && settings.vaultId) {
    fail(`${envFile} already names a parent agent and vault. To replace the provider key, run \`e2b-oneclaw-setup --update-key\`; to start over, remove those two lines.`);
  }
  console.log(banner("e2b-oneclaw-setup · a vault for your model key, and the parent agent every sandbox comes from"));
  const key = process.env[PROVIDERS[provider]] || (await askHidden(`  ${provider} API key (not echoed): `));
  if (!key) fail("No provider key given.");
  await checkKey(provider, key);

  const client = oneclawClient(settings) as unknown as OneclawHttp;
  const made: { vault?: string; parent?: string } = {};
  const ok = async <T>(p: Promise<{ data: T | null; error: { message: string } | null; meta?: { status: number } }>, what: string): Promise<T> => {
    const r = await p;
    if (r.error) {
      // Undo what this run created, so a failed setup leaves nothing behind (and no stored key).
      if (made.parent) await client.http.request("DELETE", `/v1/agents/${made.parent}`);
      if (made.vault) await client.http.request("DELETE", `/v1/vaults/${made.vault}`);
      fail(`Could not ${what} (${r.meta?.status}): ${r.error.message}${made.vault || made.parent ? " Nothing was left behind." : ""}`);
    }
    return (r.data ?? {}) as T;
  };

  const vault = await ok<{ id?: string; vault?: { id: string } }>(client.http.request("POST", "/v1/vaults",
    { body: { name: `${args.name}-vault`, description: "Model keys for E2B sandboxes (used by 1Claw Shroud)" } }), "create the vault");
  const vaultId = (made.vault = vault.id ?? vault.vault!.id);
  done(`Created vault ${args.name}-vault`, vaultId);
  await ok(client.http.request("PUT", `/v1/vaults/${vaultId}/secrets/providers/${provider}/api-key`, { body: { value: key, type: "api_key" } }), "store the provider key");
  done(`Stored your ${provider} key in it`, `providers/${provider}/api-key · never printed, never on disk here`);
  const parent = await ok<{ id?: string; agent?: { id: string } }>(client.http.request("POST", "/v1/agents", {
    body: { name: `${args.name}-parent`, description: "Parent of one short-lived child agent per E2B sandbox", shroud_enabled: true, shroud_config: STRICT, vault_ids: [vaultId] },
  }), "create the parent agent");
  const parentId = (made.parent = parent.agent?.id ?? parent.id!);
  await ok(client.http.request("PATCH", `/v1/agents/${parentId}`, { body: { memory_enabled: true } }), "turn on agent memory");
  done(`Created parent agent ${args.name}-parent`, `${parentId} · strict screening, memory on`);
  await ok(client.http.request("POST", `/v1/vaults/${vaultId}/policies`, {
    body: { secret_path_pattern: "providers/**", principal_type: "agent", principal_id: parentId, permissions: ["read"] },
  }), "let the parent use the provider key");
  done("Let it use the provider key through 1Claw", "vault policy on providers/**");
  writeEnv(envFile, { ONECLAW_PARENT_AGENT_ID: parentId, ONECLAW_VAULT_ID: vaultId, ONECLAW_PROVIDER: provider, ONECLAW_MODEL: model });
  done(`Wrote the IDs to ${envFile}`, `provider ${provider} · model ${model}`);
  console.log(`\n  ${c.green("Ready.")}  ${c.dim("Next:")}  ${c.bold("e2b-oneclaw-verify")}   ${c.dim("then")}   ${c.bold("npx tsx examples/01-hello.ts")}\n`);
}

main().catch((e) => fail(e instanceof Error ? e.message : String(e)));
