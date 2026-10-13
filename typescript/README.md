# e2b-oneclaw for TypeScript

Give every E2B sandbox its own 1Claw identity, and no keys. The [repository README](../README.md) covers what it
does, the quickstart, how it works and the security model; this page is the TypeScript reference.

```bash
cd typescript && npm install   # Node 20+; also builds the package
```

```ts
import { OneClaw } from "e2b-oneclaw";

const oc = OneClaw.fromEnv();                   // reads .env here, or one level up
await oc.withSandbox(async (sbx) => {
  await sbx.files.write("/home/user/hi.mjs",
    `import * as oc from "/home/user/.oneclaw/oneclaw-sandbox.mjs";\nconsole.log(await oc.chat("hi"));\n`);
  console.log((await sbx.commands.run("node /home/user/hi.mjs")).stdout);
}, { timeout: 600, allowOut: ["registry.npmjs.org"] });
```

| | |
|---|---|
| `OneClaw.fromEnv()` | settings from the environment and `.env` |
| `oc.withSandbox(fn, opts)` | runs `fn` with an e2b `Sandbox` that has `.oneclaw` (its identity) and `.oneclawTimings`, then always stops it |
| `oc.start(opts)` / `oc.stop(sbx)` | the same without the callback |
| `createIdentity` / `revokeIdentity` | the child-agent lifecycle on its own, if you start sandboxes yourself |

Inside the sandbox, `/home/user/.oneclaw/oneclaw-sandbox.mjs` exports `chat`, `inspect`, `readUntrusted`,
`remember` and `recall`; its types are in `oneclaw-sandbox.d.mts`. A Python helper sits next to it, so a
TypeScript host can run Python agents too.

1Claw's TypeScript SDK has no helper for child agents yet, so this package calls that endpoint through the SDK's
authenticated HTTP layer.

Commands: `npx e2b-oneclaw-setup`, `npx e2b-oneclaw-verify`, `npx e2b-oneclaw-gc` (each takes `--help`).

Examples: `npx tsx examples/01-hello.ts` through `04-red-team.ts`.

Tests: `npm test` (offline, with fakes for E2B and 1Claw) and `npm run typecheck`.
