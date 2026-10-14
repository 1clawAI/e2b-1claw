/**
 * Many sandboxes, one identity each. Revoking one leaves the others working, and 1Claw's log tells them apart.
 *
 *     npx tsx examples/03-fleet.ts
 */
import { OneClaw } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

async function statusFromOutside(token: string): Promise<number> {
  const res = await fetch("https://api.1claw.co/v1/shroud/inspect-content", {
    method: "POST", body: JSON.stringify({ content: "hello" }),
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
  });
  return res.status;
}

const oc = OneClaw.fromEnv();
const fleet = await Promise.all([0, 1, 2].map(() => oc.start()));
try {
  for (const sbx of fleet) console.log(`${sbx.sandboxId}  →  1Claw agent ${sbx.oneclaw.name}`);

  const victim = fleet[1];
  console.log(`\nstopping ${victim.sandboxId} …`);
  await oc.stop(victim);
  for (const sbx of fleet) {
    console.log(`${sbx.oneclaw.name}: token answers ${await statusFromOutside(sbx.oneclaw.token)}${sbx === victim ? "   (revoked with its sandbox)" : ""}`);
  }
} finally {
  await Promise.all(fleet.map((sbx) => oc.stop(sbx)));
}
