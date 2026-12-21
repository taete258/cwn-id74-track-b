import { NextResponse } from "next/server";
import { requireRole } from "@/lib/auth";
import { getTelemetry } from "@/lib/dispatcher";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  const auth = await requireRole(request, ["admin"]);
  if (!auth.ok) return auth.response;

  const telemetry = await getTelemetry();
  return NextResponse.json(telemetry, { status: 200 });
}
