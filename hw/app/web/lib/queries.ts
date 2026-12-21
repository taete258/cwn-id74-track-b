import { readFile } from "node:fs/promises";
import path from "node:path";
import type { AuthUser } from "./auth.ts";
import { query } from "./db.ts";
import { CSV_COLUMNS, formatRate, isRed, okRateTenths } from "./rules.ts";

export type ResultOverride = {
  id: string;
  from_status: string;
  to_status: string;
  reason: string;
  username: string;
  created_at: string;
};

export type ResultItemRow = {
  id: string;
  batch_id: string;
  item_no: number;
  unit_code: string;
  unit_name: string;
  body: string;
  urgent: boolean;
  status: string;
  original_status: string | null;
  seq: number | null;
  attempts: number;
  answer: { label: string; conf_pct: number } | null;
  upstream: string | null;
  request_id: string | null;
  last_error: string | null;
  created_at: string;
  finished_at: string | null;
  overrides: ResultOverride[];
};

export type DailyReportRow = {
  unit: string;
  unit_name: string;
  total: number;
  ok: number;
  warn: number;
  alert: number;
  invalid: number;
  error: number;
  ok_rate: string;
  ok_rate_tenths: number | null;
  alert_flag: "red" | "none";
};

export type BuildStamp = {
  tag: string;
  mode: "mock" | "gpu";
  commit: string;
  utc_time: string;
  instance_id: string | null;
};

export function todayBangkokDate(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Bangkok",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function isValidDateString(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

export async function getResultsForUser(
  user: AuthUser,
  options: { filter?: "all" | "actionable" } = {},
): Promise<{ items: ResultItemRow[]; hasPending: boolean }> {
  if (user.role === "admin") {
    throw new Error("Admin cannot access customer messages.");
  }

  const filter = options.filter === "actionable" ? "actionable" : "all";
  const conditions: string[] = [];
  const params: unknown[] = [];

  if (user.role === "staff") {
    if (!user.unitCode) {
      return { items: [], hasPending: false };
    }
    params.push(user.unitCode);
    conditions.push(`b.unit_code = $${params.length}`);
  }

  if (filter === "actionable") {
    conditions.push(`i.status IN ('ALERT', 'WARN')`);
  }

  const whereClause = conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";
  const orderClause =
    filter === "actionable"
      ? `ORDER BY CASE WHEN i.status = 'ALERT' THEN 0 ELSE 1 END, i.id DESC`
      : `ORDER BY i.id DESC`;

  const result = await query<{
    id: string;
    batch_id: string;
    item_no: number;
    unit_code: string;
    unit_name: string;
    body: string;
    urgent: boolean;
    status: string;
    original_status: string | null;
    seq: number | null;
    attempts: number;
    answer: { label: string; conf_pct: number } | null;
    upstream: string | null;
    request_id: string | null;
    last_error: string | null;
    created_at: Date | string;
    finished_at: Date | string | null;
    overrides: ResultOverride[] | null;
  }>(
    `SELECT
       i.id::text AS id,
       i.batch_id::text AS batch_id,
       i.item_no,
       b.unit_code,
       u.name AS unit_name,
       i.body,
       i.urgent,
       i.status,
       i.original_status,
       i.seq,
       i.attempts,
       i.answer,
       i.upstream,
       i.request_id,
       i.last_error,
       i.created_at,
       i.finished_at,
       COALESCE(ov.history, '[]'::jsonb) AS overrides
     FROM items i
     JOIN batches b ON b.id = i.batch_id
     JOIN units u ON u.code = b.unit_code
     LEFT JOIN LATERAL (
       SELECT jsonb_agg(
         jsonb_build_object(
           'id', o.id::text,
           'from_status', o.from_status,
           'to_status', o.to_status,
           'reason', o.reason,
           'username', ou.username,
           'created_at', o.created_at
         ) ORDER BY o.created_at ASC, o.id ASC
       ) AS history
       FROM overrides o
       JOIN users ou ON ou.id = o.user_id
       WHERE o.item_id = i.id
     ) ov ON true
     ${whereClause}
     ${orderClause}`,
    params,
  );

  const pendingParams: unknown[] = [];
  let pendingWhere = `i.status IN ('QUEUED', 'PROCESSING')`;
  if (user.role === "staff" && user.unitCode) {
    pendingParams.push(user.unitCode);
    pendingWhere += ` AND b.unit_code = $1`;
  }
  const pendingResult = await query<{ has_pending: boolean }>(
    `SELECT EXISTS (
       SELECT 1 FROM items i
       JOIN batches b ON b.id = i.batch_id
       WHERE ${pendingWhere}
     ) AS has_pending`,
    pendingParams,
  );

  const items: ResultItemRow[] = result.rows.map((row) => ({
    id: String(row.id),
    batch_id: String(row.batch_id),
    item_no: Number(row.item_no),
    unit_code: row.unit_code,
    unit_name: row.unit_name,
    body: row.body,
    urgent: Boolean(row.urgent),
    status: row.status,
    original_status: row.original_status,
    seq: row.seq === null ? null : Number(row.seq),
    attempts: Number(row.attempts),
    answer: row.answer,
    upstream: row.upstream,
    request_id: row.request_id,
    last_error: row.last_error,
    created_at: new Date(row.created_at).toISOString(),
    finished_at: row.finished_at ? new Date(row.finished_at).toISOString() : null,
    overrides: Array.isArray(row.overrides) ? row.overrides : [],
  }));

  return {
    items,
    hasPending: Boolean(pendingResult.rows[0]?.has_pending),
  };
}

export async function getDailyReport(dateStr: string): Promise<DailyReportRow[]> {
  const result = await query<{
    unit: string;
    unit_name: string;
    total: number;
    ok: number;
    warn: number;
    alert: number;
    invalid: number;
    error: number;
  }>(
    `SELECT
       u.code AS unit,
       u.name AS unit_name,
       COUNT(i.id) FILTER (WHERE i.status NOT IN ('QUEUED', 'PROCESSING'))::int AS total,
       COUNT(i.id) FILTER (WHERE i.status = 'OK')::int AS ok,
       COUNT(i.id) FILTER (WHERE i.status = 'WARN')::int AS warn,
       COUNT(i.id) FILTER (WHERE i.status = 'ALERT')::int AS alert,
       COUNT(i.id) FILTER (WHERE i.status = 'INVALID')::int AS invalid,
       COUNT(i.id) FILTER (WHERE i.status = 'ERROR')::int AS error
     FROM units u
     LEFT JOIN batches b ON b.unit_code = u.code
     LEFT JOIN items i ON i.batch_id = b.id
       AND (i.created_at AT TIME ZONE 'Asia/Bangkok')::date = $1::date
     GROUP BY u.code, u.name
     ORDER BY u.code ASC`,
    [dateStr],
  );

  return result.rows.map((row) => {
    const ok = Number(row.ok);
    const warn = Number(row.warn);
    const alert = Number(row.alert);
    const tenths = okRateTenths(ok, warn, alert);
    return {
      unit: row.unit,
      unit_name: row.unit_name,
      total: Number(row.total),
      ok,
      warn,
      alert,
      invalid: Number(row.invalid),
      error: Number(row.error),
      ok_rate: formatRate(tenths),
      ok_rate_tenths: tenths,
      alert_flag: isRed(tenths) ? "red" : "none",
    };
  });
}

export function formatReportCsv(dateStr: string, rows: DailyReportRow[]): string {
  const header = CSV_COLUMNS.join(",");
  const lines = rows.map((row) =>
    [
      dateStr,
      row.unit,
      row.total,
      row.ok,
      row.warn,
      row.alert,
      row.invalid,
      row.error,
      row.ok_rate,
    ].join(","),
  );
  return `${[header, ...lines].join("\n")}\n`;
}

async function resolveShortCommit(): Promise<string> {
  const envCommit = process.env.GIT_COMMIT?.trim();
  if (envCommit) return envCommit.slice(0, 7);

  const candidates = ["/repo-git", path.resolve(process.cwd(), "../../.git"), path.resolve(process.cwd(), "../.git")];
  for (const gitDir of candidates) {
    try {
      const head = (await readFile(path.join(gitDir, "HEAD"), "utf8")).trim();
      if (head.startsWith("ref:")) {
        const refPath = head.slice(4).trim();
        const sha = (await readFile(path.join(gitDir, refPath), "utf8")).trim();
        if (sha) return sha.slice(0, 7);
      } else if (/^[0-9a-f]{7,40}$/i.test(head)) {
        return head.slice(0, 7);
      }
    } catch {
      // Try next git directory candidate.
    }
  }
  return "unknown";
}

export async function getBuildStamp(): Promise<BuildStamp> {
  return {
    tag: process.env.STUDENT_TAG?.trim() || "hw-74b-2s9utb",
    mode: (process.env.AI_MODE ?? "mock") === "gpu" ? "gpu" : "mock",
    commit: await resolveShortCommit(),
    utc_time: new Date().toISOString(),
    instance_id: process.env.VAST_INSTANCE_ID?.trim() || null,
  };
}
