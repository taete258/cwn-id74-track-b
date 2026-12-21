"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { Role } from "@/lib/auth";
import { homePathForRole } from "./roleHome";

export function LoginForm() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const response = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const data = (await response.json().catch(() => null)) as
        | { error?: string; user?: { role: Role } }
        | null;

      if (!response.ok || !data?.user) {
        setError(data?.error || "เข้าสู่ระบบไม่สำเร็จ");
        return;
      }

      router.push(homePathForRole(data.user.role));
      router.refresh();
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="login-wrapper">
      <section className="card login-card" aria-labelledby="login-heading">
        <div className="login-header">
          <img src="/logo.png" alt="VoiceOfCustomer" className="login-logo" />
          <div>
            <h1 id="login-heading" className="page-title">
              VoiceOfCustomer
            </h1>
            <p className="page-subtitle">เข้าสู่ระบบคัดแยกข้อความลูกค้า</p>
          </div>
        </div>

        {error ? (
          <div className="alert-box alert-error" data-testid="login-error" role="alert">
            {error}
          </div>
        ) : null}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="login-username" className="form-label">
              ชื่อผู้ใช้
            </label>
            <input
              id="login-username"
              name="username"
              type="text"
              autoComplete="username"
              className="input"
              data-testid="login-username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="เช่น staff1, reviewer1, admin1"
            />
          </div>

          <div className="form-group">
            <label htmlFor="login-password" className="form-label">
              รหัสผ่าน
            </label>
            <input
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              className="input"
              data-testid="login-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="กรอกรหัสผ่าน"
            />
          </div>

          <button
            type="submit"
            className="btn btn-primary"
            style={{ width: "100%" }}
            data-testid="login-submit"
            disabled={submitting}
          >
            {submitting ? "กำลังเข้าสู่ระบบ..." : "เข้าสู่ระบบ"}
          </button>
        </form>
      </section>
    </div>
  );
}
