import { NextResponse } from "next/server";
import { resetAll } from "@/lib/dispatcher";

function isAuthorizedTestRequest(request: Request): boolean {
  if (process.env.ENABLE_TEST_API !== "1") return false;
  const expectedKey = process.env.TEST_KEY?.trim();
  if (!expectedKey) return false;
  const providedKey = request.headers.get("x-test-key")?.trim();
  return providedKey === expectedKey;
}

export async function POST(request: Request): Promise<NextResponse> {
  if (!isAuthorizedTestRequest(request)) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  await resetAll();
  return NextResponse.json({ ok: true }, { status: 200 });
}
