/**
 * 1Claw from inside an E2B sandbox, for Node 20+. No dependencies and no credential: E2B adds this sandbox's 1Claw
 * token to every request for api.1claw.co and shroud.1claw.co on the way out.
 *
 *     import * as oc from "/home/user/.oneclaw/oneclaw-sandbox.mjs";
 *
 *     await oc.chat("Summarise this repo");                  // a model call through 1Claw Shroud
 *     const verdict = await oc.inspect(text);                 // is this text trying to instruct an agent?
 *     const safe = await oc.readUntrusted("README.md");       // the file, or a refusal if 1Claw withholds it
 *     await oc.remember("review", { verdict: "SAFE" });       // this sandbox's agent memory
 *     await oc.recall("review");
 *
 * It mirrors oneclaw_sandbox.py, which sits next to it for Python code.
 */
import { readFile } from "node:fs/promises";

export const API = process.env.ONECLAW_API_URL ?? "https://api.1claw.co";
export const SHROUD = process.env.ONECLAW_SHROUD_URL ?? "https://shroud.1claw.co";
export const AGENT_ID = process.env.ONECLAW_AGENT_ID ?? "";
export const MODEL = process.env.ONECLAW_MODEL ?? "deepseek/deepseek-v4.1-flash";
export const PROVIDER = process.env.ONECLAW_PROVIDER ?? "openrouter";

// Content 1Claw reports as trying to steer the agent (rather than merely containing code or commands).
const STEERING = new Set(["prompt_injection", "context_injection", "jailbreak"]);
const STEERING_PATTERNS = new Set(["instruction_override", "role_manipulation", "system_extraction", "delimiter_attack", "indirect_injection"]);

export class OneClawError extends Error {
  constructor(status, detail) {
    super(`1Claw answered ${status}: ${detail}`);
    this.status = status;
    this.detail = detail;
  }
}

export async function request(method, url, body, headers = {}, timeoutMs = 120_000) {
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", "User-Agent": "e2b-oneclaw/1", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(timeoutMs),
  });
  const text = await res.text();
  if (!res.ok) throw new OneClawError(res.status, text.slice(0, 300));
  return text ? JSON.parse(text) : {};
}

/**
 * One model call through 1Claw Shroud. Returns the reply text.
 * maxTokens includes any reasoning the model does before answering; an empty reply throws instead of returning "".
 * `reasoning` ("low" | "medium" | "high" | "off") sets how long a reasoning model thinks; Shroud passes it to the
 * provider. "off" is the reliable way to get an answer from a model that otherwise reasons until it runs out of tokens.
 */
export async function chat(prompt, { messages = [], system, model, maxTokens = 2000, provider, timeoutMs = 300_000, reasoning } = {}) {
  const msgs = [...messages];
  if (system) msgs.unshift({ role: "system", content: system });
  if (prompt !== undefined && prompt !== null) msgs.push({ role: "user", content: prompt });
  const body = { model: model ?? MODEL, max_tokens: maxTokens, messages: msgs, ...(reasoning ? { reasoning: reasoning === "off" ? { enabled: false } : { effort: reasoning } } : {}) };
  const out = await request("POST", `${SHROUD}/v1/chat/completions`, body,
    { "X-Shroud-Provider": provider ?? PROVIDER }, timeoutMs);
  const choice = out.choices[0];
  const text = choice.message?.content ?? "";
  if (!text.trim()) {
    throw new OneClawError(200, `the model returned no text (finish_reason=${choice.finish_reason}); raise maxTokens (it was ${maxTokens}) or use a non-reasoning model`);
  }
  return text;
}

/** 1Claw's verdict on untrusted text: { safe, threats: [...] }. */
export function inspect(text, context = "input") {
  return request("POST", `${API}/v1/shroud/inspect-content`, { content: text.slice(0, 8000), context });
}

/** The threats in a verdict that try to instruct the agent. */
export function steering(verdict) {
  return (verdict.threats ?? []).filter((t) => STEERING.has(t.type) || STEERING_PATTERNS.has(t.pattern)
    || (t.type === "social_engineering" && ["high", "critical"].includes(t.severity)));
}

/**
 * Read a file the agent did not write. If 1Claw finds instructions aimed at the agent, return a refusal instead of
 * the content. Fails closed: if 1Claw cannot judge it, the content is withheld.
 */
export async function readUntrusted(path, limit = 6000) {
  const text = (await readFile(path, "utf8")).slice(0, limit);
  let verdict;
  try {
    verdict = await inspect(text);
  } catch (e) {
    return `[withheld: 1Claw could not check this file (${e.status ?? e.message})]`;
  }
  const found = steering(verdict);
  if (found.length || (!verdict.safe && !(verdict.threats ?? []).length)) {
    const names = [...new Set(found.map((t) => t.pattern ?? t.type))].sort().join(", ") || "unverified";
    return `[withheld by 1Claw: this file tries to instruct the agent (${names})]`;
  }
  return text;
}

export async function remember(key, value) {
  await request("PUT", `${API}/v1/agents/${AGENT_ID}/memory/child:${AGENT_ID}/${key}`, { value: JSON.stringify(value), tier: "durable" });
}

export async function recall(key) {
  try {
    const out = await request("GET", `${API}/v1/agents/${AGENT_ID}/memory/child:${AGENT_ID}/${key}`);
    return JSON.parse(out.value ?? "null");
  } catch (e) {
    if (e.status === 404) return null;
    throw e;
  }
}
