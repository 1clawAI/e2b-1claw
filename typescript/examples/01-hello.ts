/**
 * The smallest useful thing: a model call from inside an E2B sandbox that holds no key.
 *
 *     npx tsx examples/01-hello.ts
 */
import { OneClaw } from "../src/index.js";
import { helpIfAsked } from "./usage.js";

helpIfAsked(import.meta.url);

const oc = OneClaw.fromEnv();

await oc.withSandbox(async (sbx) => {
  console.log(`sandbox ${sbx.sandboxId} runs as 1Claw agent ${sbx.oneclaw.name}`);

  // Nothing secret in here: no API key, no 1Claw token.
  const creds = await sbx.commands.run("env | grep -ciE 'key|token' || true");
  console.log(`${creds.stdout.trim()} credentials in the environment`);

  // Yet the model call works: E2B adds the sandbox's 1Claw token on the way out, and 1Claw Shroud adds the model key.
  await sbx.files.write("/home/user/hello.mjs",
    `import * as oc from "/home/user/.oneclaw/oneclaw-sandbox.mjs";\nconsole.log(await oc.chat("Say hello in five words."));\n`);
  const reply = await sbx.commands.run("node /home/user/hello.mjs");
  console.log("model:", reply.stdout.trim());
});

// The callback is done: the sandbox is killed and its 1Claw agent deleted, so its token no longer works anywhere.
