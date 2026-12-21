"use client";

import { useCallback, useEffect, useState } from "react";
import type { TelemetrySnapshot } from "@/lib/telemetry";

export function TelemetryView({ initialData }: { initialData: TelemetrySnapshot }) {
  const [data, setData] = useState<TelemetrySnapshot>(initialData);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/telemetry", { cache: "no-store" });
      if (!response.ok) {
        setError("โหลดสถานะระบบไม่สำเร็จ");
        return;
      }
      const next = (await response.json()) as TelemetrySnapshot;
      setData(next);
      setError(null);
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    }
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      void refresh();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return (
    <section aria-labelledby="telemetry-heading">
      <div className="page-header">
        <div>
          <h1 id="telemetry-heading" className="page-title">
            สถานะระบบประมวลผล (Telemetry)
          </h1>
          <p className="page-subtitle">
            แสดงจำนวนงานค้างในระบบและสถานะของ upstream แต่ละตัว (อัปเดตทุก 2 วินาที)
          </p>
        </div>

        <button type="button" className="btn btn-secondary" onClick={() => void refresh()}>
          รีเฟรช
        </button>
      </div>

      {error ? (
        <div className="alert-box alert-error" role="alert">
          {error}
        </div>
      ) : null}

      <div className="stats-grid">
        <div className="card">
          <div className="form-label">งานค้างในคิว (QUEUED + PROCESSING)</div>
          <div className="stat-card-value" data-testid="telemetry-pending">
            {data.pending}
          </div>
        </div>
        <div className="card">
          <div className="form-label">จำนวน Upstream ที่พบ</div>
          <div className="stat-card-value">{data.upstreams.length}</div>
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Upstream</th>
              <th>สถานะ</th>
              <th>จำนวนคำตอบ</th>
              <th>ตอบล่าสุด</th>
              <th>ล้มเหลวล่าสุด</th>
            </tr>
          </thead>
          <tbody>
            {data.upstreams.length === 0 ? (
              <tr>
                <td colSpan={5} style={{ textAlign: "center", padding: 28, color: "var(--text-muted)" }}>
                  ยังไม่มีข้อมูล upstream
                </td>
              </tr>
            ) : (
              data.upstreams.map((u) => (
                <tr
                  key={u.upstream}
                  data-testid="upstream-row"
                  data-upstream={u.upstream}
                  data-state={u.state}
                  data-count={String(u.count)}
                >
                  <td className="mono">
                    <strong>{u.upstream}</strong>
                  </td>
                  <td>
                    <span className={`badge ${u.state === "up" ? "badge-ok" : "badge-alert"}`}>
                      {u.state}
                    </span>
                  </td>
                  <td>{u.count}</td>
                  <td className="mono">{u.last_ok_at ?? "-"}</td>
                  <td className="mono">{u.last_fail_at ?? "-"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
