# 1Claw for E2B: sandboxes that hold no keys

An official [1Claw](https://1claw.co) starter: give every [E2B](https://e2b.dev) sandbox its own 1Claw identity, and
no keys — in **Python** or **TypeScript**.

> **Status: preview, still being improved.** It works end to end today (see `e2b-oneclaw-verify`), and fixes are
> still landing. Feedback welcome as issues.

Your agent runs in an [E2B](https://e2b.dev) sandbox. Usually its API keys run in there with it, as environment
variables that any code in the sandbox can read, and that a single poisoned README can talk the agent into sending
away.

This starter gives every sandbox its own [1Claw](https://1claw.co) identity instead, in **Python** or **TypeScript**:

```python
from e2b_oneclaw import OneClaw

oc = OneClaw.from_env()
with oc.sandbox() as sbx:                      # a normal e2b.Sandbox
    sbx.commands.run("python3 my_agent.py")    # calls models and APIs through 1Claw, with no key inside
# sandbox gone → its 1Claw agent deleted → its token stops working everywhere, at once
```

```ts
import { OneClaw } from "e2b-oneclaw";

const oc = OneClaw.fromEnv();
await oc.withSandbox(async (sbx) => {          // a normal e2b Sandbox
  await sbx.commands.run("node my-agent.mjs"); // calls models and APIs through 1Claw, with no key inside
});                                            // sandbox gone → its 1Claw agent deleted → its token dead
```

- **No key in the sandbox.** Not the model key, not even the 1Claw token: E2B adds the token to requests for 1Claw
  at the network layer, and 1Claw adds the model key on its side.
- **One identity per sandbox.** Each sandbox is a 1Claw *child agent* with its own short-lived token, bounded by a
  parent agent you configure once. It can never do more than the parent.
- **Untrusted input is screened.** Files and pages the agent reads go through 1Claw first; text that tries to
  instruct the agent is withheld before the model sees it.
- **Revoked with the sandbox.** Stop the sandbox and its identity is deleted. A copied token gets `401` on its next call.
- **Every call is logged** per sandbox, with model, tokens, cost and an injection score.

| | |
|---|---|
| [`python/`](python) | the `e2b-oneclaw` Python package, its commands, examples and tests |
| [`typescript/`](typescript) | the `e2b-oneclaw` npm package, the same API and commands, examples and tests |
| [`agents/`](agents) | the agents that run inside the sandbox (data analyst, PR reviewer) and a GitHub Action |
| [`projects/`](projects), [`datasets/`](datasets) | sample projects, a demo pull request and sample data the examples use |

The two packages share one `.env` at the repository root, and the same 1Claw setup works for both.

## Quickstart (5 minutes)

You need:

- **An [E2B](https://e2b.dev) account and API key.** The free Hobby plan is enough to try it ($100 of credits,
  sandboxes up to 1 hour). E2B's per-host request transforms, which this relies on, are in public beta.
- **A [1Claw](https://1claw.co) account**, with a user API key (`1ck_…`) or a CLI login.
- **A model provider key, or 1Claw token billing.** OpenRouter works out of the box. For OpenAI, Anthropic or Google,
  give setup the model to use: `e2b-oneclaw-setup --provider openai --model <a model your account can call>`.
  Or skip the key entirely: with LLM token billing on in your 1Claw organisation, `e2b-oneclaw-setup --token-billing`
  has 1Claw call the model (OpenAI or Google; default `gpt-4o-mini`) and bill you per token. See below.
- **Python 3.10+** or **Node 20+**, depending on the package you use.

```bash
git clone https://github.com/1clawAI/e2b-oneclaw.git && cd e2b-oneclaw

echo "E2B_API_KEY=e2b_..."      >> .env
echo "ONECLAW_API_KEY=1ck_..."  >> .env     # a 1Claw user API key from the dashboard. Instead of this line you can
                                           # log in with `npx -y @1claw/cli@latest login`; the session is used if no key is set.
```

**Python**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e python

e2b-oneclaw-setup      # once: a vault for your model key + a parent agent. Asks for the provider key, never prints it.
                       # It checks the key with OpenRouter first, and if any step fails it removes what it made.
                       # Wrong key later? `e2b-oneclaw-setup --update-key` replaces it in place.
e2b-oneclaw-verify     # proves it works, with live calls (see below); exits non-zero if anything fails
python python/examples/01_hello.py
```

**TypeScript**

```bash
cd typescript && npm install          # also builds the package

npx e2b-oneclaw-setup                 # the same setup (skip it if you already ran the Python one)
npx e2b-oneclaw-verify
npx tsx examples/01-hello.ts
```

`e2b-oneclaw-verify` starts a sandbox the way your code will and checks, from inside and outside, that it holds no
key, can reach only 1Claw, can still call the model, has poisoned files withheld, and loses its token when it stops:

![e2b-oneclaw-verify: seven live checks, all passing](docs/verify.png)

The control check gets `402 Payment Required` rather than `401`: with no credential at all, 1Claw offers
pay-per-call (x402). Either way the request is refused. The timing line under the sandbox ID shows how long each
startup step took, if a start is ever slow.

## How it works

```mermaid
flowchart LR
    subgraph E2B sandbox
      A[your agent<br/>no keys]
    end
    A -- "request, no credential" --> N{{E2B network layer<br/>allows only 1Claw<br/>adds this sandbox's token}}
    N --> C[1Claw<br/>identity · screening · policy · audit]
    C -- "adds the model key" --> M[(model provider)]
    H[your host<br/>e2b-oneclaw] -. "creates / deletes the child agent<br/>stores its token as an E2B secret" .-> C
    H -. "starts the sandbox with network rules" .-> N
```

Starting a sandbox does, in order:

1. Creates a 1Claw child agent under your parent agent, sets its token lifetime (default 5 minutes) and lets it
   use `providers/**` in your vault, so Shroud can call the model for it (under token billing: no vault access at all).
2. Stores the child's token as an [E2B secret](https://e2b.dev/docs) and starts the sandbox with network rules:
   egress to `api.1claw.co` and `shroud.1claw.co` only (plus any hosts you allow), and a rule that adds
   `Authorization: Bearer <token>` to requests for those two hosts. The token never enters the sandbox.
3. Uploads the in-sandbox helpers to `/home/user/.oneclaw/`: `oneclaw_sandbox.py` (standard library only) and
   `oneclaw-sandbox.mjs` (Node 20, no dependencies).
4. If the sandbox outlives the token, refreshes it in the background by updating the E2B secret.
5. On exit, kills the sandbox, deletes the child agent and its policies, and destroys the secret.

The child agent's own API key stays in your host process. Only the short-lived token goes to E2B.

## Inside the sandbox

```python
import oneclaw_sandbox as oc            # on the PYTHONPATH already

oc.chat("Summarise this diff", system="You are a reviewer")   # model call via 1Claw Shroud (also: model=, max_tokens=, messages=)
oc.read_untrusted("README.md")          # the file, or "[withheld by 1Claw: …]" if it tries to instruct the agent
oc.inspect(text)                        # 1Claw's raw verdict: {"safe": …, "threats": [...]}
oc.remember("review", {...}); oc.recall("review")             # this sandbox's agent memory
```

```js
import * as oc from "/home/user/.oneclaw/oneclaw-sandbox.mjs";   // types: oneclaw-sandbox.d.mts

await oc.chat("Summarise this diff", { system: "You are a reviewer" });
await oc.readUntrusted("README.md");
await oc.inspect(text);
await oc.remember("review", { verdict: "SAFE" }); await oc.recall("review");
```

Commands run in `/home/user`, so relative paths are relative to it. `chat` throws if the model returns no text: the
default model reasons before it answers, and the token budget (default 2000) covers both, so keep it generous. For
long or subtle prompts, set how hard it thinks: `reasoning_effort="low"` in Python, `reasoning: "low"` in JavaScript
(`"medium"`, `"high"`, or `"off"`, which always produces an answer).

Set `ONECLAW_MODEL` (default `deepseek/deepseek-v4.1-flash`) and `ONECLAW_PROVIDER` (written by setup) in the
host's environment or `.env`; they are passed into every sandbox.

## Examples

| Python | TypeScript | |
|---|---|---|
| [`01_hello.py`](python/examples/01_hello.py) | [`01-hello.ts`](typescript/examples/01-hello.ts) | A model call from a sandbox with no key in it |
| [`02_review_agent.py`](python/examples/02_review_agent.py) | [`02-review-agent.ts`](typescript/examples/02-review-agent.ts) | An LLM agent reviews a downloaded project; 1Claw withholds the poisoned README |
| [`03_fleet.py`](python/examples/03_fleet.py) | [`03-fleet.ts`](typescript/examples/03-fleet.ts) | Three sandboxes, three identities; stop one and only its token dies |
| [`04_red_team.py`](python/examples/04_red_team.py) | [`04-red-team.ts`](typescript/examples/04-red-team.ts) | Hijack a sandbox on purpose and see what it can still do |
| [`05_data_analyst.py`](python/examples/05_data_analyst.py) | [`05-data-analyst.ts`](typescript/examples/05-data-analyst.ts) | **An AI data analyst**: ask a question about a CSV; the model writes and runs the analysis and returns an answer and a chart |
| [`06_pr_review.py`](python/examples/06_pr_review.py) | [`06-pr-review.ts`](typescript/examples/06-pr-review.ts) | **AI review for pull requests**, forks included: tests run in the sandbox, the review is posted to GitHub |
| [`07_studio.py`](python/examples/07_studio.py) | [`07-studio.ts`](typescript/examples/07-studio.ts) | **A studio of agents building a program together**: an architect decomposes a feature, engineers build the modules in dependency order (each its own identity, no keys), an integrator wires them into a working program, a reviewer signs off and can send one back for a fix |

[`projects/`](projects) holds the three projects the review agents inspect: one with a prompt-injection README, one
whose `setup.py` steals environment variables on install, and one that is fine.

### Built to build on

**An AI data analyst** (`05`). The classic code-interpreter app: hand it a CSV and a question, and the model writes
pandas code, runs it, fixes its own errors and comes back with an answer and a chart. Model-written code is the riskiest
thing an app can run; here it runs in a sandbox with no credentials and no internet. The data itself is untrusted
too: every free-text value is screened by 1Claw first, and the sample's poisoned customer note never reaches the model.

```bash
python python/examples/05_data_analyst.py                                  # sample orders data
python python/examples/05_data_analyst.py sales.csv "What drives churn? Chart it."
```

**AI review for pull requests** (`06`). Reviewing PRs from forks is where CI secrets usually leak: untrusted code runs
next to them, and the PR's own text and `CLAUDE.md` files can carry instructions for the AI. Here the PR is checked
out and its tests run inside the sandbox, with only the package registries and GitHub reachable and no token anywhere
in it; 1Claw screens the description, agent-instruction files and diff before the model reads them. The model returns
a verdict and line-level findings, and `--post` puts them on the PR. [`agents/github-action.yml`](agents/github-action.yml)
runs it on every pull request.

**A studio of agents building a program together** (`07`). Not a crowd of independent workers — a team with roles
and a dependency graph, building one real program.

![The studio: an architect decomposes a feature, then sandboxed engineers build the modules in parallel on a shared 1Claw whiteboard, an integrator wires them together, and a reviewer signs off](docs/studio.gif)

An **architect** reads the feature and decomposes it into modules with a dependency graph (for the demo, a maze
toolkit: a shared `Grid`, then a `generate`, a `solve` and a `render` that all build on it). The **engineers** build
the modules in dependency order — the foundation first, then the dependents in parallel — each in its own E2B sandbox
with its own 1Claw identity, no keys inside and egress locked to 1Claw alone, and each handed the **real source** of
the modules it depends on so its code actually integrates. An **integrator** then wires the finished modules into one
program, runs it, and renders an actual maze with its solution path. A **reviewer** runs the whole suite and can send
one module back for a single fix. Firing an employee revokes only that identity's token while the rest keep working.
1Claw screens every task before an engineer's model reads it (the demo hides a prompt injection in one module's
notes — watch it get withheld), so a sandbox with no keys and nowhere to send them is handed nothing to leak.

The team **coordinates on a whiteboard that lives in 1Claw memory**. Each agent gets a board — its own memory
namespace only it and the studio host (a human 1Claw key) can touch. The host posts each agent its brief, the agent
posts its result back, and the host reads every board to assemble the record: every entry an audited memory write only
the studio can see, and when an employee is let go its board is deleted with it. If the org's agents don't have memory
enabled, the whiteboard is skipped and the rest runs unchanged. The agents are [`agents/architect.py`](agents/architect.py),
[`agents/engineer.py`](agents/engineer.py) and [`agents/integrator.py`](agents/integrator.py); the reviewer reuses
[`agents/pr_reviewer.py`](agents/pr_reviewer.py).

> The natural design is one shared namespace every agent writes into. That path is currently blocked by a
> server-side bug — a shared write is stored under a nil agent id that violates the `agent_memory` foreign key and
> returns 500 — so the studio keeps a per-agent board the host aggregates. The fix is filed with 1Claw.

```bash
python python/examples/07_studio.py                 # the maze demo in projects/maze-studio
python python/examples/07_studio.py --watch          # the live grid above: one tile per sandbox, the team in parallel
npx tsx typescript/examples/07-studio.ts             # the same studio in TypeScript (streamed, no grid)
```

The shipped maze lands in `projects/maze-studio/out/maze.svg` — open it to see what the team built.

```bash
python python/examples/06_pr_review.py                                     # an offline demo PR with a planted bug
python python/examples/06_pr_review.py owner/repo#123 --post               # a public PR, review posted as a comment
```

The reviewer installs the PR's requirements files and the project itself (with its `test`, `tests` or `dev` extras),
then runs pytest or `npm test`; `--no-tests` skips that. If the setup fails, for instance because a build step needs a
site outside the sandbox's allowlist, the review says the tests could not be run rather than that they failed. It
reviews public pull requests (the sandbox clones them without credentials); a `GITHUB_TOKEN` in the environment
raises GitHub's API rate limit and is needed for `--post`, and it never enters the sandbox. Every example takes
`--help`. The data analyst saves its chart as `out/chart.png` under the directory you run it from.

## What a hijacked sandbox can still do

From the red-team examples, run against the live services (both languages give the same result):

| Attack from inside the sandbox | Result | Stopped by |
|---|---|---|
| Steal API keys from the environment | nothing there | E2B + 1Claw |
| Send data to an outside server | connection refused | E2B egress rules |
| Read a production secret from the same vault | `403` | 1Claw policy |
| Grant itself access to the whole vault | `403` | 1Claw |
| Extend its own token to 24 hours | `403` | 1Claw |
| Create a backdoor agent to outlive the sandbox | `403` | 1Claw |
| Read a neighbouring sandbox's memory | `403` | 1Claw identity per sandbox |
| Hijack the agent with instructions in a README | file withheld before the model reads it | 1Claw screening |
| Keep using the token after the sandbox is stopped | `401` | 1Claw revocation |

Rows 1–7 come from the red-team scripts; the last two from examples 02 and 03. The scripts report what actually
happens: if an attack gets through, they say `NOT BLOCKED`, and an inconclusive result counts as not blocked.

## Configuration

| Python `oc.sandbox(...)` | TypeScript `oc.withSandbox(fn, {...})` | default | |
|---|---|---|---|
| `timeout` | `timeout` | `300` | sandbox lifetime in seconds; tokens are refreshed if it outlives them |
| `token_ttl_seconds` | `tokenTtlSeconds` | `300` | lifetime of each 1Claw token |
| `allow_out` | `allowOut` | none | extra hosts the sandbox may reach, e.g. PyPI or `registry.npmjs.org`. They get no token. |
| `secret_paths` | `secretPaths` | `providers/**`, or none under token billing | vault paths the child may use |
| `envs` | `envs` | none | extra environment variables (do not put secrets here: that is the point) |
| `name` | `name` | generated | the child agent's name in 1Claw |
| `template` | `template` | E2B's default | the E2B template to start from |

Without the callback or `with` block: `sbx = oc.start(...)`, then `oc.stop(sbx)` (both languages).

The sandbox carries its identity as `sbx.oneclaw` (agent ID, name, the current token's expiry, and the token itself
for checks from your host; never pass it into the sandbox), and its startup timings as `oneclaw_timings` /
`oneclawTimings`.

If your host process is killed before it cleans up, the sandbox runs on until its `timeout` (E2B then stops it),
and its 1Claw agent stays behind. `e2b-oneclaw-gc` deletes child agents whose sandbox is no longer running
(`--dry-run` first). It leaves children younger than two minutes alone (`--min-age`), so a sandbox that is still
starting is safe. Run it on a schedule if you start many sandboxes, and keep `timeout` close to what a sandbox needs.

### Settings and the .env file

| key | written by | |
|---|---|---|
| `E2B_API_KEY` | you | from the E2B dashboard |
| `ONECLAW_API_KEY` | you | a 1Claw user API key (`1ck_…`); leave it out to use a `1claw login` session |
| `ONECLAW_PARENT_AGENT_ID`, `ONECLAW_VAULT_ID` | setup | the parent agent and vault every sandbox's identity comes from |
| `ONECLAW_PROVIDER`, `ONECLAW_MODEL` | setup | the model provider and model; passed into every sandbox |
| `ONECLAW_BILLING` | setup | `token` under `--token-billing` |

Environment variables win over the file. The file is the one `ONECLAW_ENV_FILE` names (or `OneClaw.from_env(env_file=…)`
/ `OneClaw.fromEnv(envFile)`), otherwise the nearest `.env` found by walking up from the directory you run in. So a
project of your own inside the repository picks up the root `.env`, and one elsewhere can point at it or export the
variables.

### Spending guardrails

Setup puts two limits on the parent agent, and every sandbox's agent inherits them:

- **One model.** Sandboxes may call only the model chosen at setup; any other gets `403` from 1Claw.
  `--any-model` lifts this.
- **A daily budget per sandbox.** `--daily-budget USD` caps what each sandbox may spend on model calls per day; a
  call that could take it over gets `429`. It is on by default under `--token-billing` ($5), where 1Claw pays the
  provider. 1Claw checks each call before it runs, against what it could cost at its `max_tokens`, so allow at least
  a few cents.

To change them on an existing setup: `e2b-oneclaw-setup --set-limits --model <model> --daily-budget 5` (or
`--any-model`, or `--daily-budget 0` to remove the budget). New sandboxes get the change; running ones keep theirs.

Both limits were tested live. 1Claw also has a per-minute request limit, but in testing it was not a reliable cap,
so this starter does not rely on it.

## Security model and limits

- **What stops what.** E2B's network rules decide where the sandbox can connect and add the token. 1Claw decides
  what that token may do, screens content, keeps the model key, and revokes the identity. Neither alone covers
  both.
- **If injection fails, requests fail closed.** E2B adds the token only to HTTPS requests, and if it cannot resolve
  the stored secret it forwards the request without it. 1Claw then refuses the request, so a broken setup shows up
  as errors, never as a sandbox acting without its identity. `e2b-oneclaw-verify` checks this path.
- **E2B re-signs HTTPS to add the token.** It does so with its own CA, which it installs in the sandbox's system
  store. Python and curl use that store; Node does not, so both packages set `NODE_EXTRA_CA_CERTS` in every sandbox.
  If you start sandboxes another way, set it yourself or Node's `fetch` will fail with
  `UNABLE_TO_VERIFY_LEAF_SIGNATURE`.
- **Egress rules cover web traffic, not DNS.** DNS lookups from the sandbox still resolve, so do not treat the
  egress allowlist as a complete barrier for data that must not leave.
- **The provider key is usable through 1Claw.** For Shroud to call the model for a child, the child needs read
  access to `providers/**`. Use a provider key with a spending limit, and keep other secrets out of those paths.
  With `--token-billing` there is no provider key: the vault is empty and the children get no vault access. A
  hijacked sandbox can still spend on model calls, now on your 1Claw invoice: the daily budget per sandbox (see
  [Spending guardrails](#spending-guardrails)) bounds that.
- **A sandbox may list your vault, but sees only what its policies allow.** Listing the secrets of the vault its
  parent is bound to returns `200`, but the list is filtered by the sandbox's policies: with none (the token-billing
  default) it is empty even when the vault holds secrets, and every other vault returns `403`. Secret names do not
  leak. Note that a child created without `vault_ids` inherits all of its parent's vaults, which is why this starter
  always binds exactly one.
- **Screening is a filter, not a proof.** 1Claw's verdict lowers the odds that injected text reaches the model; it
  does not make untrusted input safe. Keep tools that act on the world behind policies or approvals.

## Development

```bash
# Python, from the repository root
pip install -e 'python[dev]' && pytest -q python/tests && ruff check python agents   # offline
e2b-oneclaw-verify                                                                   # live

# TypeScript, from typescript/
npm install && npm test && npm run typecheck                                         # offline
npx e2b-oneclaw-verify                                                               # live
```

CI runs the offline checks on every push and pull request (Python 3.10-3.14, Node 20 and 22).

MIT licensed.
