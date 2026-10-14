/**
 * An AI data analyst: ask a question about a CSV, and the model writes and runs the analysis in a keyless sandbox.
 *
 *     npx tsx examples/05-data-analyst.ts                                   # the sample orders data
 *     npx tsx examples/05-data-analyst.ts my.csv "What drives churn? Chart it."
 *
 * Model-written code runs where there are no keys, and every free-text value in the data is screened by 1Claw first:
 * the sample has a customer note that tries to hijack the analyst, and it never reaches the model. The chart is saved
 * as out/chart.png under the directory you run it from (overwritten each run). The agent itself is ../agents/data_analyst.py (pandas lives in Python).
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { banner, colour } from "../src/brand.js";
import { OneClaw } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const csv = process.argv[2] ?? join(root, "datasets/orders.csv");
if (!existsSync(csv)) throw new Error(`No such file: ${csv}`); // before any sandbox starts
const question = process.argv[3] ?? "Which region grew fastest from the first quarter to the last, and which product drove that growth? "
  + "Chart quarterly revenue by region.";
const c = colour();
let chart: string | undefined;

function show(line: string): void {
  if (!line.startsWith("STEP ")) return;
  const s = JSON.parse(line.slice(5));
  if (s.kind === "screened") {
    console.log(`  ${c.green("✓")} 1Claw screened ${s.values_checked} free-text values in ${s.text_columns.join(", ") || "no columns"}`);
    for (const w of s.withheld) console.log(`  ${c.redBold("⛔ withheld")} ${c.red(w.why)}  ${c.dim(`“${w.preview}…”`)}`);
  } else if (s.kind === "code") {
    console.log(`\n  ${c.bold(`💭 ${s.thought}`)}`);
    console.log(c.dim(s.code.replace(/^/gm, "    ")));
  } else if (s.kind === "result" || s.kind === "error") {
    const out = s.output.slice(0, 1200).replace(/^/gm, "    ");
    console.log(s.kind === "result" ? out : c.redBold(out));
  } else if (s.kind === "chart") {
    chart = s.path;
  } else if (s.kind === "answer") {
    console.log(`\n  ${c.green("Answer")}\n${s.answer.replace(/^/gm, "  ")}\n`);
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

console.log(banner("example · an AI data analyst whose code runs with no keys"));
console.log(`  ${c.dim("data")} ${csv.split("/").pop()}   ${c.dim("question")} ${question}\n`);
const oc = OneClaw.fromEnv();
await oc.withSandbox(async (sbx) => {
  const keys = (await sbx.commands.run("env | grep -ciE 'key|token|secret' || true")).stdout.trim();
  console.log(`  ${c.dim("sandbox")} ${sbx.sandboxId} ${c.dim("as 1Claw agent")} ${sbx.oneclaw.name}  ${c.dim(`· credentials inside: ${keys} · internet: 1Claw only`)}`);
  await sbx.files.write("/home/user/input.csv", readFileSync(csv, "utf8"));
  await sbx.files.write("/home/user/data_analyst.py", readFileSync(join(root, "agents/data_analyst.py"), "utf8"));
  await sbx.commands.run(`python3 /home/user/data_analyst.py /home/user/input.csv ${JSON.stringify(question)}`,
    { timeoutMs: 540_000, onStdout: lines(show) });
  if (chart) {
    mkdirSync("out", { recursive: true });
    writeFileSync("out/chart.png", await sbx.files.read(chart, { format: "bytes" }));
    console.log(`  ${c.green("✓")} chart saved to ${c.bold("out/chart.png")}`);
  }
}, { template: "code-interpreter-v1", timeout: 600 });   // pandas and matplotlib preinstalled
