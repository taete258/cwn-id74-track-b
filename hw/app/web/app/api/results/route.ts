import { NextResponse } from "next/server";
import { requireRole } from "@/lib/auth";
import { getResultsForUser } from "@/lib/queries";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  const auth = await requireRole(request, ["staff", "reviewer"]);
  if (!auth.ok) return auth.response;

  const url = new URL(request.url);
  const filterParam = url.searchParams.get("filter");
  const filter = filterParam === "actionable" ? "actionable" : "all";

  const data = await getResultsForUser(auth.user, { filter });
  return NextResponse.json(data, { status: 200 });
}
