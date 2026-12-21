import type { PoolClient, QueryResult, QueryResultRow } from "pg";

async function withTransaction<T>(work: (client: PoolClient) => Promise<T>): Promise<T> {
  const { tx } = await import("./db.ts");
  return tx(work);
}

async function dbQuery<R extends QueryResultRow = QueryResultRow>(
  text: string,
  values?: readonly unknown[],
): Promise<QueryResult<R>> {
  const { query } = await import("./db.ts");
  return query<R>(text, values);
}

export type UpstreamTelemetry = {
  upstream: string;
  state: "up" | "down";
  count: number;
  last_ok_at: string | null;
  last_fail_at: string | null;
};

export type TelemetrySnapshot = {
  pending: number;
  upstreams: UpstreamTelemetry[];
};

export type GpuUpstream = {
  upstream: string;
  count: number;
  last_ok_at: string | null;
  last_fail_at: string | null;
};

type AggregatedUpstream = {
  upstream: string;
  count: number;
  lastOk: number | null;
  lastFail: number | null;
};

export function splitUpstreamAddresses(value: string | null): string[] {
  if (!value) return [];
  return value.split(",").map((address) => address.trim()).filter(Boolean);
}

/** Count each actual mock upstream attempt; NGINX lists failover addresses in order. */
export async function recordMockResponse(
  xUpstream: string | null,
  responseSucceeded: boolean,
  expectedEpoch: number,
): Promise<boolean> {
  const addresses = splitUpstreamAddresses(xUpstream);
  if (addresses.length === 0) return false;
  return withTransaction(async (client) => {
    // Serialize with reset/pause so a response from an old epoch cannot recreate
    // telemetry after resetAll() cleared it.
    const state = await client.query<{ epoch: number }>(
      `SELECT epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE`,
    );
    if (state.rows[0]?.epoch !== expectedEpoch) return false;

    for (let index = 0; index < addresses.length; index += 1) {
      const succeeded = responseSucceeded && index === addresses.length - 1;
      await client.query(
        `INSERT INTO upstream_stats (upstream, answers, last_answer_at, last_failed)
         VALUES ($1, 1, now(), $2)
         ON CONFLICT (upstream) DO UPDATE SET
           answers = upstream_stats.answers + 1,
           last_answer_at = now(),
           last_failed = EXCLUDED.last_failed`,
        [addresses[index], !succeeded],
      );
    }
    return true;
  });
}

function epoch(value: string | null): number | null {
  if (value === null) return null;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? timestamp : null;
}

function keyByPort(upstream: string): string {
  const match = /:(\d+)(?:\s|$)/.exec(upstream.trim());
  return match ? match[1] : upstream.trim();
}

export function mergeByPort(rows: GpuUpstream[], now: number): UpstreamTelemetry[] {
  const groups = new Map<string, AggregatedUpstream>();
  for (const row of rows) {
    if (typeof row.upstream !== "string" || !row.upstream.trim()) continue;
    const key = keyByPort(row.upstream);
    const existing = groups.get(key);
    const lastOk = epoch(row.last_ok_at);
    const lastFail = epoch(row.last_fail_at);
    if (!existing) {
      groups.set(key, {
        upstream: row.upstream.trim(),
        count: Number.isFinite(row.count) ? Math.max(0, row.count) : 0,
        lastOk,
        lastFail,
      });
      continue;
    }
    existing.count += Number.isFinite(row.count) ? Math.max(0, row.count) : 0;
    if (lastOk !== null && (existing.lastOk === null || lastOk > existing.lastOk)) existing.lastOk = lastOk;
    if (lastFail !== null && (existing.lastFail === null || lastFail > existing.lastFail)) existing.lastFail = lastFail;
  }

  const latestOverall = Math.max(
    0,
    ...[...groups.values()].flatMap((row) => [row.lastOk ?? 0, row.lastFail ?? 0]),
  );
  return [...groups.values()].map((row) => {
    const lastAnswer = Math.max(row.lastOk ?? 0, row.lastFail ?? 0) || null;
    const latestFailed = row.lastFail !== null && (row.lastOk === null || row.lastFail >= row.lastOk);
    const staleWhileOtherIsActive =
      latestOverall > 0 && now - latestOverall <= 30_000 &&
      (lastAnswer === null || now - lastAnswer > 30_000);
    return {
      upstream: row.upstream,
      count: row.count,
      state: latestFailed || staleWhileOtherIsActive ? "down" : "up",
      last_ok_at: row.lastOk === null ? null : new Date(row.lastOk).toISOString(),
      last_fail_at: row.lastFail === null ? null : new Date(row.lastFail).toISOString(),
    };
  });
}

async function mockUpstreams(now: number): Promise<UpstreamTelemetry[]> {
  const result = await dbQuery<{
    upstream: string;
    answers: number;
    last_answer_at: Date | string | null;
    last_failed: boolean;
  }>(
    `SELECT upstream, answers, last_answer_at, last_failed
       FROM upstream_stats ORDER BY upstream`,
  );
  const rows = result.rows.map((row) => {
    const lastAnswer = row.last_answer_at === null ? null : new Date(row.last_answer_at).toISOString();
    return {
      upstream: row.upstream,
      count: Number(row.answers),
      last_ok_at: row.last_failed ? null : lastAnswer,
      last_fail_at: row.last_failed ? lastAnswer : null,
    };
  });
  return mergeByPort(rows, now);
}

async function gpuUpstreams(now: number): Promise<UpstreamTelemetry[]> {
  const url = process.env.TELEMETRY_URL?.trim();
  if (!url) return [];
  const response = await fetch(url, { signal: AbortSignal.timeout(5_000) });
  if (!response.ok) throw new Error(`Telemetry endpoint returned HTTP ${response.status}.`);
  const payload: unknown = await response.json();
  if (payload === null || typeof payload !== "object" || !Array.isArray((payload as { upstreams?: unknown }).upstreams)) {
    throw new Error("Telemetry endpoint returned an invalid JSON shape.");
  }
  const rows: GpuUpstream[] = (payload as { upstreams: unknown[] }).upstreams.flatMap((entry) => {
    if (entry === null || typeof entry !== "object") return [];
    const row = entry as Partial<GpuUpstream>;
    if (typeof row.upstream !== "string" || typeof row.count !== "number") return [];
    return [{
      upstream: row.upstream,
      count: row.count,
      last_ok_at: typeof row.last_ok_at === "string" ? row.last_ok_at : null,
      last_fail_at: typeof row.last_fail_at === "string" ? row.last_fail_at : null,
    }];
  });
  return mergeByPort(rows, now);
}

/** Return normal-work backlog and per-port health/counts for the telemetry page. */
export async function getTelemetry(): Promise<TelemetrySnapshot> {
  const now = Date.now();
  const [pendingResult, upstreams] = await Promise.all([
    dbQuery<{ pending: number }>(
      `SELECT count(*)::int AS pending FROM items
        WHERE NOT urgent AND status IN ('QUEUED', 'PROCESSING')`,
    ),
    (process.env.AI_MODE ?? "mock") === "gpu" ? gpuUpstreams(now) : mockUpstreams(now),
  ]);
  return { pending: Number(pendingResult.rows[0]?.pending ?? 0), upstreams };
}
