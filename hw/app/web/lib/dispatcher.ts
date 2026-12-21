import { evaluateStatus, lengthL, MAX_ATTEMPTS, pickUrgent } from "./rules.ts";
import type { AiAttemptResult, ModelRaw } from "./ai-client.ts";
import type { PoolClient } from "pg";

const RETRY_DELAY_MS = 250;
const IDLE_POLL_MS = 150;
const ERROR_POLL_MS = 500;

type QueueKind = "urgent" | "normal";
type DispatcherStateRow = {
  paused: boolean;
  urgent_streak: number;
  next_seq: number;
  epoch: number;
};

type ClaimedItem = {
  id: string;
  body: string;
  urgent: boolean;
  seq: number | null;
  epoch: number;
};

type Runtime = {
  startPromise: Promise<void>;
  stopping: boolean;
  workers: Promise<void>[];
};

const globalForDispatcher = globalThis as typeof globalThis & {
  vocDispatcherRuntime?: Runtime;
};

async function withTransaction<T>(work: (client: PoolClient) => Promise<T>): Promise<T> {
  const { tx } = await import("./db.ts");
  return tx(work);
}

/** Pure queue decision shared with non-database tests. */
export function selectQueueKind(
  urgentWaiting: boolean,
  normalWaiting: boolean,
  urgentStreak: number,
): QueueKind | null {
  return pickUrgent(urgentWaiting, normalWaiting, urgentStreak);
}

/** Attempts are persisted before sending, so attempt 3 is always the last possible request. */
export function canRetry(attempts: number): boolean {
  return attempts < MAX_ATTEMPTS;
}

function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function claimNextItem(): Promise<ClaimedItem | null> {
  return withTransaction(async (client) => {
    const stateResult = await client.query<DispatcherStateRow>(
      `SELECT paused, urgent_streak, next_seq, epoch
         FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    const state = stateResult.rows[0];
    if (!state || state.paused) return null;

    const waiting = await client.query<{ urgent_waiting: boolean; normal_waiting: boolean }>(
      `SELECT
         EXISTS (SELECT 1 FROM items WHERE status = 'QUEUED' AND urgent) AS urgent_waiting,
         EXISTS (SELECT 1 FROM items WHERE status = 'QUEUED' AND NOT urgent) AS normal_waiting`,
    );
    const kind = selectQueueKind(
      waiting.rows[0]?.urgent_waiting ?? false,
      waiting.rows[0]?.normal_waiting ?? false,
      state.urgent_streak,
    );
    if (!kind) return null;

    const urgent = kind === "urgent";
    const itemResult = await client.query<{
      id: string;
      body: string;
      urgent: boolean;
      seq: number | null;
    }>(
      `SELECT id, body, urgent, seq FROM items
        WHERE status = 'QUEUED' AND urgent = $1
        ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED`,
      [urgent],
    );
    const item = itemResult.rows[0];
    if (!item) return null;

    const seq = item.seq ?? state.next_seq;
    await client.query(
      `UPDATE items SET status = 'PROCESSING', seq = COALESCE(seq, $2)
        WHERE id = $1 AND status = 'QUEUED'`,
      [item.id, seq],
    );
    await client.query(
      `UPDATE dispatcher_state SET urgent_streak = $1, next_seq = $2 WHERE id = 1`,
      [urgent ? state.urgent_streak + 1 : 0, item.seq === null ? state.next_seq + 1 : state.next_seq],
    );
    return { ...item, seq, epoch: state.epoch };
  });
}

async function beginAttempt(item: ClaimedItem): Promise<number | null> {
  return withTransaction(async (client) => {
    const stateResult = await client.query<{ paused: boolean; epoch: number }>(
      `SELECT paused, epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    const state = stateResult.rows[0];
    if (!state || state.paused || state.epoch !== item.epoch) return null;

    const result = await client.query<{ attempts: number }>(
      `UPDATE items SET attempts = attempts + 1
        WHERE id = $1 AND status = 'PROCESSING'
        RETURNING attempts`,
      [item.id],
    );
    return result.rows[0]?.attempts ?? null;
  });
}

/** Return an interrupted claim to the queue unless its durable attempt budget is spent. */
async function releaseClaim(item: ClaimedItem, error?: string): Promise<void> {
  await withTransaction(async (client) => {
    const stateResult = await client.query<{ epoch: number }>(
      `SELECT epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    if (stateResult.rows[0]?.epoch !== item.epoch) return;
    await client.query(
      `UPDATE items SET
         status = CASE WHEN attempts < $2 THEN 'QUEUED' ELSE 'ERROR' END,
         last_error = CASE
           WHEN attempts < $2 THEN last_error
           ELSE COALESCE($3, 'Dispatcher stopped after the final attempt.')
         END,
         finished_at = CASE WHEN attempts < $2 THEN finished_at ELSE now() END
       WHERE id = $1 AND status = 'PROCESSING'`,
      [item.id, MAX_ATTEMPTS, error ?? null],
    );
  });
}

async function saveSuccess(item: ClaimedItem, result: Extract<AiAttemptResult, { ok: true }>): Promise<void> {
  const mode = (process.env.AI_MODE ?? "mock") === "mock" ? "mock" : "gpu";
  const status = evaluateStatus(result.answer, lengthL(item.body, mode));
  await withTransaction(async (client) => {
    const stateResult = await client.query<{ paused: boolean; epoch: number }>(
      `SELECT paused, epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    const state = stateResult.rows[0];
    if (!state || state.paused || state.epoch !== item.epoch) return;
    await client.query(
      `UPDATE items SET
         status = $2, original_status = $2, raw = $3::jsonb, answer = $4::jsonb,
         upstream = COALESCE($5, upstream), request_id = COALESCE($6, request_id),
         last_error = NULL, finished_at = now()
       WHERE id = $1 AND status = 'PROCESSING' AND original_status IS NULL`,
      [item.id, status, JSON.stringify(result.raw), JSON.stringify(result.answer), result.x_upstream, result.x_request_id],
    );
  });
}

async function saveFailure(
  item: ClaimedItem,
  error: string,
  raw: ModelRaw | null,
  xUpstream: string | null,
  xRequestId: string | null,
): Promise<void> {
  await withTransaction(async (client) => {
    const stateResult = await client.query<{ paused: boolean; epoch: number }>(
      `SELECT paused, epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    const state = stateResult.rows[0];
    if (!state || state.paused || state.epoch !== item.epoch) return;
    await client.query(
      `UPDATE items SET
         status = 'ERROR', raw = COALESCE($2::jsonb, raw), answer = NULL,
         upstream = COALESCE($3, upstream), request_id = COALESCE($4, request_id),
         last_error = $5, finished_at = now()
       WHERE id = $1 AND status = 'PROCESSING' AND original_status IS NULL`,
      [item.id, raw ? JSON.stringify(raw) : null, xUpstream, xRequestId, error.slice(0, 2_000)],
    );
  });
}

async function processClaim(item: ClaimedItem): Promise<void> {
  let latestRaw: ModelRaw | null = null;
  let latestUpstream: string | null = null;
  let latestRequestId: string | null = null;
  try {
    for (;;) {
      const attempt = await beginAttempt(item);
      if (attempt === null) {
        await releaseClaim(item);
        return;
      }

      const { callAi } = await import("./ai-client.ts");
      const result = await callAi(item.body, attempt, item.epoch);
      if (result.x_upstream !== null) latestUpstream = result.x_upstream;
      if (result.x_request_id !== null) latestRequestId = result.x_request_id;
      if (result.raw) latestRaw = result.raw;

      if (result.ok) {
        await saveSuccess(item, result);
        return;
      }

      if (!canRetry(attempt)) {
        await saveFailure(item, result.error, latestRaw, latestUpstream, latestRequestId);
        return;
      }
      await sleep(RETRY_DELAY_MS);
    }
  } catch (error) {
    await releaseClaim(item, error instanceof Error ? error.message : String(error));
    throw error;
  }
}

async function recoverProcessingItems(): Promise<void> {
  await withTransaction(async (client) => {
    await client.query(`SELECT id FROM dispatcher_state WHERE id = 1 FOR UPDATE`);
    await client.query(
      `UPDATE items SET
         status = CASE WHEN attempts < $1 THEN 'QUEUED' ELSE 'ERROR' END,
         last_error = CASE
           WHEN attempts < $1 THEN last_error
           ELSE COALESCE(last_error, 'Dispatcher restarted after the final attempt.')
         END,
         finished_at = CASE WHEN attempts < $1 THEN finished_at ELSE now() END
       WHERE status = 'PROCESSING'`,
      [MAX_ATTEMPTS],
    );
  });
}

async function workerLoop(runtime: Runtime): Promise<void> {
  while (!runtime.stopping) {
    try {
      const item = await claimNextItem();
      if (item) await processClaim(item);
      else await sleep(IDLE_POLL_MS);
    } catch (error) {
      console.error("Dispatcher worker recovered from an error:", error);
      await sleep(ERROR_POLL_MS);
    }
  }
}

/** Start one set of durable queue workers per Node process. */
export async function startDispatcher(): Promise<void> {
  const current = globalForDispatcher.vocDispatcherRuntime;
  if (current) return current.startPromise;

  const workerCount = Math.max(1, Math.min(32, Number.parseInt(process.env.DISPATCHER_WORKERS ?? "8", 10) || 8));
  const runtime: Runtime = { startPromise: Promise.resolve(), stopping: false, workers: [] };
  globalForDispatcher.vocDispatcherRuntime = runtime;
  runtime.startPromise = (async () => {
    await recoverProcessingItems();
    if (globalForDispatcher.vocDispatcherRuntime !== runtime || runtime.stopping) return;
    runtime.workers = Array.from({ length: workerCount }, () => workerLoop(runtime));
  })();
  try {
    await runtime.startPromise;
  } catch (error) {
    if (globalForDispatcher.vocDispatcherRuntime === runtime) {
      delete globalForDispatcher.vocDispatcherRuntime;
    }
    throw error;
  }
}

export async function setPaused(paused: boolean): Promise<void> {
  await withTransaction(async (client) => {
    const result = await client.query<{ paused: boolean }>(
      `SELECT paused FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    const current = result.rows[0];
    if (!current || current.paused === paused) return;

    if (paused) {
      // Fence in-flight work, then make interrupted claims resumable. Their
      // durable attempts remain consumed, so a crash or pause cannot allow a 4th try.
      await client.query(`UPDATE dispatcher_state SET paused = true, epoch = epoch + 1 WHERE id = 1`);
      await client.query(
        `UPDATE items SET
           status = CASE WHEN attempts < $1 THEN 'QUEUED' ELSE 'ERROR' END,
           last_error = CASE
             WHEN attempts < $1 THEN last_error
             ELSE COALESCE(last_error, 'Dispatcher paused after the final attempt.')
           END,
           finished_at = CASE WHEN attempts < $1 THEN finished_at ELSE now() END
         WHERE status = 'PROCESSING'`,
        [MAX_ATTEMPTS],
      );
    } else {
      await client.query(`UPDATE dispatcher_state SET paused = false WHERE id = 1`);
    }
  });
}

/** Clear queue/results/stats and fence off responses from work claimed before reset. */
export async function resetAll(): Promise<void> {
  await withTransaction(async (client) => {
    await client.query(`SELECT id FROM dispatcher_state WHERE id = 1 FOR UPDATE`);
    await client.query(`SET LOCAL voc.allow_reset = 'on'`);
    await client.query(`DELETE FROM items`);
    await client.query(`DELETE FROM batches`);
    await client.query(`DELETE FROM upstream_stats`);
    await client.query(
      `UPDATE dispatcher_state SET paused = false, urgent_streak = 0, next_seq = 1, epoch = epoch + 1 WHERE id = 1`,
    );
  });
}

export async function getTelemetry(): Promise<import("./telemetry.ts").TelemetrySnapshot> {
  const telemetry = await import("./telemetry.ts");
  return telemetry.getTelemetry();
}
