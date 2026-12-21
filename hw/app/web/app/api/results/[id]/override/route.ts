import { NextResponse } from "next/server";
import { requireRole } from "@/lib/auth";
import { tx } from "@/lib/db";
import { validateReason, type Status } from "@/lib/rules";

const DECIDED_STATUSES = new Set<Status>(["OK", "WARN", "ALERT", "INVALID"]);

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<NextResponse> {
  const auth = await requireRole(request, ["reviewer"]);
  if (!auth.ok) return auth.response;

  const { id } = await context.params;
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ error: "รหัสรายการไม่ถูกต้อง" }, { status: 400 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "ข้อมูลคำขอไม่ถูกต้อง" }, { status: 400 });
  }

  if (!body || typeof body !== "object") {
    return NextResponse.json({ error: "ข้อมูลคำขอไม่ถูกต้อง" }, { status: 400 });
  }

  const nextStatus = (body as { status?: unknown }).status;
  const reason = (body as { reason?: unknown }).reason;

  if (typeof nextStatus !== "string" || !DECIDED_STATUSES.has(nextStatus as Status)) {
    return NextResponse.json({ error: "สถานะที่เลือกไม่ถูกต้อง" }, { status: 400 });
  }

  if (typeof reason !== "string" || !validateReason(reason)) {
    return NextResponse.json({ error: "เหตุผลต้องมีอย่างน้อย 10 ตัวอักษร" }, { status: 400 });
  }

  const trimmedReason = reason.trim();

  const outcome = await tx(async (client) => {
    const itemResult = await client.query<{
      id: string;
      status: string;
      original_status: string | null;
    }>(
      `SELECT id::text AS id, status, original_status FROM items WHERE id = $1::bigint FOR UPDATE`,
      [id],
    );

    const item = itemResult.rows[0];
    if (!item) {
      return { kind: "not_found" as const };
    }

    if (item.status === "QUEUED" || item.status === "PROCESSING" || item.status === "ERROR") {
      return { kind: "invalid_state" as const };
    }

    const overrideResult = await client.query<{ id: string; created_at: Date | string }>(
      `INSERT INTO overrides (item_id, user_id, from_status, to_status, reason)
       VALUES ($1::bigint, $2, $3, $4, $5)
       RETURNING id::text AS id, created_at`,
      [id, auth.user.id, item.status, nextStatus, trimmedReason],
    );

    await client.query(`UPDATE items SET status = $2 WHERE id = $1::bigint`, [id, nextStatus]);

    return {
      kind: "ok" as const,
      overrideId: overrideResult.rows[0].id,
      createdAt: new Date(overrideResult.rows[0].created_at).toISOString(),
      fromStatus: item.status,
      toStatus: nextStatus,
      originalStatus: item.original_status,
    };
  });

  if (outcome.kind === "not_found") {
    return NextResponse.json({ error: "ไม่พบรายการ" }, { status: 404 });
  }
  if (outcome.kind === "invalid_state") {
    return NextResponse.json({ error: "ไม่สามารถแก้ผลรายการที่ยังไม่เสร็จหรือผิดพลาดได้" }, { status: 400 });
  }

  return NextResponse.json(
    {
      ok: true,
      id,
      overrideId: outcome.overrideId,
      from_status: outcome.fromStatus,
      status: outcome.toStatus,
      original_status: outcome.originalStatus,
      created_at: outcome.createdAt,
    },
    { status: 200 },
  );
}
