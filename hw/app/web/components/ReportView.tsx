"use client";

import { useState } from "react";
import type { DailyReportRow } from "@/lib/queries";

export function ReportView({
  initialDate,
  initialRows,
}: {
  initialDate: string;
  initialRows: DailyReportRow[];
}) {
  const [date, setDate] = useState(initialDate);
  const [rows, setRows] = useState<DailyReportRow[]>(initialRows);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleDateChange(nextDate: string) {
    setDate(nextDate);
    if (!nextDate) return;
    setLoading(true);
    setError(null);

    try {
      const response = await fetch(`/api/report?date=${encodeURIComponent(nextDate)}`, {
        cache: "no-store",
      });
      const data = (await response.json().catch(() => null)) as
        | { error?: string; rows?: DailyReportRow[] }
        | null;

      if (!response.ok || !data?.rows) {
        setError(data?.error || "โหลดรายงานไม่สำเร็จ");
        return;
      }
      setRows(data.rows);
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section aria-labelledby="report-heading">
      <div className="page-header">
        <div>
          <h1 id="report-heading" className="page-title">
            รายงานสรุปรายวันแยกหน่วยงาน
          </h1>
          <p className="page-subtitle">
            นับตามเวลา Asia/Bangkok · อัตราปกติคำนวณจาก OK ÷ (OK + WARN + ALERT) ปัดครึ่งขึ้น 1 ตำแหน่ง (ต่ำกว่า 60.0% แสดงสีแดง)
          </p>
        </div>

        <div className="toolbar" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label htmlFor="report-date" className="form-label" style={{ whiteSpace: "nowrap" }}>
              วันที่รายงาน
            </label>
            <input
              id="report-date"
              type="date"
              className="input"
              style={{ width: "auto" }}
              data-testid="report-date"
              value={date}
              onChange={(e) => void handleDateChange(e.target.value)}
            />
          </div>

          <a
            href={`/api/report/csv?date=${encodeURIComponent(date)}`}
            download={`voc-report-${date}.csv`}
            className="btn btn-primary"
            data-testid="report-export-csv"
          >
            ดาวน์โหลด CSV
          </a>
        </div>
      </div>

      {error ? (
        <div className="alert-box alert-error" role="alert">
          {error}
        </div>
      ) : null}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>หน่วยงาน</th>
              <th>ทั้งหมด (จบแล้ว)</th>
              <th>OK</th>
              <th>WARN</th>
              <th>ALERT</th>
              <th>INVALID</th>
              <th>ERROR</th>
              <th>อัตราปกติ (%)</th>
              <th>สถานะ</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.unit}
                className={row.alert_flag === "red" ? "row-red" : undefined}
                data-testid="report-row"
                data-unit={row.unit}
                data-ok-rate={row.ok_rate}
                data-alert={row.alert_flag}
                data-total={String(row.total)}
                data-n-ok={String(row.ok)}
                data-n-warn={String(row.warn)}
                data-n-alert={String(row.alert)}
                data-n-invalid={String(row.invalid)}
                data-n-error={String(row.error)}
              >
                <td>
                  <strong>{row.unit}</strong>
                  <div className="meta-sub">{row.unit_name}</div>
                </td>
                <td>{row.total}</td>
                <td>{row.ok}</td>
                <td>{row.warn}</td>
                <td>{row.alert}</td>
                <td>{row.invalid}</td>
                <td>{row.error}</td>
                <td>
                  <strong>{row.ok_rate === "NA" ? "NA" : `${row.ok_rate}%`}</strong>
                </td>
                <td>
                  {row.alert_flag === "red" ? (
                    <span className="badge badge-alert">ต่ำกว่าเกณฑ์ (&lt; 60.0%)</span>
                  ) : (
                    <span className="badge badge-ok">ปกติ</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {loading ? (
        <p className="page-subtitle" style={{ marginTop: 10 }}>
          กำลังโหลดรายงาน...
        </p>
      ) : null}
    </section>
  );
}
