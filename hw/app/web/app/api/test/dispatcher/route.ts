import { NextResponse } from "next/server";
import { setPaused } from "@/lib/dispatcher";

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

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  const paused =
    body && typeof body === "object" ? (body as { paused?: unknown }).paused : undefined;
  if (typeof paused !== "boolean") {
    return NextResponse.json({ error: "paused must be a boolean" }, { status: 400 });
  }

  await setPaused(paused);
  return NextResponse.json({ ok: true, paused }, { status: 200 });
}
