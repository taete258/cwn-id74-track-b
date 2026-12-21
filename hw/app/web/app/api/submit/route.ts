import { NextResponse } from "next/server";
import { requireRole } from "@/lib/auth";
import { tx } from "@/lib/db";
import { admission, bodyLength, parseBatch, validateBatch, type AiMode } from "@/lib/rules";

export async function POST(request: Request): Promise<NextResponse> {
  const auth = await requireRole(request, ["staff"]);
  if (!auth.ok) return auth.response;
  if (!auth.user.unitCode) {
    return NextResponse.json({ error: "บัญชีผู้ส่งงานไม่มีหน่วยงาน" }, { status: 403 });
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

  const rawText = (body as { text?: unknown }).text;
  const rawUrgent = (body as { urgent?: unknown }).urgent;
  if (typeof rawText !== "string") {
    return NextResponse.json({ error: "กรุณาระบุข้อความ" }, { status: 400 });
  }
  if (rawUrgent !== undefined && typeof rawUrgent !== "boolean") {
    return NextResponse.json({ error: "ค่า urgent ต้องเป็น boolean" }, { status: 400 });
  }
  const urgent = rawUrgent === true;

  const parsed = parseBatch(rawText);
  if (!parsed.ok) {
    return NextResponse.json({ error: parsed.reason }, { status: 400 });
  }

  const batchError = validateBatch(parsed.items.length, urgent);
  if (batchError) {
    return NextResponse.json({ error: batchError }, { status: 400 });
  }

  const mode: AiMode = (process.env.AI_MODE ?? "mock") === "gpu" ? "gpu" : "mock";
  for (const item of parsed.items) {
    const len = bodyLength(item, mode);
    if (len < 1 || len > 500) {
      return NextResponse.json({ error: "ข้อความต้องมีความยาว 1–500 ตัวอักษร" }, { status: 400 });
    }
  }

  const items = parsed.items.map((line) => line.trim());

  const outcome = await tx(async (client) => {
    await client.query("SELECT pg_advisory_xact_lock(74)");
    const pendingResult = await client.query<{ pending: number }>(
      `SELECT count(*)::int AS pending FROM items WHERE NOT urgent AND status IN ('QUEUED', 'PROCESSING')`,
    );
    const pending = Number(pendingResult.rows[0]?.pending ?? 0);
    const adm = admission(pending, items.length, urgent);
    if (!adm.accepted) {
      return { accepted: false as const, retryAfter: adm.retryAfter };
    }

    const batchResult = await client.query<{ id: string }>(
      `INSERT INTO batches (unit_code, user_id, urgent) VALUES ($1, $2, $3) RETURNING id::text AS id`,
      [auth.user.unitCode, auth.user.id, urgent],
    );
    const batchId = batchResult.rows[0].id;
    const itemNumbers = items.map((_, index) => index + 1);

    await client.query(
      `INSERT INTO items (batch_id, item_no, body, urgent, status)
       SELECT $1::bigint, item_no, body, $4::boolean, 'QUEUED'
       FROM UNNEST($2::int[], $3::text[]) AS t(item_no, body)`,
      [batchId, itemNumbers, items, urgent],
    );

    return { accepted: true as const, batchId, count: items.length };
  });

  if (!outcome.accepted) {
    return NextResponse.json(
      { error: `คิวงานปกติเต็ม กรุณาลองใหม่ในอีก ${outcome.retryAfter} วินาที`, retryAfter: outcome.retryAfter },
      {
        status: 429,
        headers: { "Retry-After": String(outcome.retryAfter) },
      },
    );
  }

  return NextResponse.json(
    { batchId: outcome.batchId, count: outcome.count, urgent },
    { status: 201 },
  );
}
