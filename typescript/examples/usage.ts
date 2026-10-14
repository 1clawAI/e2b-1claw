/** `--help` for the examples: print the file's leading comment and stop before any sandbox starts. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export function helpIfAsked(moduleUrl: string): void {
  if (!process.argv.some((a) => a === "--help" || a === "-h")) return;
  const doc = readFileSync(fileURLToPath(moduleUrl), "utf8").match(/\/\*\*([\s\S]*?)\*\//)?.[1] ?? "";
  console.log(doc.split("\n").map((l) => l.replace(/^\s*\* ?/, "")).join("\n").trim());
  process.exit(0);
}
