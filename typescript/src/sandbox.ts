/**
 * E2B sandboxes that hold no keys: each gets its own 1Claw identity, injected by E2B at the network layer.
 *
 *     import { OneClaw } from "e2b-oneclaw";
 *
 *     const oc = OneClaw.fromEnv();
 *     await oc.withSandbox(async (sbx) => {          // an e2b Sandbox
 *       await sbx.commands.run("node -e \"import('/home/user/.oneclaw/oneclaw-sandbox.mjs').then(m => m.chat('hi')).then(console.log)\"");
 *     });
 *     // after the callback: sandbox killed, its 1Claw agent deleted (token revoked), E2B secret destroyed
 */
import { randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Sandbox as E2BSandbox, Secret as E2BSecret, type Sandbox, type SandboxOpts } from "e2b";
import { jwtExp, oneclawClient, settingsFromEnv, type Settings } from "./config.js";
import { createIdentity, mintToken, revokeIdentity, type OneclawHttp, type SandboxIdentity } from "./identity.js";

export const ONECLAW_HOSTS = ["api.1claw.co", "shroud.1claw.co"];
export const HELPER_DIR = "/home/user/.oneclaw";
const INSIDE = join(dirname(fileURLToPath(import.meta.url)), "inside");

/** An e2b Sandbox that knows which 1Claw identity it acts as. */
export type OneClawSandbox = Sandbox & {
  oneclaw: SandboxIdentity;
  /** Seconds per startup step, for diagnosing a slow start. */
  oneclawTimings: Record<string, number>;
};

export interface SandboxOptions {
  template?: string;
  /** The sandbox's lifetime in seconds. If it outlives the token, the token is refreshed in the background. */
  timeout?: number;
  tokenTtlSeconds?: number;
  /** Extra hosts the sandbox may reach (for example "registry.npmjs.org"). They get no token. */
  allowOut?: string[];
  envs?: Record<string, string>;
  /** Vault paths the child may read. Defaults to providers/** (Shroud needs the provider key), or to none under 1Claw token billing. */
  secretPaths?: string[];
  name?: string;
  /** Upload the in-sandbox helpers (JavaScript and Python) to /home/user/.oneclaw. */
  installHelper?: boolean;
  metadata?: Record<string, string>;
  /** Give this sandbox's agent durable 1Claw memory (off by default). Needed for a whiteboard. */
  memoryEnabled?: boolean;
  /** Restrict this agent's memory to these namespaces (the board). Otherwise memory is allowlisted to `child:<id>`. */
  memoryNamespaces?: string[];
}

interface Live {
  identity: SandboxIdentity;
  secretName: string;
  timer?: NodeJS.Timeout;
  stopped?: boolean;
}

/** The parts of the E2B SDK this class uses; tests pass fakes. */
export interface E2BDeps {
  createSandbox: (template: string | undefined, opts: SandboxOpts) => Promise<Sandbox>;
  Secret: Pick<typeof E2BSecret, "create" | "update" | "destroy" | "fill">;
}

const realE2B: E2BDeps = {
  createSandbox: (template, opts) => (template ? E2BSandbox.create(template, opts) : E2BSandbox.create(opts)),
  Secret: E2BSecret,
};

/** Hands out E2B sandboxes, each acting as its own short-lived 1Claw child agent. */
export class OneClaw {
  private live = new Map<string, Live>();

  constructor(
    readonly settings: Settings,
    readonly client: OneclawHttp = oneclawClient(settings) as unknown as OneclawHttp,
    private readonly e2b: E2BDeps = realE2B,
  ) {}

  /** Settings from the environment and the nearest .env (or `envFile`). */
  static fromEnv(envFile?: string): OneClaw {
    return new OneClaw(settingsFromEnv({ envFile }));
  }

  /** Run `fn` with a fresh sandbox, then always stop it and revoke its identity, even if `fn` throws. */
  async withSandbox<T>(fn: (sbx: OneClawSandbox) => Promise<T>, opts: SandboxOptions = {}): Promise<T> {
    const sbx = await this.start(opts);
    try {
      return await fn(sbx);
    } finally {
      await this.stop(sbx);
    }
  }

  /** Like `withSandbox` without the callback: call `stop(sbx)` yourself. */
  async start(opts: SandboxOptions = {}): Promise<OneClawSandbox> {
    const s = this.settings;
    const { createSandbox, Secret } = this.e2b;
    const timeout = opts.timeout ?? 300;
    const tokenTtlSeconds = opts.tokenTtlSeconds ?? 300;
    const timings: Record<string, number> = {};
    let t = performance.now();
    const lap = (step: string) => {
      timings[step] = (performance.now() - t) / 1000;
      t = performance.now();
    };

    const secretPaths = opts.secretPaths ?? (s.tokenBilling ? [] : ["providers/**"]);
    const identity = await createIdentity(this.client, s.parentAgentId!, s.vaultId!, { name: opts.name, tokenTtlSeconds, secretPaths, memoryEnabled: opts.memoryEnabled, memoryNamespaces: opts.memoryNamespaces });
    lap("1Claw agent");
    const secretName = `oneclaw-${identity.agentId.slice(0, 8)}-${randomBytes(3).toString("hex")}`;
    let sbx: Sandbox | undefined;
    try {
      await Secret.create(secretName, identity.token);
      lap("E2B secret");
      const inject = [{ transform: { headers: { Authorization: `Bearer ${Secret.fill(secretName)}` } } }];
      // E2B adds the token by re-signing HTTPS with its own CA, which it installs in the system store. Node ships its
      // own CA list and would reject those connections, so point it at the system bundle too.
      const envs: Record<string, string> = { ONECLAW_AGENT_ID: identity.agentId, NODE_EXTRA_CA_CERTS: "/etc/ssl/certs/ca-certificates.crt" };
      for (const k of ["ONECLAW_PROVIDER", "ONECLAW_MODEL"]) if (process.env[k]) envs[k] = process.env[k]!;
      Object.assign(envs, opts.envs);
      if (opts.installHelper !== false) envs.PYTHONPATH = HELPER_DIR + (envs.PYTHONPATH ? `:${envs.PYTHONPATH}` : "");
      const createOpts = {
        timeoutMs: timeout * 1000,
        envs,
        metadata: { oneclaw_agent_id: identity.agentId, oneclaw_agent: identity.name, ...opts.metadata },
        network: {
          allowOut: [...ONECLAW_HOSTS, ...(opts.allowOut ?? [])],
          denyOut: ({ allTraffic }: { allTraffic: string }) => [allTraffic],
          rules: Object.fromEntries(ONECLAW_HOSTS.map((h) => [h, inject])),
        },
      };
      sbx = await createSandbox(opts.template, createOpts);
      lap("E2B sandbox");
      await this.client.http.request("PATCH", `/v1/agents/${identity.agentId}`, { body: { description: `E2B sandbox ${sbx.sandboxId}` } });
      if (opts.installHelper !== false) {
        await sbx.files.write(`${HELPER_DIR}/oneclaw-sandbox.mjs`, readFileSync(join(INSIDE, "oneclaw-sandbox.mjs"), "utf8"));
        await sbx.files.write(`${HELPER_DIR}/oneclaw_sandbox.py`, readFileSync(join(INSIDE, "oneclaw_sandbox.py"), "utf8"));
      }
      lap("setup inside");
    } catch (e) {
      await this.cleanup(sbx, identity, secretName);
      throw e;
    }

    const out = sbx as OneClawSandbox;
    out.oneclaw = identity;
    out.oneclawTimings = timings;
    const live: Live = { identity, secretName };
    if (timeout > tokenTtlSeconds * 0.8) this.scheduleRefresh(live);
    this.live.set(sbx.sandboxId, live);
    return out;
  }

  /** Kill the sandbox and revoke its identity. Safe to call twice. */
  async stop(sbx: OneClawSandbox): Promise<void> {
    const live = this.live.get(sbx.sandboxId);
    if (!live) return;
    this.live.delete(sbx.sandboxId);
    live.stopped = true;
    clearTimeout(live.timer);
    await this.cleanup(sbx, live.identity, live.secretName);
  }

  /** Mint a fresh token at half its lifetime and update E2B's stored secret; nothing changes inside the sandbox. */
  private scheduleRefresh(live: Live): void {
    const wait = Math.max(30, (live.identity.expiresAt - Date.now() / 1000) / 2) * 1000;
    const { Secret } = this.e2b;
    live.timer = setTimeout(async () => {
      try {
        const token = await mintToken(live.identity.agentId, live.identity.apiKey);
        await Secret.update(live.secretName, token);
        live.identity.token = token;
        live.identity.expiresAt = jwtExp(token);
      } catch (e) {
        console.warn(`could not refresh the token for ${live.identity.name}: ${e}`); // the old one is still valid for now
      }
      if (!live.stopped) this.scheduleRefresh(live);
    }, wait);
    live.timer.unref();
  }

  private async cleanup(sbx: Sandbox | undefined, identity: SandboxIdentity, secretName: string): Promise<void> {
    const steps: [string, () => Promise<unknown>][] = [
      ["kill the sandbox", async () => sbx && (await sbx.kill())],
      ["revoke the 1Claw agent", () => revokeIdentity(this.client, identity)],
      ["destroy the E2B secret", () => this.e2b.Secret.destroy(secretName)],
    ];
    for (const [what, step] of steps) {
      try {
        await step();
      } catch (e) {
        console.warn(`cleanup: could not ${what} for ${identity.name}: ${e}`); // keep going: the other steps still matter
      }
    }
  }
}
