/** Types for oneclaw-sandbox.mjs, the in-sandbox helper (uploaded to /home/user/.oneclaw/). */
export declare const API: string;
export declare const SHROUD: string;
export declare const AGENT_ID: string;
export declare const MODEL: string;
export declare const PROVIDER: string;

export declare class OneClawError extends Error {
  constructor(status: number, detail: string);
  readonly status: number;
  readonly detail: string;
}

export interface Threat { type?: string; pattern?: string; severity?: string; [k: string]: unknown }
export interface Verdict { safe: boolean; threats?: Threat[]; [k: string]: unknown }
export interface ChatMessage { role: "system" | "user" | "assistant"; content: string }

export declare function request<T = any>(method: string, url: string, body?: unknown, headers?: Record<string, string>, timeoutMs?: number): Promise<T>;
/** One model call through 1Claw Shroud. Throws on an empty reply. */
export declare function chat(prompt?: string | null, opts?: { messages?: ChatMessage[]; system?: string; model?: string; maxTokens?: number; provider?: string; timeoutMs?: number; reasoning?: "low" | "medium" | "high" | "off" }): Promise<string>;
/** 1Claw's verdict on untrusted text. */
export declare function inspect(text: string, context?: string): Promise<Verdict>;
/** The threats in a verdict that try to instruct the agent. */
export declare function steering(verdict: Verdict): Threat[];
/** The file, or "[withheld by 1Claw: …]" if it tries to instruct the agent. Fails closed. */
export declare function readUntrusted(path: string, limit?: number): Promise<string>;
export declare function remember(key: string, value: unknown): Promise<void>;
export declare function recall<T = unknown>(key: string): Promise<T | null>;
