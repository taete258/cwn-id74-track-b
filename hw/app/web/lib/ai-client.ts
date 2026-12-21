import { readFile } from "node:fs/promises";
import { confPctFromLogprobs, parseModelAnswer, type LogprobToken } from "./rules.ts";
import { recordMockResponse } from "./telemetry.ts";

export type ModelAnswer = { label: string; conf_pct: number };
export type ModelRaw = { text: string; logprobs: unknown };

export type AiAttemptResult =
  | {
      ok: true;
      raw: ModelRaw;
      answer: ModelAnswer;
      x_upstream: string | null;
      x_request_id: string | null;
    }
  | {
      ok: false;
      error: string;
      raw?: ModelRaw;
      x_upstream: string | null;
      x_request_id: string | null;
    };

const globalForPrompt = globalThis as typeof globalThis & {
  vocSystemPrompt?: Promise<string>;
};

/** Read the shared prompt once for this Node process. */
function getSystemPrompt(): Promise<string> {
  if (!globalForPrompt.vocSystemPrompt) {
    const file = process.env.SYSTEM_PROMPT_FILE?.trim();
    if (!file) {
      globalForPrompt.vocSystemPrompt = Promise.reject(
        new Error("SYSTEM_PROMPT_FILE is required."),
      );
    } else {
      globalForPrompt.vocSystemPrompt = readFile(file, "utf8").then((prompt) => {
        if (!prompt.trim()) throw new Error("SYSTEM_PROMPT_FILE is empty.");
        return prompt;
      });
    }
  }
  return globalForPrompt.vocSystemPrompt;
}

function getHeader(response: Response, name: string): string | null {
  return response.headers.get(name);
}

function errorText(error: unknown): string {
  if (error instanceof Error) return error.message.slice(0, 2_000);
  return String(error).slice(0, 2_000);
}

function isLogprobTokenList(value: unknown): value is LogprobToken[] {
  return Array.isArray(value) && value.every((entry) =>
    entry !== null && typeof entry === "object" &&
    typeof (entry as { token?: unknown }).token === "string" &&
    typeof (entry as { logprob?: unknown }).logprob === "number" &&
    Number.isFinite((entry as { logprob: number }).logprob),
  );
}

/** Send one non-streaming vLLM request. Retry policy and durable attempts live in dispatcher.ts. */
export async function callAi(text: string, attempt: number, epoch: number): Promise<AiAttemptResult> {
  let x_upstream: string | null = null;
  let x_request_id: string | null = null;
  try {
    const baseUrl = (process.env.AI_BASE_URL ?? "http://nginx:8080").replace(/\/+$/, "");
    const response = await fetch(`${baseUrl}/v1/chat/completions`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        authorization: `Bearer ${process.env.AI_API_KEY ?? ""}`,
        "x-attempt": String(attempt),
      },
      body: JSON.stringify({
        model: process.env.AI_MODEL ?? "voc",
        messages: [
          { role: "system", content: await getSystemPrompt() },
          { role: "user", content: text },
        ],
        temperature: 0,
        max_tokens: 16,
        logprobs: true,
        top_logprobs: 1,
      }),
      signal: AbortSignal.timeout(60_000),
    });
    x_upstream = getHeader(response, "x-upstream");
    x_request_id = getHeader(response, "x-request-id");

    if ((process.env.AI_MODE ?? "mock") === "mock") {
      try {
        await recordMockResponse(x_upstream, response.status === 200, epoch);
      } catch (telemetryError) {
        // Telemetry storage trouble must not turn a successful model response into a retry.
        console.error("Could not update mock upstream telemetry:", telemetryError);
      }
    }

    if (response.status !== 200) {
      const detail = (await response.text()).slice(0, 1_000);
      return {
        ok: false,
        error: `HTTP ${response.status}${detail ? `: ${detail}` : ""}`,
        x_upstream,
        x_request_id,
      };
    }

    const payload: unknown = await response.json();
    const choice =
      payload !== null && typeof payload === "object" &&
      Array.isArray((payload as { choices?: unknown }).choices)
        ? (payload as { choices: unknown[] }).choices[0]
        : undefined;
    const message =
      choice !== null && typeof choice === "object"
        ? (choice as { message?: unknown }).message
        : undefined;
    const content =
      message !== null && typeof message === "object"
        ? (message as { content?: unknown }).content
        : undefined;
    const logprobEnvelope =
      choice !== null && typeof choice === "object"
        ? (choice as { logprobs?: unknown }).logprobs
        : undefined;
    const logprobs =
      logprobEnvelope !== null && typeof logprobEnvelope === "object"
        ? (logprobEnvelope as { content?: unknown }).content
        : null;

    if (typeof content !== "string") {
      return {
        ok: false,
        error: "Model response did not contain text content.",
        x_upstream,
        x_request_id,
      };
    }

    const raw: ModelRaw = { text: content, logprobs };
    const label = parseModelAnswer(content);
    if (label === null) {
      return { ok: false, error: "Model response was not valid answer JSON.", raw, x_upstream, x_request_id };
    }
    if (!isLogprobTokenList(logprobs)) {
      return { ok: false, error: "Model response did not contain usable logprobs.", raw, x_upstream, x_request_id };
    }
    const conf_pct = confPctFromLogprobs(content, logprobs);
    if (conf_pct === null) {
      return { ok: false, error: "Could not calculate confidence from model logprobs.", raw, x_upstream, x_request_id };
    }

    return { ok: true, raw, answer: { label, conf_pct }, x_upstream, x_request_id };
  } catch (error) {
    return { ok: false, error: errorText(error), x_upstream, x_request_id };
  }
}
