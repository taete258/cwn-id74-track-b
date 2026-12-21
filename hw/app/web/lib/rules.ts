export type AiMode = 'mock' | 'gpu';
export type Label = 'pos' | 'neu' | 'neg' | 'q' | (string & {});
export type Status = 'INVALID' | 'ALERT' | 'WARN' | 'OK';

export type ParseBatchResult =
  | { ok: true; items: string[] }
  | { ok: false; reason: string };

export type AdmissionResult = { accepted: true; retryAfter: null } | { accepted: false; retryAfter: number };

export const MAX_ATTEMPTS = 3;
export const CSV_COLUMNS = ['date', 'unit', 'total', 'ok', 'warn', 'alert', 'invalid', 'error', 'ok_rate'] as const;

const LABELS = new Set(['pos', 'neu', 'neg', 'q']);

/** Split a pasted batch. Blank lines, including a final empty line, reject the entire batch. */
export function parseBatch(text: string): ParseBatchResult {
  const items = text.split('\n').map((line) => line.replace(/\r/g, ''));
  if (items.some((line) => line.trim().length === 0)) {
    return { ok: false, reason: 'บรรทัดว่างไม่ได้รับอนุญาต' };
  }
  return { ok: true, items };
}

/** Return a rejection reason for G1–G3, or null when the batch is acceptable. */
export function validateBatch(n: number, urgent: boolean): string | null {
  if (!Number.isInteger(n) || n < 1 || n > 30) return 'ชุดต้องมี 1–30 รายการ';
  if (urgent && n > 5) return 'ชุดด่วนมีได้ไม่เกิน 5 รายการ';
  return null;
}

function mockBody(text: string, mode: AiMode): string {
  if (mode !== 'mock') return text;
  return text.replace(/^\[\[[^\]\r\n]+:\d+\]\] /, '');
}

/** Unicode code point count used by the input limit. */
export function bodyLength(text: string, mode: AiMode = 'gpu'): number {
  return [...mockBody(text, mode).trim()].length;
}

/** R4 length: trim whitespace and exclude the mock-only prefix. */
export function lengthL(text: string, mode: AiMode = 'gpu'): number {
  return bodyLength(text, mode);
}

export function evaluateStatus(
  answer: { label: string; conf_pct: number } | null,
  L: number,
): Status {
  if (!answer || !Number.isFinite(L)) return 'INVALID';
  const label = answer.label;
  const confidence = answer.conf_pct;
  const bugMode = process.env.BUG_MODE === '1';
  if (L < (bugMode ? 4 : 3) || !LABELS.has(label)) return 'INVALID';
  if (label === 'neg') return confidence >= (bugMode ? 81 : 80) ? 'ALERT' : 'WARN';
  if (label === 'q') return 'WARN';
  if (label === 'pos' || label === 'neu') return confidence < (bugMode ? 51 : 50) ? 'WARN' : 'OK';
  return 'INVALID';
}

export type LogprobToken = { token: string; logprob: number };

/** Calculate floor(exp(sum(label-token logprobs)) * 100) from OpenAI-style token entries. */
export function confPctFromLogprobs(content: string, tokens: LogprobToken[]): number | null {
  const match = /"label"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"/.exec(content);
  if (!match || !Array.isArray(tokens)) return null;
  const labelStart = match.index + match[0].lastIndexOf(match[1]);
  const labelEnd = labelStart + match[1].length;
  let offset = 0;
  let sum = 0;
  let found = false;

  for (const entry of tokens) {
    if (!entry || typeof entry.token !== 'string' || !Number.isFinite(entry.logprob)) return null;
    const start = offset;
    offset += entry.token.length;
    if (start < labelEnd && offset > labelStart) {
      sum += entry.logprob;
      found = true;
    }
  }

  if (!found || !Number.isFinite(sum)) return null;
  const percentage = Math.floor(Math.exp(sum) * 100);
  return Math.max(0, Math.min(100, percentage));
}

/** Parse model JSON and normalize its label; unknown string labels are kept for R4. */
export function parseModelAnswer(rawText: string): string | null {
  try {
    const parsed: unknown = JSON.parse(rawText);
    if (!parsed || typeof parsed !== 'object' || !('label' in parsed)) return null;
    const label = (parsed as { label?: unknown }).label;
    return typeof label === 'string' ? label.trim().toLowerCase() : null;
  } catch {
    return null;
  }
}

/** Apply G6. retryAfter is present only when the normal-work queue rejects the batch. */
export function admission(pending: number, n: number, urgent: boolean): AdmissionResult {
  if (urgent || pending + n <= 200) return { accepted: true, retryAfter: null };
  const retryAfter = Math.max(60, Math.ceil((pending + n - 200) / 8) * 60);
  return { accepted: false, retryAfter };
}

/** G4 queue class to pick next; null means both queues are empty. */
export function pickUrgent(
  urgentWaiting: boolean,
  normalWaiting: boolean,
  streak: number,
): 'urgent' | 'normal' | null {
  if (!urgentWaiting && !normalWaiting) return null;
  if (!urgentWaiting) return 'normal';
  if (!normalWaiting || streak < 4) return 'urgent';
  return 'normal';
}

export function validateReason(text: string): boolean {
  return [...text.trim()].length >= 10;
}

/** G9 rate in integer tenths of a percent, rounded half up. */
export function okRateTenths(ok: number, warn: number, alert: number): number | null {
  const total = ok + warn + alert;
  if (total <= 0) return null;
  return Math.floor((2000 * ok + total) / (2 * total));
}

export function formatRate(tenths: number | null): string {
  if (tenths === null) return 'NA';
  return `${Math.floor(tenths / 10)}.${tenths % 10}`;
}

export function isRed(tenths: number | null): boolean {
  return tenths !== null && tenths < 600;
}

export function canAccess(role: string, page: string): boolean {
  const path = page.split('?')[0].replace(/\/$/, '') || '/';
  if (role === 'staff') return path === '/submit' || path === '/results';
  if (role === 'reviewer') return path === '/results' || path === '/report';
  if (role === 'admin') return path === '/telemetry';
  return false;
}
