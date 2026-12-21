"use client";

import { useEffect, useState, type FormEvent } from "react";
import type { ResultItemRow } from "@/lib/queries";

const STATUS_OPTIONS = [
  { value: "OK", label: "OK · ปกติ" },
  { value: "WARN", label: "WARN · ต้องมีคนดู" },
  { value: "ALERT", label: "ALERT · ต้องจัดการทันที" },
  { value: "INVALID", label: "INVALID · ข้อความใช้ไม่ได้" },
] as const;

export function OverrideModal({
  item,
  onClose,
  onSuccess,
}: {
  item: ResultItemRow;
  onClose: () => void;
  onSuccess: () => Promise<void>;
}) {
  const [status, setStatus] = useState<string>(item.status);
  const [reason, setReason] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const response = await fetch(`/api/results/${item.id}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, reason }),
      });
      const data = (await response.json().catch(() => null)) as { error?: string } | null;

      if (!response.ok) {
        setError(data?.error || "บันทึกการแก้ผลไม่สำเร็จ");
        return;
      }

      await onSuccess();
      onClose();
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="override-title">
      <div className="modal-panel">
        <h2 id="override-title" className="page-title" style={{ fontSize: 18, marginBottom: 8 }}>
          แก้ผลสถานะรายการ #{item.item_no}
        </h2>
        <p className="page-subtitle" style={{ marginBottom: 12 }}>
          สถานะเดิมจากระบบ: <strong>{item.original_status ?? item.status}</strong> · สถานะปัจจุบัน:{" "}
          <strong>{item.status}</strong>
        </p>

        <div
          style={{
            padding: 10,
            borderRadius: 8,
            background: "var(--surface-muted)",
            border: "1px solid var(--border)",
            marginBottom: 14,
            fontSize: 14,
            wordBreak: "break-word",
          }}
        >
          {item.body}
        </div>

        {error ? (
          <div className="alert-box alert-error" data-testid="override-error" role="alert">
            {error}
          </div>
        ) : null}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="override-status" className="form-label">
              สถานะใหม่
            </label>
            <select
              id="override-status"
              name="status"
              className="select"
              data-testid="override-status"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              {STATUS_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="form-group">
            <label htmlFor="override-reason" className="form-label">
              เหตุผลการแก้ผล (อย่างน้อย 10 ตัวอักษร)
            </label>
            <textarea
              id="override-reason"
              name="reason"
              className="textarea"
              style={{ minHeight: 90 }}
              data-testid="override-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="ระบุเหตุผลที่แก้สถานะ เช่น ข้อความประชด หรือระบบตีความผิด"
            />
          </div>

          <div className="modal-actions">
            <button type="button" className="btn btn-secondary" onClick={onClose} disabled={submitting}>
              ยกเลิก
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              data-testid="override-submit"
              disabled={submitting}
            >
              {submitting ? "กำลังบันทึก..." : "บันทึกการแก้ผล"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
