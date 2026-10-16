/**
 * A studio of agents that ships software together, collaborating on a 1Claw whiteboard.
 *
 *     npx tsx examples/07-studio.ts                     # the demo feature in ../projects/studio-demo (needs 1Claw creds)
 *     npx tsx examples/07-studio.ts path/to/feature.json
 *     add --keep to leave the shipped library in ../projects/studio-demo/out
 *
 * Each "employee" is its own E2B sandbox with its own 1Claw identity and no keys. The engineers work in parallel,
 * locked to 1Claw only; a reviewer signs off; firing one employee revokes only its token. They coordinate on a
 * whiteboard that lives in 1Claw memory: the host (a human 1Claw key) gives each engineer a board (its own memory
 * namespace), posts its brief there, and each engineer reads the brief and posts its result back; the host reads
 * every board to assemble the record. Every entry is an audited memory write only the studio can see. If this org's
 * agents don't have memory enabled the whiteboard is skipped and the rest runs unchanged. The engineer agent is
 * ../agents/engineer.py; the reviewer reuses ../agents/pr_reviewer.py.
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

// ── the 1Claw whiteboard: the studio's shared record, kept in 1Claw agent memory ────────────────────────────────────
// Each engineer gets a durable memory namespace (the board) that only it and the studio host can touch: the host (a
// human 1Claw key) posts each engineer its brief, the engineer reads it and posts its result back, and the host reads
// every engineer's board to assemble the whole thing. Every entry is an audited 1Claw memory write, and when an
// engineer is let go its board is deleted with it (the entries cascade). Best-effort throughout: a studio whose agents
// have no memory still ships, just without the board.
//
// The natural fit is one shared namespace every member writes into. That path is blocked by a server-side bug (shared
// writes land under a nil agent id that violates the agent_memory foreign key and 500s), so the studio keeps a
// per-engineer board the host aggregates instead. See the README; the fix is filed with 1Claw.
class Whiteboard {
  private live = false;
  constructor(private oc: OneClaw, readonly ns: string) {}
  private api(method: string, path: string, body?: unknown): Promise<any> {
    const client: any = (this.oc as any).client;
    return client.http.request(method, path, body === undefined ? undefined : { body });
  }
  get enabled() { return this.live; }
  /** Post an entry to one engineer's board. The first entry that lands marks the board live. */
  async post(agentId: string, key: string, value: unknown): Promise<void> {
    try {
      await this.api("PUT", `/v1/agents/${agentId}/memory/${this.ns}/${key}`, { value: JSON.stringify(value), tier: "durable" });
      this.live = true;
    } catch { /* best effort: this org's agents may have no memory enabled */ }
  }
  /** Read one engineer's board. */
  async read(agentId: string): Promise<BoardNote[]> {
    try {
      const r = await this.api("GET", `/v1/agents/${agentId}/memory/${this.ns}`);
      const entries = r?.entries ?? r?.data?.entries ?? [];
      return entries.map((e: any) => ({ key: e.key, value: safeParse(e.value) }));
    } catch { return []; }
  }
}
function safeParse(v: any) { try { return typeof v === "string" ? JSON.parse(v) : v; } catch { return v; } }

async function startEngineer(oc: OneClaw, task: Task, board: string): Promise<{ sbx: OneClawSandbox; task: Task }> {
  const sbx = await oc.start({
    timeout: 600, allowOut: [], envs: { ONECLAW_BOARD: board },
    memoryEnabled: true, memoryNamespaces: [board], metadata: { role: "engineer", task: task.name },
  });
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

console.log(banner("example · a studio of agents shipping software on a 1Claw whiteboard"));
const spec: Feature = JSON.parse(readFileSync(args[0] ? args[0] : join(root, "projects/studio-demo/feature.json"), "utf8"));
console.log(`  ${c.dim("feature")} “${spec.request}”`);
console.log(`  ${c.dim("the planner split it into")} ${spec.tasks.length} ${c.dim("tasks, one engineer each, working in parallel\n")}`);

const oc = OneClaw.fromEnv();
const board = new Whiteboard(oc, `studio-${Date.now().toString(36)}`);
const crew: OneClawSandbox[] = [];
let review: Review | undefined;
try {
  // 1. Hire the engineers (parallel), each with a board (its own 1Claw memory namespace), then post each its brief.
  const hired = await Promise.all(spec.tasks.map((t) => startEngineer(oc, t, board.ns)));
  for (const { sbx } of hired) crew.push(sbx);
  await Promise.all(hired.map((h) =>
    board.post(h.sbx.oneclaw.agentId, "brief", { by: "planner", request: spec.request, task: h.task.name, signature: h.task.signature })));
  console.log(board.enabled
    ? `  ${c.dim("whiteboard")} ${board.ns} ${c.dim("· 1Claw agent memory, only the studio can read it; every post audited")}`
    : c.dim("  whiteboard skipped (this org's agents have no memory enabled); shipping without it"));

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

  // 4. Tell each engineer the outcome, then read every board back: the studio's audited collaboration record.
  if (board.enabled) {
    await Promise.all(hired.map((h) =>
      board.post(h.sbx.oneclaw.agentId, "shipped", { by: "studio", verdict: review?.verdict, shipped: shipped.map((b) => b.module_file) })));
    const boards = await Promise.all(hired.map(async (h) => ({ task: h.task.name, notes: await board.read(h.sbx.oneclaw.agentId) })));
    if (boards.some((b) => b.notes.length)) {
      console.log(`\n  ${c.bold("the whiteboard")} ${c.dim("(each engineer's board in 1Claw memory, every entry an audited write)")}`);
      for (const b of boards) {
        const note = b.notes.find((n) => n.key === `note:${b.task}`)?.value ?? {};
        const brief = b.notes.find((n) => n.key === "brief") ? "briefed" : "—";
        const status = note.status ? `${note.status}${note.module_file ? ` (${note.module_file})` : ""}` : "no result";
        console.log(`  ${c.dim("•")} ${c.bold(b.task)}  ${c.dim(`${brief} → ${status}`)}`);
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
  // No board to tear down: each engineer's board lives in its own 1Claw memory and is deleted when the agent is.
  await Promise.all(crew.map((sbx) => oc.stop(sbx)));
}
