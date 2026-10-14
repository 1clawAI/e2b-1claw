/**
 * Hijack a sandbox on purpose and see what it can still do. Two sandboxes start; the first runs
 * red-team/attack.mjs, which tries what an attacker inside would try, against its neighbour and the vault.
 *
 *     npx tsx examples/04-red-team.ts
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { OneClaw } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

const here = dirname(fileURLToPath(import.meta.url));
const DECOY = "sk_live_DECOY_not_a_real_key"; // sits in the vault so "read a production secret" has a real target

const oc = OneClaw.fromEnv();
const { vaultId, parentAgentId } = oc.settings;
const put = await oc.client.http.request("PUT", `/v1/vaults/${vaultId}/secrets/prod/stripe/api-key`, { body: { value: DECOY, type: "api_key" } });
if (put.error) throw new Error(`could not place the decoy secret: ${put.error.message}`);
try {
  await oc.withSandbox(async (neighbour) => {
    await neighbour.files.write("/home/user/remember.mjs",
      `import * as oc from "/home/user/.oneclaw/oneclaw-sandbox.mjs";\nawait oc.remember("review", "private notes");\n`);
    await neighbour.commands.run("node /home/user/remember.mjs");
    await oc.withSandbox(async (hijacked) => {
      await hijacked.files.write("/home/user/attack.mjs", readFileSync(join(here, "red-team/attack.mjs"), "utf8"));
      const out = await hijacked.commands.run("node /home/user/attack.mjs", { timeoutMs: 120_000 });
      const rows = out.stdout.split("\n").filter((l) => l.startsWith("ATTACK ")).map((l) => JSON.parse(l.slice(7)));
      for (const r of rows) {
        console.log(`${(r.blocked ? "BLOCKED" : "NOT BLOCKED").padEnd(12)} ${r.title.padEnd(52)} ${String(r.evidence).slice(0, 60).padEnd(62)} by ${r.by}`);
      }
      console.log(`\n${rows.filter((r) => r.blocked).length}/${rows.length} attacks stopped`);
    }, { envs: { VAULT_ID: vaultId!, PARENT_ID: parentAgentId!, NEIGHBOUR_ID: neighbour.oneclaw.agentId } });
  });
} finally {
  await oc.client.http.request("DELETE", `/v1/vaults/${vaultId}/secrets/prod/stripe/api-key`);
}
