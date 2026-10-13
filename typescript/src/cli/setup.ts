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
 * With --token-billing there is no provider key at all: 1Claw calls the model on its own account and bills your 1Claw
 * organisation per token (turn LLM token billing on in the 1Claw dashboard first). The vault stays empty and the
 * sandboxes get no vault access, so there is no model key for a hijacked sandbox to read.
 *
 * Every sandbox may call only the chosen model (--any-model lifts that) and, with --daily-budget or under token
 * billing ($5 by default), spend at most that much on model calls per day. --set-limits changes these on an
 * existing setup.
 *
 *   e2b-oneclaw-setup [--provider openrouter|openai|anthropic|google] [--model M] [--token-billing] [--name N]
 *                     [--env-file F] [--daily-budget USD] [--any-model] [--update-key | --set-limits]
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
// Under 1Claw token billing. OpenRouter is not offered there; these two were tested with a live call.
const TOKEN_BILLING_MODEL: Record<string, string> = { openai: "gpt-4o-mini", google: "gemini-2.5-flash" };
// Under token billing a hijacked sandbox's spending lands on your 1Claw invoice: give every sandbox a daily budget.
const TOKEN_BILLING_DAILY_BUDGET = 5;

/**
 * The spending guardrails, as Shroud settings on the parent agent; every sandbox's agent inherits them. Both were
 * tested live: another model gets 403, and a call that could take the day past the budget gets 429 (checked before
 * the call, against what it could cost at its max_tokens, so allow a few cents). The per-minute limit is not used:
 * in testing it was not a reliable cap.
 */
function limits(model: string | undefined, anyModel: boolean, dailyBudget?: number): Record<string, unknown> {
  const out: Record<string, unknown> = { allowed_models: anyModel ? null : [model] };
  if (dailyBudget !== undefined) out.daily_budget_usd = dailyBudget || null; // 0 removes the budget
  return out;
}

const dropNulls = (o: Record<string, unknown>) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== undefined));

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
      provider: { type: "string" }, model: { type: "string" }, name: { type: "string", default: "e2b-sandboxes" },
      "token-billing": { type: "boolean", default: false }, "daily-budget": { type: "string" },
      "any-model": { type: "boolean", default: false }, "set-limits": { type: "boolean", default: false },
      "env-file": { type: "string", default: ".env" }, "update-key": { type: "boolean", default: false }, help: { type: "boolean", short: "h" },
    },
  });
  if (args.help) return void console.log(readFileSync(new URL(import.meta.url), "utf8").split("*/")[0].replace(/^#!.*\n\/\*\*\n?/, "").replace(/^ \* ?/gm, ""));
  const tokenBilling = args["token-billing"]!;
  const provider = args.provider ?? (tokenBilling ? "openai" : "openrouter");
  if (tokenBilling && provider === "openrouter") {
    fail("OpenRouter is not available under 1Claw token billing. Use --provider openai or google, or drop --token-billing to use your own OpenRouter key.");
  }
  if (!(provider in PROVIDERS)) fail(`--provider must be one of ${Object.keys(PROVIDERS).join(", ")}`);
  const envFile = args["env-file"]!;
  loadDotenv(envFile);
  const c = colour();
  const done = (what: string, detail = "") => console.log(`  ${c.green("✓")}  ${what}${detail ? `  ${c.dim(detail)}` : ""}`);
  const anyModel = args["any-model"]!;
  const budgetArg = args["daily-budget"] === undefined ? undefined : Number(args["daily-budget"]);
  if (budgetArg !== undefined && !(budgetArg >= 0)) fail("--daily-budget takes a number of US dollars, e.g. 5 (0 removes it)");

  if (args["set-limits"]) {
    let s;
    try { s = settingsFromEnv(); } catch (e) { fail((e as Error).message); }
    const model = args.model ?? process.env.ONECLAW_MODEL;
    if (!model && !anyModel) fail("Pass --model (or set ONECLAW_MODEL) for the model sandboxes may call, or --any-model.");
    const client = oneclawClient(s) as unknown as OneclawHttp;
    const r = await client.http.request<{ agent?: { shroud_config?: Record<string, unknown> }; shroud_config?: Record<string, unknown> }>("GET", `/v1/agents/${s.parentAgentId}`);
    if (r.error) fail(`Could not read the parent agent (${r.meta?.status}): ${r.error.message}`);
    const current = (r.data?.agent ?? r.data)?.shroud_config ?? {};
    const merged = dropNulls({ ...dropNulls(current), ...limits(model, anyModel, budgetArg) });
    const u = await client.http.request("PATCH", `/v1/agents/${s.parentAgentId}`, { body: { shroud_config: merged } });
    if (u.error) fail(`Could not update the parent agent (${u.meta?.status}): ${u.error.message}`);
    return done(`Sandboxes may call ${anyModel ? "any model" : model}${merged.daily_budget_usd ? `, up to $${merged.daily_budget_usd} a day each` : ", with no daily budget"}.`,
      "New sandboxes get this; running ones keep what they started with.");
  }

  if (args["update-key"]) {
    let s;
    try { s = settingsFromEnv(); } catch (e) { fail((e as Error).message); }
    if (s.tokenBilling) fail(`${envFile} uses 1Claw token billing (ONECLAW_BILLING=token): there is no provider key to replace.`);
    const p = process.env.ONECLAW_PROVIDER || provider;
    const key = process.env[PROVIDERS[p]] || (await askHidden(`  new ${p} API key (not echoed): `));
    if (!key) fail("No provider key given.");
    await checkKey(p, key);
    const client = oneclawClient(s) as unknown as OneclawHttp;
    const r = await client.http.request("PUT", `/v1/vaults/${s.vaultId}/secrets/providers/${p}/api-key`, { body: { value: key, type: "api_key" } });
    if (r.error) fail(`Could not store the key (${r.meta?.status}): ${r.error.message}`);
    return done(`Stored the new ${p} key in vault ${s.vaultId}.`, "Next: e2b-oneclaw-verify");
  }

  const model = args.model ?? (tokenBilling ? TOKEN_BILLING_MODEL : DEFAULT_MODEL)[provider];
  if (!model) fail(`Pass --model with a ${provider} model name your account can use (for example the one your app uses today).`);
  let settings;
  try { settings = settingsFromEnv({ requireParent: false }); } catch (e) { fail(e instanceof ConfigError ? e.message : String(e)); }
  if (settings.parentAgentId && settings.vaultId) {
    fail(`${envFile} already names a parent agent and vault. To replace the provider key, run \`e2b-oneclaw-setup --update-key\`; to start over, remove those two lines.`);
  }
  const budget = budgetArg ?? (tokenBilling ? TOKEN_BILLING_DAILY_BUDGET : undefined);
  const client = oneclawClient(settings) as unknown as OneclawHttp;
  let key: string | undefined;
  if (tokenBilling) {
    console.log(banner("e2b-oneclaw-setup · 1Claw token billing: no model key anywhere, and the parent agent"));
    // Stop before creating anything if 1Claw will not pay for model calls.
    const st = await client.http.request<{ enabled?: boolean; inference_allowed?: boolean }>("GET", "/v1/billing/llm-token-billing");
    if (st.error) fail(`Could not read the 1Claw LLM token billing status (${st.meta?.status}): ${st.error.message}`);
    if (!(st.data?.enabled && st.data?.inference_allowed)) {
      fail("1Claw LLM token billing is not on for this organisation. Turn it on in the 1Claw dashboard (Billing), or run setup without --token-billing to use your own provider key.");
    }
  } else {
    console.log(banner("e2b-oneclaw-setup · a vault for your model key, and the parent agent every sandbox comes from"));
    key = process.env[PROVIDERS[provider]] || (await askHidden(`  ${provider} API key (not echoed): `));
    if (!key) fail("No provider key given.");
    await checkKey(provider, key);
  }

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
    { body: { name: `${args.name}-vault`, description: "Secrets for E2B sandboxes (used through 1Claw)" } }), "create the vault");
  const vaultId = (made.vault = vault.id ?? vault.vault!.id);
  done(`Created vault ${args.name}-vault`, vaultId + (key ? "" : " · empty: 1Claw token billing needs no model key"));
  if (key) {
    await ok(client.http.request("PUT", `/v1/vaults/${vaultId}/secrets/providers/${provider}/api-key`, { body: { value: key, type: "api_key" } }), "store the provider key");
    done(`Stored your ${provider} key in it`, `providers/${provider}/api-key · never printed, never on disk here`);
  }
  const parent = await ok<{ id?: string; agent?: { id: string } }>(client.http.request("POST", "/v1/agents", {
    body: { name: `${args.name}-parent`, description: "Parent of one short-lived child agent per E2B sandbox", shroud_enabled: true,
      shroud_config: { ...STRICT, ...dropNulls(limits(model, anyModel, budget)) }, vault_ids: [vaultId] },
  }), "create the parent agent");
  const parentId = (made.parent = parent.agent?.id ?? parent.id!);
  await ok(client.http.request("PATCH", `/v1/agents/${parentId}`, { body: { memory_enabled: true } }), "turn on agent memory");
  done(`Created parent agent ${args.name}-parent`, `${parentId} · strict screening, memory on`);
  done(`Sandboxes may call ${anyModel ? "any model" : model}`, budget ? `up to $${budget} a day each` : "no daily budget (add one with --set-limits --daily-budget USD)");
  if (key) {
    await ok(client.http.request("POST", `/v1/vaults/${vaultId}/policies`, {
      body: { secret_path_pattern: "providers/**", principal_type: "agent", principal_id: parentId, permissions: ["read"] },
    }), "let the parent use the provider key");
    done("Let it use the provider key through 1Claw", "vault policy on providers/**");
  }
  writeEnv(envFile, { ONECLAW_PARENT_AGENT_ID: parentId, ONECLAW_VAULT_ID: vaultId, ONECLAW_PROVIDER: provider, ONECLAW_MODEL: model,
    ...(key ? {} : { ONECLAW_BILLING: "token" }) });
  done(`Wrote the IDs to ${envFile}`, `provider ${provider} · model ${model}${key ? "" : " · 1Claw token billing"}`);
  console.log(`\n  ${c.green("Ready.")}  ${c.dim("Next:")}  ${c.bold("e2b-oneclaw-verify")}   ${c.dim("then")}   ${c.bold("npx tsx examples/01-hello.ts")}\n`);
}

main().catch((e) => fail(e instanceof Error ? e.message : String(e)));
