"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

export function SubmitForm({ unitCode }: { unitCode: string | null }) {
  const [text, setText] = useState("");
  const [urgent, setUrgent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<{ count: number; urgent: boolean } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSuccess(null);
    setSubmitting(true);

    try {
      const response = await fetch("/api/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, urgent }),
      });
      const data = (await response.json().catch(() => null)) as
        | { error?: string; count?: number; urgent?: boolean }
        | null;

      if (!response.ok) {
        setError(data?.error || "ส่งชุดข้อความไม่สำเร็จ");
        return;
      }

      setSuccess({
        count: Number(data?.count ?? 0),
        urgent: Boolean(data?.urgent),
      });
      setText("");
      setUrgent(false);
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="card" aria-labelledby="submit-heading">
      <div className="page-header" style={{ marginBottom: 16 }}>
        <div>
          <h1 id="submit-heading" className="page-title">
            ส่งข้อความลูกค้าเป็นชุด
          </h1>
          <p className="page-subtitle">
            หน่วยงาน {unitCode ?? "-"} · วางข้อความบรรทัดละ 1 รายการ (1–30 รายการ, ชุดด่วนไม่เกิน 5 รายการ)
          </p>
        </div>
      </div>

      {error ? (
        <div className="alert-box alert-error" data-testid="submit-error" role="alert">
          {error}
        </div>
      ) : null}

      {success ? (
        <div className="alert-box alert-success" role="status">
          รับชุดข้อความแล้ว {success.count} รายการ{success.urgent ? " (งานด่วน)" : ""}{" "}
          <Link href="/results" style={{ textDecoration: "underline", fontWeight: 700 }}>
            ดูผลลัพธ์
          </Link>
        </div>
      ) : null}

      <form onSubmit={handleSubmit}>
        <div className="form-group">
          <label htmlFor="submit-text" className="form-label">
            ข้อความลูกค้า (1 บรรทัดต่อ 1 ข้อความ)
          </label>
          <textarea
            id="submit-text"
            name="text"
            className="textarea"
            rows={10}
            data-testid="submit-text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="วางข้อความลูกค้าที่นี่ 1 ข้อความต่อ 1 บรรทัด"
          />
          <span className="form-hint">
            ความยาว 1–500 ตัวอักษรต่อข้อความ และห้ามมีบรรทัดว่าง
          </span>
        </div>

        <div className="form-group">
          <label htmlFor="submit-urgent" className="checkbox-row">
            <input
              id="submit-urgent"
              name="urgent"
              type="checkbox"
              data-testid="submit-urgent"
              checked={urgent}
              onChange={(e) => setUrgent(e.target.checked)}
            />
            <span>งานด่วน (โพสต์ที่เป็นกระแส · สูงสุด 5 รายการต่อชุด)</span>
          </label>
        </div>

        <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <button
            type="submit"
            className="btn btn-primary"
            data-testid="submit-send"
            disabled={submitting}
          >
            {submitting ? "กำลังส่ง..." : "ส่งชุดข้อความ"}
          </button>
          <Link href="/results" className="btn btn-secondary">
            ไปหน้าผลข้อความ
          </Link>
        </div>
      </form>
    </section>
  );
}
