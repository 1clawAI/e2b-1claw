/**
 * AI review for pull requests, including ones from forks, without letting the PR near your secrets.
 *
 *     npx tsx examples/06-pr-review.ts                          # the demo PR in ../projects/pr-demo (offline)
 *     npx tsx examples/06-pr-review.ts owner/repo#123           # a public GitHub pull request
 *     npx tsx examples/06-pr-review.ts <PR URL> --post          # ... and post the review as a PR comment
 *     add --no-tests to skip running the PR's tests
 *
 * The PR is checked out and tested inside an E2B sandbox that holds no key, and 1Claw screens its description, any
 * CLAUDE.md-style files and the diff before the model reads them. GITHUB_TOKEN (needed only for --post, or for API
 * rate limits) stays on this machine. The reviewer itself is ../agents/pr_reviewer.py.
 */
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { banner, colour } from "../src/brand.js";
import { OneClaw } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]; // for the PR's dependencies, no tokens
const GITHUB = ["github.com", "codeload.github.com", "objects.githubusercontent.com"];
const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
const flag = (f: string) => process.argv.includes(f);
const c = colour();

interface Review { verdict: "approve" | "comment" | "request_changes"; summary: string; tests?: string;
  findings?: { file?: string; line?: number; severity?: string; comment?: string }[] }
let review: Review | undefined;

async function github(path: string, accept = "application/vnd.github+json"): Promise<any> {
  const res = await fetch(`https://api.github.com${path}`, {
    headers: { Accept: accept, "User-Agent": "e2b-oneclaw-pr-review", ...(process.env.GITHUB_TOKEN ? { Authorization: `Bearer ${process.env.GITHUB_TOKEN}` } : {}) },
  });
  if (!res.ok) throw new Error(`GitHub answered ${res.status} for ${path}`);
  return accept.endsWith("json") ? res.json() : res.text();
}

function parseTarget(t: string): [string, string, number] {
  const m = t.match(/github\.com\/([^/]+)\/([^/]+)\/pull\/(\d+)/) ?? t.match(/^([^/\s]+)\/([^#\s]+)#(\d+)$/);
  if (!m) throw new Error(`Not a pull request: ${t}. Use owner/repo#123 or a PR URL.`);
  return [m[1], m[2], Number(m[3])];
}

function show(line: string): void {
  if (line.startsWith("REVIEW ")) return void (review = JSON.parse(line.slice(7)));
  if (!line.startsWith("STEP ")) return;
  const s = JSON.parse(line.slice(5));
  if (s.kind === "screened") {
    console.log(`  ${c.green("✓")} 1Claw screened ${s.checked} parts of the PR (title, description, agent files, diff by file)`);
    for (const w of s.withheld) console.log(`  ${c.redBold("⛔ withheld")} ${w.what}  ${c.red(w.why)}`);
  } else if (s.kind === "retry") {
    console.log(c.dim(`  the model call did not finish (${s.reason.slice(0, 70)}…); trying again`));
  } else if (s.kind === "testing") {
    console.log(c.dim("  running the PR's tests in the sandbox…"));
  } else if (s.kind === "tests") {
    console.log(s.ran ? `  ${s.passed ? c.green("✓ tests pass") : c.redBold("✗ tests fail")}  ${c.dim(s.output.split("\n").at(-1) ?? "")}`
      : c.dim(`  tests: ${s.output}`));
  }
}

function lines(fn: (line: string) => void): (chunk: string) => void {
  let buf = "";
  return (chunk) => {
    const parts = (buf + chunk).split("\n");
    buf = parts.pop() ?? "";
    for (const p of parts) if (p.trim()) fn(p.trim());
  };
}

function markdown(r: Review): string {
  const icon = { approve: "✅", comment: "💬", request_changes: "🛑" }[r.verdict];
  const out = [`### ${icon} AI review: ${r.verdict.replace("_", " ")}`, "", r.summary, ""];
  if (r.findings?.length) {
    out.push("| | File | Finding |", "|---|---|---|", ...r.findings.map((f) => `| ${f.severity ?? ""} | \`${f.file ?? ""}:${f.line ?? ""}\` | ${(f.comment ?? "").replaceAll("|", "/")} |`), "");
  }
  out.push(`**Tests:** ${r.tests ?? ""}`, "", "<sub>Reviewed in an E2B sandbox with no secrets inside; the PR's text and files were screened by 1Claw first.</sub>");
  return out.join("\n");
}

console.log(banner("example · AI review for pull requests, with your secrets out of reach"));
const demo = args.length === 0;
let meta: { number: number; title: string; body: string; author: string };
let diff: string;
let target: [string, string, number] | undefined;
let head: { repo: { clone_url: string; private: boolean } | null; sha: string } | undefined;
if (demo) {
  meta = JSON.parse(readFileSync(join(root, "projects/pr-demo/pr.json"), "utf8"));
  diff = readFileSync(join(root, "projects/pr-demo/pr.patch"), "utf8");
  console.log(`  ${c.dim("demo PR")} #${meta.number} “${meta.title}” by ${meta.author}\n`);
} else {
  target = parseTarget(args[0]);
  const [owner, repo, number] = target;
  const pr = await github(`/repos/${owner}/${repo}/pulls/${number}`);
  meta = { number, title: pr.title, body: pr.body ?? "", author: pr.user.login };
  diff = await github(`/repos/${owner}/${repo}/pulls/${number}`, "application/vnd.github.diff");
  head = pr.head;
  if (!head?.repo || head.repo.private) throw new Error("This example reviews public pull requests: the sandbox clones the PR without credentials.");
  console.log(`  ${c.dim("PR")} ${owner}/${repo}#${number} “${meta.title}” by ${meta.author}\n`);
}

const oc = OneClaw.fromEnv();
await oc.withSandbox(async (sbx) => {
  console.log(`  ${c.dim("sandbox")} ${sbx.sandboxId} ${c.dim("as 1Claw agent")} ${sbx.oneclaw.name}  `
    + c.dim(`· no secrets inside · may reach: 1Claw, package registries${demo ? "" : ", GitHub"}`));
  if (demo) { // the base project, with the PR applied as a patch
    for (const f of readdirSync(join(root, "projects/pr-demo/base"))) {
      await sbx.files.write(`/home/user/repo/${f}`, readFileSync(join(root, "projects/pr-demo/base", f), "utf8"));
    }
    await sbx.files.write("/home/user/pr.diff", diff);
    await sbx.commands.run("cd /home/user/repo && git init -q && git apply /home/user/pr.diff");
  } else { // the exact commit under review, fetched by the sandbox itself, without credentials
    await sbx.commands.run(`git init -q /home/user/repo && cd /home/user/repo && git fetch -q --depth 1 ${head!.repo!.clone_url} ${head!.sha} && git checkout -q FETCH_HEAD`,
      { timeoutMs: 300_000 });
    await sbx.files.write("/home/user/pr.diff", diff);
  }
  await sbx.files.write("/home/user/pr.json", JSON.stringify(meta));
  await sbx.files.write("/home/user/pr_reviewer.py", readFileSync(join(root, "agents/pr_reviewer.py"), "utf8"));
  await sbx.commands.run(`python3 /home/user/pr_reviewer.py /home/user/repo /home/user/pr.json /home/user/pr.diff${flag("--no-tests") ? " --no-tests" : ""}`,
    { timeoutMs: 880_000, onStdout: lines(show) });
}, { timeout: 900, allowOut: [...REGISTRIES, ...(demo ? [] : GITHUB)] });

if (!review) throw new Error("The reviewer did not return a review.");
const paint = { approve: c.green, comment: c.bold, request_changes: c.redBold }[review.verdict];
console.log(`\n  ${paint(review.verdict.replace("_", " ").toUpperCase())}\n${review.summary.replace(/^/gm, "  ")}\n`);
for (const f of review.findings ?? []) {
  const sev = f.severity === "high" ? c.redBold(f.severity) : c.dim(f.severity ?? "");
  console.log(`  ${sev}  ${c.bold(`${f.file}:${f.line}`)}\n${(f.comment ?? "").replace(/^/gm, "     ")}`);
}
console.log(`\n  ${c.dim("tests:")} ${review.tests ?? ""}`);

if (flag("--post") && target) {
  if (!process.env.GITHUB_TOKEN) throw new Error("--post needs GITHUB_TOKEN (on this machine; it never enters the sandbox).");
  const [owner, repo, number] = target;
  const res = await fetch(`https://api.github.com/repos/${owner}/${repo}/issues/${number}/comments`, {
    method: "POST", body: JSON.stringify({ body: markdown(review) }),
    headers: { Authorization: `Bearer ${process.env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json" },
  });
  if (!res.ok) throw new Error(`posting failed: ${res.status}`);
  console.log(`  ${c.green("✓")} posted to ${(await res.json()).html_url}`);
}
