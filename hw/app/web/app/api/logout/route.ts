import { NextResponse } from "next/server";
import { clearSessionCookie, deleteSession, readSessionToken } from "@/lib/auth";

export async function POST(request: Request): Promise<NextResponse> {
  const token = await readSessionToken(request);
  if (token) {
    await deleteSession(token);
  }
  const response = NextResponse.json({ ok: true }, { status: 200 });
  clearSessionCookie(response);
  return response;
}
