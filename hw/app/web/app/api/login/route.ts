import { NextResponse } from "next/server";
import { createSession, setSessionCookie, type Role } from "@/lib/auth";
import { query } from "@/lib/db";
import { verifyPassword } from "@/lib/password";

export async function POST(request: Request): Promise<NextResponse> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "ข้อมูลคำขอไม่ถูกต้อง" }, { status: 400 });
  }

  const username =
    body && typeof body === "object" && typeof (body as { username?: unknown }).username === "string"
      ? (body as { username: string }).username.trim()
      : "";
  const password =
    body && typeof body === "object" && typeof (body as { password?: unknown }).password === "string"
      ? (body as { password: string }).password
      : "";

  if (!username || !password) {
    return NextResponse.json({ error: "กรุณากรอกชื่อผู้ใช้และรหัสผ่าน" }, { status: 400 });
  }

  const result = await query<{
    id: number;
    username: string;
    password_hash: string;
    role: Role;
    unit_code: string | null;
  }>(
    `SELECT id, username, password_hash, role, unit_code FROM users WHERE username = $1`,
    [username],
  );
  const user = result.rows[0];
  if (!user || !(await verifyPassword(password, user.password_hash))) {
    return NextResponse.json({ error: "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง" }, { status: 401 });
  }

  const session = await createSession(Number(user.id));
  const response = NextResponse.json(
    {
      user: {
        id: Number(user.id),
        username: user.username,
        role: user.role,
        unitCode: user.unit_code,
      },
    },
    { status: 200 },
  );
  setSessionCookie(response, session.token, session.expiresAt);
  return response;
}
