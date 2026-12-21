import { createHash, randomBytes } from "node:crypto";
import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { query } from "./db.ts";

export type Role = "staff" | "reviewer" | "admin";

export type AuthUser = {
  id: number;
  username: string;
  role: Role;
  unitCode: string | null;
};

export const SESSION_COOKIE_NAME = "voc_session";
const SESSION_TTL_SECONDS = 60 * 60 * 24 * 7;

export function hashSessionToken(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}

function parseCookieHeader(header: string | null, name: string): string | null {
  if (!header) return null;
  for (const part of header.split(";")) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    const key = part.slice(0, idx).trim();
    if (key === name) {
      return decodeURIComponent(part.slice(idx + 1).trim());
    }
  }
  return null;
}

export async function createSession(userId: number): Promise<{ token: string; expiresAt: Date }> {
  const token = randomBytes(32).toString("hex");
  const tokenHash = hashSessionToken(token);
  const expiresAt = new Date(Date.now() + SESSION_TTL_SECONDS * 1000);
  await query(
    `INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ($1, $2, $3)`,
    [tokenHash, userId, expiresAt.toISOString()],
  );
  return { token, expiresAt };
}

export async function deleteSession(token: string): Promise<void> {
  if (!token) return;
  await query(`DELETE FROM sessions WHERE token_hash = $1`, [hashSessionToken(token)]);
}

export function setSessionCookie(response: NextResponse, token: string, expiresAt: Date): void {
  response.cookies.set({
    name: SESSION_COOKIE_NAME,
    value: token,
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure: process.env.COOKIE_SECURE === "1",
    expires: expiresAt,
  });
}

export function clearSessionCookie(response: NextResponse): void {
  response.cookies.set({
    name: SESSION_COOKIE_NAME,
    value: "",
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure: process.env.COOKIE_SECURE === "1",
    maxAge: 0,
  });
}

export async function readSessionToken(request?: Request): Promise<string | null> {
  if (request) {
    return parseCookieHeader(request.headers.get("cookie"), SESSION_COOKIE_NAME);
  }
  const cookieStore = await cookies();
  return cookieStore.get(SESSION_COOKIE_NAME)?.value ?? null;
}

export async function getSessionUser(request?: Request): Promise<AuthUser | null> {
  const token = await readSessionToken(request);
  if (!token) return null;
  const tokenHash = hashSessionToken(token);
  const result = await query<{
    id: number;
    username: string;
    role: Role;
    unit_code: string | null;
  }>(
    `SELECT u.id, u.username, u.role, u.unit_code
       FROM sessions s
       JOIN users u ON u.id = s.user_id
      WHERE s.token_hash = $1 AND s.expires_at > now()`,
    [tokenHash],
  );
  const row = result.rows[0];
  if (!row) return null;
  return {
    id: Number(row.id),
    username: row.username,
    role: row.role,
    unitCode: row.unit_code,
  };
}

export async function requireRole(
  request: Request,
  allowedRoles: readonly Role[],
): Promise<{ ok: true; user: AuthUser } | { ok: false; response: NextResponse }> {
  const user = await getSessionUser(request);
  if (!user) {
    return {
      ok: false,
      response: NextResponse.json({ error: "กรุณาเข้าสู่ระบบ" }, { status: 401 }),
    };
  }
  if (!allowedRoles.includes(user.role)) {
    return {
      ok: false,
      response: NextResponse.json({ error: "ไม่มีสิทธิ์เข้าถึง" }, { status: 403 }),
    };
  }
  return { ok: true, user };
}
