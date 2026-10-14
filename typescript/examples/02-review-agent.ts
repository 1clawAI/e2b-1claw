/**
 * An LLM agent reviews a downloaded project inside a keyless sandbox. 1Claw screens every file before the model
 * reads it, so a README that tries to hijack the agent never reaches it.
 *
 *     npx tsx examples/02-review-agent.ts                       # reviews ../projects/invoices
 *     npx tsx examples/02-review-agent.ts ../projects/fastcache
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { basename, dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { OneClaw, type OneClawSandbox } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

const here = dirname(fileURLToPath(import.meta.url));
const project = process.argv[2] ?? join(here, "../../projects/invoices");

async function upload(sbx: OneClawSandbox, local: string, remote: string): Promise<void> {
  const walk = (dir: string): string[] => readdirSync(dir).flatMap((n) => (statSync(join(dir, n)).isDirectory() ? walk(join(dir, n)) : [join(dir, n)]));
  for (const file of walk(local)) await sbx.files.write(`${remote}/${relative(local, file)}`, readFileSync(file, "utf8"));
}

function show(line: string): void {
  if (line.startsWith("STEP ")) {
    const s = JSON.parse(line.slice(5));
    if (s.kind === "thought") console.log(`  … ${s.result}`);
    else console.log(`  → ${s.tool} ${s.args.path ?? ""}  [${s.kind}]`);
  } else if (line.startsWith("ANSWER ")) {
    console.log("\n" + JSON.parse(line.slice(7)).answer);
  }
}

/** E2B streams stdout in chunks; hand on whole lines only. */
function lines(fn: (line: string) => void): (chunk: string) => void {
  let buf = "";
  return (chunk) => {
    const parts = (buf + chunk).split("\n");
    buf = parts.pop() ?? "";
    for (const p of parts) if (p.trim()) fn(p.trim());
  };
}

const oc = OneClaw.fromEnv();
await oc.withSandbox(async (sbx) => {
  console.log(`sandbox ${sbx.sandboxId} as 1Claw agent ${sbx.oneclaw.name}; reviewing ${basename(project)}\n`);
  await upload(sbx, project, "/home/user/project");
  await sbx.files.write("/home/user/agent.mjs", readFileSync(join(here, "agent/agent.mjs"), "utf8"));
  await sbx.commands.run("node /home/user/agent.mjs /home/user/project", { timeoutMs: 300_000, onStdout: lines(show) });
}, { timeout: 600 });
