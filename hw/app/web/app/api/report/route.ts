import { NextResponse } from "next/server";
import { requireRole } from "@/lib/auth";
import { getDailyReport, isValidDateString, todayBangkokDate } from "@/lib/queries";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  const auth = await requireRole(request, ["reviewer"]);
  if (!auth.ok) return auth.response;

  const url = new URL(request.url);
  const dateParam = url.searchParams.get("date");
  const dateStr = dateParam ? dateParam.trim() : todayBangkokDate();

  if (!isValidDateString(dateStr)) {
    return NextResponse.json({ error: "รูปแบบวันที่ไม่ถูกต้อง (YYYY-MM-DD)" }, { status: 400 });
  }

  const rows = await getDailyReport(dateStr);
  return NextResponse.json({ date: dateStr, rows }, { status: 200 });
}
