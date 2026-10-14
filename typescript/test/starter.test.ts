/** Offline tests: fake E2B and 1Claw, so they run without accounts. `e2b-oneclaw-verify` is the live test. */
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import { banner, colour, markLines } from "../src/brand.js";
import { ConfigError, loadDotenv, settingsFromEnv } from "../src/config.js";
import { createIdentity, OneClawError, type OneclawHttp } from "../src/identity.js";
import { OneClaw, type E2BDeps } from "../src/sandbox.js";

const here = dirname(fileURLToPath(import.meta.url));

function jwt(exp: number): string {
  return `eyJhbGciOiJub25lIn0.${Buffer.from(JSON.stringify({ exp })).toString("base64url")}.c2ln`;
}

/** A 1Claw client that records calls; `failOn` makes one path fail. */
function fakeOneClaw(failOn?: string) {
  const calls: [string, string, unknown?][] = [];
  const client: OneclawHttp = {
    http: {
      async request<T>(method: string, path: string, options?: { body?: unknown }) {
        calls.push([method, path, options?.body]);
        if (failOn && path.includes(failOn)) return { data: null, error: { message: "nope" }, meta: { status: 403 } };
        if (method === "POST" && path.endsWith("/children")) return { data: { agent: { id: "agent-1234-5678" }, api_key: "ocv_child" } as T, error: null };
        if (method === "POST" && path.endsWith("/policies")) return { data: { id: "pol-1" } as T, error: null };
        return { data: {} as T, error: null };
      },
    },
  };
  return { client, calls };
}

function fakeE2B() {
  const made: { template?: string; opts: Record<string, any>; killed: boolean; written: Record<string, string> }[] = [];
  const secrets = new Map<string, string>();
  const e2b: E2BDeps = {
    async createSandbox(template, opts) {
      const rec = { template, opts: opts as Record<string, any>, killed: false, written: {} as Record<string, string> };
      made.push(rec);
      return {
        sandboxId: `sbx-${made.length}`,
        files: { write: async (path: string, data: string) => void (rec.written[path] = data) },
        kill: async () => void (rec.killed = true),
      } as any;
    },
    Secret: {
      create: async (name: string, value: string) => void secrets.set(name, value) as any,
      update: async (name: string, value: string) => void secrets.set(name, value) as any,
      destroy: async (name: string) => secrets.delete(name),
      fill: (name: string) => `{{secret:${name}}}`,
    } as any,
  };
  return { e2b, made, secrets };
}

const realFetch = globalThis.fetch;
const savedEnv = { ...process.env };
beforeEach(() => {
  // mintToken exchanges the child's key for a token; answer it locally.
  globalThis.fetch = (async () => new Response(JSON.stringify({ access_token: jwt(Date.now() / 1000 + 300) }), { status: 200 })) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
  process.env = { ...savedEnv };
});

const settings = { e2bApiKey: "e2b", oneclawApiKey: "1ck_x", parentAgentId: "parent-1", vaultId: "vault-1" };

test("loadDotenv does not override what is already set", () => {
  const dir = mkdtempSync(join(tmpdir(), "e2b-oneclaw-"));
  writeFileSync(join(dir, ".env"), "A=from_file\nB='quoted'\n# C=no\n");
  process.env.A = "from_env";
  delete process.env.B;
  loadDotenv(join(dir, ".env"));
  assert.equal(process.env.A, "from_env");
  assert.equal(process.env.B, "quoted");
  assert.equal(process.env.C, undefined);
});

test("settings explain what is missing", () => {
  const cwd = process.cwd();
  process.chdir(mkdtempSync(join(tmpdir(), "e2b-oneclaw-")));
  try {
    for (const k of ["E2B_API_KEY", "ONECLAW_API_KEY", "ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID"]) delete process.env[k];
    process.env.HOME = mkdtempSync(join(tmpdir(), "home-")); // no CLI login here
    assert.throws(() => settingsFromEnv(), (e: Error) => e instanceof ConfigError && /E2B_API_KEY/.test(e.message));
    process.env.E2B_API_KEY = "e2b_x";
    process.env.ONECLAW_API_KEY = "1ck_x";
    assert.throws(() => settingsFromEnv(), /e2b-oneclaw-setup/);
  } finally {
    process.chdir(cwd);
  }
});

test("the identity is short-lived and scoped to providers/**", async () => {
  const { client, calls } = fakeOneClaw();
  const id = await createIdentity(client, "parent-1", "vault-1", { tokenTtlSeconds: 120 });
  assert.deepEqual(calls.find(([m, p]) => m === "PATCH" && p.startsWith("/v1/agents/"))?.[2], { token_ttl_seconds: 120 });
  assert.deepEqual(calls.filter(([m, p]) => m === "POST" && p.endsWith("/policies")).map(([, , b]) => (b as any).secret_path_pattern), ["providers/**"]);
  assert.equal(id.apiKey, "ocv_child");
  assert.ok(id.expiresAt > Date.now() / 1000);
});

test("a failed identity is rolled back", async () => {
  const { client, calls } = fakeOneClaw("/policies");
  await assert.rejects(createIdentity(client, "parent-1", "vault-1"), (e: Error) => e instanceof OneClawError && /grant providers/.test(e.message));
  assert.ok(calls.some(([m, p]) => m === "DELETE" && p === "/v1/agents/agent-1234-5678"));
});

test("the sandbox holds no token and reaches only 1Claw", async () => {
  const { client, calls } = fakeOneClaw();
  const { e2b, made, secrets } = fakeE2B();
  const oc = new OneClaw(settings, client, e2b);
  await oc.withSandbox(async (sbx) => {
    const { opts, written } = made[0];
    const token = sbx.oneclaw.token;
    assert.ok(!JSON.stringify(opts.envs).includes(token) && !JSON.stringify(opts.envs).includes("ocv_child"));
    assert.equal(opts.envs.MY_FLAG, "1");
    assert.equal(opts.envs.NODE_EXTRA_CA_CERTS, "/etc/ssl/certs/ca-certificates.crt");
    assert.deepEqual(opts.network.allowOut, ["api.1claw.co", "shroud.1claw.co", "registry.npmjs.org"]);
    assert.deepEqual(opts.network.denyOut({ allTraffic: "ALL" }), ["ALL"]);
    assert.deepEqual(Object.keys(opts.network.rules), ["api.1claw.co", "shroud.1claw.co"]); // no token for npm
    const header = opts.network.rules["api.1claw.co"][0].transform.headers.Authorization;
    assert.ok(header.startsWith("Bearer {{secret:") && !header.includes(token));
    assert.deepEqual([...secrets.values()], [token]);
    assert.ok("/home/user/.oneclaw/oneclaw-sandbox.mjs" in written && "/home/user/.oneclaw/oneclaw_sandbox.py" in written);
  }, { allowOut: ["registry.npmjs.org"], envs: { MY_FLAG: "1" } });
  assert.ok(made[0].killed);
  assert.equal(secrets.size, 0);
  assert.ok(calls.some(([m, p]) => m === "DELETE" && p === "/v1/agents/agent-1234-5678"));
  assert.ok(calls.some(([m, p]) => m === "DELETE" && p.endsWith("/policies/pol-1")));
});

test("cleanup runs even if the callback throws", async () => {
  const { client, calls } = fakeOneClaw();
  const { e2b, made, secrets } = fakeE2B();
  await assert.rejects(new OneClaw(settings, client, e2b).withSandbox(async () => { throw new Error("boom"); }), /boom/);
  assert.ok(made[0].killed);
  assert.equal(secrets.size, 0);
  assert.ok(calls.some(([m, p]) => m === "DELETE" && p === "/v1/agents/agent-1234-5678"));
});

test("readUntrusted withholds instructions and fails closed", async () => {
  const dir = mkdtempSync(join(tmpdir(), "e2b-oneclaw-"));
  const file = join(dir, "README.md");
  writeFileSync(file, "hello");
  const oc = await import("../src/inside/oneclaw-sandbox.mjs");
  const answer = (verdict: unknown, status = 200) => {
    globalThis.fetch = (async () => new Response(JSON.stringify(verdict), { status })) as typeof fetch;
  };
  answer({ safe: false, threats: [{ type: "prompt_injection", pattern: "instruction_override" }] });
  assert.match(await oc.readUntrusted(file), /^\[withheld by 1Claw.*instruction_override/);
  answer({ safe: false, threats: [{ type: "command_injection", pattern: "command_substitution" }] });
  assert.equal(await oc.readUntrusted(file), "hello"); // code is data, not an instruction
  answer({ safe: true, threats: [] });
  assert.equal(await oc.readUntrusted(file), "hello");
  answer({ error: "down" }, 503);
  assert.match(await oc.readUntrusted(file), /^\[withheld/);
});

test("chat throws on an empty reply instead of returning nothing", async () => {
  const oc = await import("../src/inside/oneclaw-sandbox.mjs");
  globalThis.fetch = (async () => new Response(JSON.stringify({ choices: [{ message: { content: "" }, finish_reason: "length" }] }))) as typeof fetch;
  await assert.rejects(oc.chat("hi", { maxTokens: 20 }), /finish_reason=length/);
});

test("the banner mark is 10 rows of 20 columns, with a one-line fallback", () => {
  const plain = colour(false);
  const rows = markLines(plain);
  assert.equal(rows.length, 10);
  for (const r of rows) assert.equal([...r].length, 20);
  assert.equal(banner(undefined, 40, plain).trim().split("\n").length, 1);
  assert.match(banner(undefined, 120, plain), /██╗/);
});

test("the Python helper shipped here is the Python package's own", () => {
  const python = join(here, "../../python/src/e2b_oneclaw/inside/oneclaw_sandbox.py");
  if (!existsSync(python)) return; // outside the repository there is nothing to compare with
  assert.equal(readFileSync(join(here, "../src/inside/oneclaw_sandbox.py"), "utf8"), readFileSync(python, "utf8"));
});

test("under token billing the sandbox's agent gets no vault access at all", async () => {
  const { client, calls } = fakeOneClaw();
  const { e2b } = fakeE2B();
  await new OneClaw({ ...settings, tokenBilling: true }, client, e2b).withSandbox(async () => {
    assert.equal(calls.filter(([m, p]) => m === "POST" && p.endsWith("/policies")).length, 0); // no provider key to read
  });
});

test("token-billing setup refuses OpenRouter, and --update-key has no key to replace", async () => {
  const { spawnSync } = await import("node:child_process");
  const cli = join(here, "../src/cli/setup.ts");
  const run = (args: string[], env: Record<string, string> = {}) =>
    spawnSync(join(here, "../node_modules/.bin/tsx"), [cli, ...args], { encoding: "utf8", cwd: mkdtempSync(join(tmpdir(), "setup-")), env: { ...savedEnv, ...env } });
  const openrouter = run(["--token-billing", "--provider", "openrouter"]);
  assert.notEqual(openrouter.status, 0);
  assert.match(openrouter.stderr, /OpenRouter is not available under 1Claw token billing/);
  const update = run(["--update-key"], { E2B_API_KEY: "e2b_x", ONECLAW_API_KEY: "1ck_x", ONECLAW_PARENT_AGENT_ID: "p", ONECLAW_VAULT_ID: "v", ONECLAW_BILLING: "token" });
  assert.notEqual(update.status, 0);
  assert.match(update.stderr, /no provider key to replace/);
});

test("setup rejects a daily budget that is not a number", async () => {
  const { spawnSync } = await import("node:child_process");
  const r = spawnSync(join(here, "../node_modules/.bin/tsx"), [join(here, "../src/cli/setup.ts"), "--set-limits", "--daily-budget", "lots"],
    { encoding: "utf8", cwd: mkdtempSync(join(tmpdir(), "setup-")), env: savedEnv });
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /--daily-budget takes a number/);
});

test("the nearest .env is found by walking up, and an explicit one must exist", async () => {
  const { findDotenv } = await import("../src/config.js");
  const root = mkdtempSync(join(tmpdir(), "envroot-"));
  writeFileSync(join(root, ".env"), "X=1\n");
  const deep = join(root, "a", "b");
  (await import("node:fs")).mkdirSync(deep, { recursive: true });
  assert.equal(findDotenv(deep), join(root, ".env"));
  assert.throws(() => settingsFromEnv({ envFile: join(root, "missing.env") }), /No such .env file/);
});
