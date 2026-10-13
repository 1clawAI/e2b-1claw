#!/usr/bin/env node
/**
 * `e2b-oneclaw-gc`: delete child agents whose sandbox is gone.
 *
 * `oc.withSandbox()` cleans up after itself, but a host process that crashes or is killed cannot. Run this from a
 * cron job or at startup: any child of the parent agent with no running E2B sandbox is deleted, which revokes its
 * token. Children younger than --min-age seconds (default 120) are left alone, so a sandbox still starting is safe.
 *
 *   e2b-oneclaw-gc [--dry-run] [--min-age 120]
 */
import { readFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { Sandbox } from "e2b";
import { oneclawClient, settingsFromEnv } from "../config.js";
import type { OneclawHttp } from "../identity.js";

async function main(): Promise<void> {
  const { values: args } = parseArgs({
    options: { "dry-run": { type: "boolean", default: false }, "min-age": { type: "string", default: "120" }, help: { type: "boolean", short: "h" } },
  });
  if (args.help) return void console.log(readFileSync(new URL(import.meta.url), "utf8").split("*/")[0].replace(/^#!.*\n\/\*\*\n?/, "").replace(/^ \* ?/gm, ""));
  const s = settingsFromEnv();
  const client = oneclawClient(s) as unknown as OneclawHttp;
  const minAge = Number(args["min-age"]);

  const running = new Set<string>();
  const pages = Sandbox.list();
  while (pages.hasNext) for (const info of await pages.nextItems()) if (info.metadata?.oneclaw_agent_id) running.add(info.metadata.oneclaw_agent_id);

  const r = await client.http.request<{ agents?: { id: string; name: string; created_at: string }[] }>("GET", `/v1/agents/${s.parentAgentId}/children`);
  if (r.error) throw new Error(`Could not list the parent's children (${r.meta?.status}): ${r.error.message}`);
  const children = Array.isArray(r.data) ? r.data : r.data?.agents ?? [];
  const age = (ch: { created_at?: string }) => (ch.created_at ? (Date.now() - Date.parse(ch.created_at)) / 1000 : Infinity);
  const orphans = children.filter((ch) => !running.has(ch.id) && age(ch) >= minAge);
  const young = children.filter((ch) => !running.has(ch.id) && age(ch) < minAge).length;

  const pol = await client.http.request<{ policies?: { id: string; principal_id: string }[] }>("GET", `/v1/vaults/${s.vaultId}/policies`);
  const policies = pol.data?.policies ?? [];
  for (const ch of orphans) {
    console.log(`  ${args["dry-run"] ? "·  would delete" : "✗  deleted"}  ${ch.name}  (${ch.id})`);
    if (args["dry-run"]) continue;
    await client.http.request("DELETE", `/v1/agents/${ch.id}`);
    for (const p of policies.filter((p) => p.principal_id === ch.id)) await client.http.request("DELETE", `/v1/vaults/${s.vaultId}/policies/${p.id}`);
  }
  console.log(`  ${children.length} child agents: ${children.length - orphans.length - young} with a running sandbox, ${young} too new to judge, `
    + `${orphans.length} orphaned${args["dry-run"] && orphans.length ? " (dry run: nothing deleted)" : ""}.`);
}

main().catch((e) => {
  console.error(e instanceof Error ? e.message : e);
  process.exit(1);
});
