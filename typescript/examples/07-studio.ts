/**
 * A studio of agents that ships software together, collaborating on a shared 1Claw whiteboard.
 *
 *     npx tsx examples/07-studio.ts                     # the demo feature in ../projects/studio-demo (needs 1Claw creds)
 *     npx tsx examples/07-studio.ts path/to/feature.json
 *     add --keep to leave the shipped library in ../projects/studio-demo/out
 *
 * Each "employee" is its own E2B sandbox with its own 1Claw identity and no keys. The engineers work in parallel,
 * locked to 1Claw only; a reviewer signs off; firing one employee revokes only its token. They coordinate on a
 * whiteboard that lives in 1Claw shared memory: the host (a human 1Claw key) opens a shared namespace scoped to
 * exactly these agents, posts the plan, and every engineer reads it and posts its result back. Every post is an
 * audited memory write, visible only to the studio. If this org's agents don't have memory enabled the whiteboard
 * is skipped and the rest runs unchanged. The engineer agent is ../agents/engineer.py; the reviewer reuses
 * ../agents/pr_reviewer.py.
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { banner, colour } from "../src/brand.js";
import { OneClaw, type OneClawSandbox } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"];
const c = colour();
const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
const flag = (f: string) => process.argv.includes(f);

interface Task { name: string; signature: string; description: string; examples?: string[]; notes?: string }
interface Feature { product: string; language: string; request: string; tasks: Task[] }
interface Built {
  name: string; ok: boolean; module_file?: string; test_file?: string; module?: string; test?: string;
  tests_passed?: boolean; test_output?: string; withheld?: Record<string, string>; secret_env_vars?: string[];
  error?: string;
}
interface Review {
  verdict: "approve" | "comment" | "request_changes"; summary: string; tests?: string;
  findings?: { file?: string; line?: number; severity?: string; comment?: string }[];
}
interface BoardNote { key: string; value: any }

function lines(fn: (line: string) => void): (chunk: string) => void {
  let buf = "";
  return (chunk) => {
    const parts = (buf + chunk).split("\n");
    buf = parts.pop() ?? "";
    for (const p of parts) if (p.trim()) fn(p.trim());
  };
}

async function statusFromOutside(token: string): Promise<number> {
  const res = await fetch("https://api.1claw.co/v1/shroud/inspect-content", {
    method: "POST", body: JSON.stringify({ content: "hello" }),
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
  });
  return res.status;
}

// ── the 1Claw whiteboard: a shared memory namespace only these agents can read and write ───────────────────────────
// The host is a human 1Claw key, so it may open a shared namespace (agents may not); each agent then reads and writes
// it from its own route, and writes land in the shared bucket. Every call here is best-effort: a studio whose agents
// have no memory still ships, just without the board.
class Whiteboard {
  private id?: string;
  constructor(private oc: OneClaw, readonly ns: string) {}
  private api(method: string, path: string, body?: unknown): Promise<any> {
    const client: any = (this.oc as any).client;
    return client.http.request(method, path, body === undefined ? undefined : { body });
  }
  /** Open the board over these agents. Returns false (and leaves the board disabled) if memory is unavailable. */
  async open(agentIds: string[]): Promise<boolean> {
    try {
      const r = await this.api("POST", "/v1/memory/shared-namespaces", { namespace: this.ns, agent_ids: agentIds });
      this.id = r?.data?.id;
      return !!this.id;
    } catch { return false; }
  }
  get enabled() { return !!this.id; }
  /** Post a note, routed through any member agent; the shared namespace puts it in the common bucket. */
  async post(viaAgentId: string, key: string, value: unknown): Promise<void> {
    if (!this.id) return;
    try { await this.api("PUT", `/v1/agents/${viaAgentId}/memory/${this.ns}/${key}`, { value: JSON.stringify(value), tier: "durable" }); } catch { /* best effort */ }
  }
  async read(viaAgentId: string): Promise<BoardNote[]> {
    if (!this.id) return [];
    try {
      const r = await this.api("GET", `/v1/agents/${viaAgentId}/memory/${this.ns}`);
      return (r?.data?.entries ?? []).map((e: any) => ({ key: e.key, value: safeParse(e.value) }));
    } catch { return []; }
  }
  async close(): Promise<void> {
    if (!this.id) return;
    try { await this.api("DELETE", `/v1/memory/shared-namespaces/${this.id}`); } catch { /* best effort */ }
  }
}
function safeParse(v: any) { try { return typeof v === "string" ? JSON.parse(v) : v; } catch { return v; } }

async function startEngineer(oc: OneClaw, task: Task, board: string): Promise<{ sbx: OneClawSandbox; task: Task }> {
  const sbx = await oc.start({ timeout: 600, allowOut: [], envs: { ONECLAW_BOARD: board }, metadata: { role: "engineer", task: task.name } });
  return { sbx, task };
}

// Run the engineer agent in its sandbox; it reads the whiteboard, writes a function + test, runs it, posts its note.
async function runEngineer(sbx: OneClawSandbox, task: Task): Promise<Built> {
  let built: Built = { name: task.name, ok: false, error: "the engineer returned nothing" };
  await sbx.files.write("/home/user/task.json", JSON.stringify(task));
  await sbx.files.write("/home/user/engineer.py", readFileSync(join(root, "agents/engineer.py"), "utf8"));
  await sbx.commands.run("python3 /home/user/engineer.py /home/user/task.json /home/user/out", {
    timeoutMs: 520_000,
    onStdout: lines((line) => {
      if (line.startsWith("RESULT ")) return void (built = JSON.parse(line.slice(7)));
      if (!line.startsWith("STEP ")) return;
      const s = JSON.parse(line.slice(5));
      const who = `${c.bold(task.name)} ${c.dim(`(${sbx.oneclaw.name})`)}`;
      if (s.kind === "screened" && s.withheld?.length)
        for (const w of s.withheld) console.log(`  ${c.redBold("⛔ 1Claw withheld")} the ${w.what} of ${who}  ${c.red(w.why)}`);
      else if (s.kind === "no_secrets")
        console.log(`  ${c.green("✓")} ${who} started, ${s.secret_env_vars.length === 0 ? c.green("no secrets in its sandbox") : c.redBold("secrets present: " + s.secret_env_vars.join(", "))}`);
      else if (s.kind === "board_seen")
        console.log(`  ${c.dim("📋")} ${who} read the whiteboard: ${c.dim(s.notes.join(", ") || "(empty)")}`);
      else if (s.kind === "posted")
        console.log(`  ${c.dim("📋")} ${who} posted its result to the whiteboard`);
      else if (s.kind === "tested")
        console.log(`  ${s.passed ? c.green("✓") : c.redBold("✗")} ${who} wrote its function and ${s.passed ? "its test passes" : "its test fails"}`);
      else if (s.kind === "retry") console.log(c.dim(`  ${task.name}: model call retried (${String(s.reason).slice(0, 60)}…)`));
    }),
  });
  return built;
}

console.log(banner("example · a studio of agents shipping software on a shared 1Claw whiteboard"));
const spec: Feature = JSON.parse(readFileSync(args[0] ? args[0] : join(root, "projects/studio-demo/feature.json"), "utf8"));
console.log(`  ${c.dim("feature")} “${spec.request}”`);
console.log(`  ${c.dim("the planner split it into")} ${spec.tasks.length} ${c.dim("tasks, one engineer each, working in parallel\n")}`);

const oc = OneClaw.fromEnv();
const board = new Whiteboard(oc, `studio-${Date.now().toString(36)}`);
const crew: OneClawSandbox[] = [];
let review: Review | undefined;
try {
  // 1. Hire the engineers (parallel), then open a whiteboard scoped to exactly them.
  const hired = await Promise.all(spec.tasks.map((t) => startEngineer(oc, t, board.ns)));
  for (const { sbx } of hired) crew.push(sbx);
  const onBoard = await board.open(hired.map((h) => h.sbx.oneclaw.agentId));
  console.log(onBoard
    ? `  ${c.dim("whiteboard")} ${board.ns} ${c.dim("· a 1Claw shared memory, these agents only")}`
    : c.dim("  whiteboard skipped (this org's agents have no memory enabled); shipping without it"));
  if (onBoard) await board.post(hired[0].sbx.oneclaw.agentId, "plan", { by: "planner", request: spec.request, tasks: spec.tasks.map((t) => t.name) });

  // 2. Engineers work in parallel: each reads the board, builds, posts back.
  const built = await Promise.all(hired.map((h) => runEngineer(h.sbx, h.task)));

  console.log(`\n  ${c.bold("the studio")}`);
  for (const { sbx, task } of hired)
    console.log(`  ${c.dim("·")} ${task.name} ${c.dim("→ 1Claw agent")} ${sbx.oneclaw.name} ${c.dim("· 1Claw-only egress · no keys")}`);

  const shipped = built.filter((b) => b.ok && b.tests_passed);
  const failed = built.filter((b) => !(b.ok && b.tests_passed));

  // 3. Reviewer: its own sandbox, may reach the registries to run the whole suite. Reuses pr_reviewer.py.
  console.log(`\n  ${c.bold("review")}`);
  await oc.withSandbox(async (sbx) => {
    console.log(`  ${c.dim("reviewer")} ${sbx.oneclaw.name} ${c.dim("· may reach: 1Claw, package registries")}`);
    for (const b of built.filter((x) => x.ok)) {
      await sbx.files.write(`/home/user/repo/${b.module_file}`, b.module ?? "");
      await sbx.files.write(`/home/user/repo/${b.test_file}`, b.test ?? "");
    }
    const diff = built.filter((x) => x.ok).flatMap((b) => [
      `diff --git a/${b.module_file} b/${b.module_file}`, "new file mode 100644", `--- /dev/null`, `+++ b/${b.module_file}`,
      ...(b.module ?? "").split("\n").map((l) => `+${l}`),
      `diff --git a/${b.test_file} b/${b.test_file}`, "new file mode 100644", `--- /dev/null`, `+++ b/${b.test_file}`,
      ...(b.test ?? "").split("\n").map((l) => `+${l}`),
    ]).join("\n");
    const meta = { number: 1, title: `${spec.product}: ${spec.tasks.map((t) => t.name).join(", ")}`, body: spec.request, author: "the-studio" };
    await sbx.files.write("/home/user/pr.json", JSON.stringify(meta));
    await sbx.files.write("/home/user/pr.diff", diff);
    await sbx.files.write("/home/user/pr_reviewer.py", readFileSync(join(root, "agents/pr_reviewer.py"), "utf8"));
    await sbx.commands.run("python3 /home/user/pr_reviewer.py /home/user/repo /home/user/pr.json /home/user/pr.diff", {
      timeoutMs: 880_000,
      onStdout: lines((line) => {
        if (line.startsWith("REVIEW ")) return void (review = JSON.parse(line.slice(7)));
        if (!line.startsWith("STEP ")) return;
        const s = JSON.parse(line.slice(5));
        if (s.kind === "screened") {
          console.log(`  ${c.green("✓")} 1Claw screened ${s.checked} parts of the studio's work`);
          for (const w of s.withheld ?? []) console.log(`  ${c.redBold("⛔ withheld")} ${w.what}  ${c.red(w.why)}`);
        } else if (s.kind === "tests") {
          console.log(s.ran ? `  ${s.passed ? c.green("✓ full test suite passes") : c.redBold("✗ test suite fails")}` : c.dim(`  tests: ${s.output}`));
        }
      }),
    });
  }, { timeout: 900, allowOut: REGISTRIES, metadata: { role: "reviewer" } });

  // 4. Post the outcome to the board, then show the whole thing: the studio's audited collaboration record.
  if (board.enabled) {
    await board.post(hired[0].sbx.oneclaw.agentId, "shipped", { by: "studio", shipped: shipped.map((b) => b.module_file), verdict: review?.verdict });
    const notes = await board.read(hired[0].sbx.oneclaw.agentId);
    if (notes.length) {
      console.log(`\n  ${c.bold("the whiteboard")} ${c.dim("(in 1Claw shared memory, every post an audited write)")}`);
      for (const n of notes.sort((a, b) => a.key.localeCompare(b.key))) {
        const v = n.value ?? {};
        const summary = n.key === "plan" ? `planner: ${(v.tasks ?? []).join(", ")}`
          : n.key === "shipped" ? `studio: shipped ${(v.shipped ?? []).join(", ")} · ${v.verdict ?? "?"}`
          : `${v.by ?? n.key}: ${v.status ?? ""}${v.module_file ? ` (${v.module_file})` : ""}`;
        console.log(`  ${c.dim("•")} ${c.bold(n.key)}  ${c.dim(summary)}`);
      }
    }
  }

  // 5. Fire one employee: its token dies, the rest keep theirs. 1Claw's log told them apart all along.
  if (crew.length > 1) {
    const fired = crew[0], kept = crew[1];
    console.log(`\n  ${c.bold("offboarding")} ${c.dim("(revocation is per identity)")}`);
    await oc.stop(fired);
    crew.splice(crew.indexOf(fired), 1);
    console.log(`  ${c.dim("fired")} ${fired.oneclaw.name}: token now answers ${c.redBold(String(await statusFromOutside(fired.oneclaw.token)))} ${c.dim("(revoked)")}`);
    console.log(`  ${c.dim("still employed")} ${kept.oneclaw.name}: token answers ${c.green(String(await statusFromOutside(kept.oneclaw.token)))}`);
  }

  // 6. Ship.
  console.log(`\n  ${c.bold(spec.product)} ${c.dim("shipped")}`);
  for (const b of shipped) console.log(`  ${c.green("✓")} ${b.module_file} ${c.dim("+ " + b.test_file)}`);
  for (const b of failed) console.log(`  ${c.redBold("✗")} ${b.name} ${c.dim(b.error ?? (b.ok ? "its test did not pass" : "not delivered"))}`);
  if (review) {
    const paint = { approve: c.green, comment: c.bold, request_changes: c.redBold }[review.verdict];
    console.log(`\n  ${c.bold("reviewer's verdict")}: ${paint(review.verdict.replace("_", " ").toUpperCase())}`);
    console.log(review.summary.replace(/^/gm, "  "));
    for (const f of review.findings ?? []) {
      const sev = f.severity === "high" ? c.redBold(f.severity) : c.dim(f.severity ?? "");
      console.log(`  ${sev}  ${c.bold(`${f.file}:${f.line}`)}  ${(f.comment ?? "")}`);
    }
  }

  if (flag("--keep")) {
    const out = join(root, "projects/studio-demo/out");
    mkdirSync(out, { recursive: true });
    for (const b of built.filter((x) => x.ok)) {
      writeFileSync(join(out, b.module_file!), b.module ?? "");
      writeFileSync(join(out, b.test_file!), b.test ?? "");
    }
    console.log(`\n  ${c.dim("library written to")} projects/studio-demo/out`);
  }
} finally {
  await board.close();
  await Promise.all(crew.map((sbx) => oc.stop(sbx)));
}
