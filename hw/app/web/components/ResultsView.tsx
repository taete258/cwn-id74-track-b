"use client";

import { useCallback, useEffect, useState } from "react";
import type { Role } from "@/lib/auth";
import type { ResultItemRow } from "@/lib/queries";
import { OverrideModal } from "./OverrideModal";

type FilterMode = "all" | "actionable";

const DECIDED_STATUSES = new Set(["OK", "WARN", "ALERT", "INVALID"]);

function statusBadgeClass(status: string): string {
  switch (status) {
    case "OK":
      return "badge badge-ok";
    case "WARN":
      return "badge badge-warn";
    case "ALERT":
      return "badge badge-alert";
    case "INVALID":
      return "badge badge-invalid";
    case "ERROR":
      return "badge badge-error";
    default:
      return "badge badge-pending";
  }
}

export function ResultsView({
  role,
  unitCode,
  initialItems,
  initialHasPending,
}: {
  role: Role;
  unitCode: string | null;
  initialItems: ResultItemRow[];
  initialHasPending: boolean;
}) {
  const [filter, setFilter] = useState<FilterMode>("all");
  const [items, setItems] = useState<ResultItemRow[]>(initialItems);
  const [hasPending, setHasPending] = useState<boolean>(initialHasPending);
  const [editingItem, setEditingItem] = useState<ResultItemRow | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const fetchResults = useCallback(async (targetFilter: FilterMode) => {
    try {
      const response = await fetch(`/api/results?filter=${targetFilter}`, {
        cache: "no-store",
      });
      if (!response.ok) {
        setLoadError("โหลดข้อมูลผลลัพธ์ไม่สำเร็จ");
        return;
      }
      const data = (await response.json()) as {
        items: ResultItemRow[];
        hasPending: boolean;
      };
      setItems(data.items);
      setHasPending(data.hasPending);
      setLoadError(null);
    } catch {
      setLoadError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    }
  }, []);

  useEffect(() => {
    if (!hasPending) return;
    const timer = window.setInterval(() => {
      void fetchResults(filter);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [hasPending, filter, fetchResults]);

  function handleFilterChange(nextFilter: FilterMode) {
    setFilter(nextFilter);
    void fetchResults(nextFilter);
  }

  return (
    <section aria-labelledby="results-heading">
      <div className="page-header">
        <div>
          <h1 id="results-heading" className="page-title">
            ผลคัดแยกข้อความลูกค้า
          </h1>
          <p className="page-subtitle">
            {role === "staff"
              ? `แสดงเฉพาะหน่วยงาน ${unitCode ?? "-"}`
              : "แสดงทุกหน่วยงาน · ผู้ตรวจทานสามารถแก้สถานะได้"}
            {" · "}ทั้งหมด {items.length} รายการ
            {hasPending ? " · กำลังประมวลผล (อัปเดตทุก 1 วินาที)" : ""}
          </p>
        </div>

        <div className="toolbar" style={{ marginBottom: 0 }}>
          <div className="filter-tabs" role="tablist" aria-label="ตัวกรองรายการ">
            <button
              type="button"
              role="tab"
              aria-selected={filter === "all"}
              className={`filter-tab${filter === "all" ? " filter-tab-active" : ""}`}
              onClick={() => handleFilterChange("all")}
            >
              ทุกรายการ
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={filter === "actionable"}
              className={`filter-tab${filter === "actionable" ? " filter-tab-active" : ""}`}
              onClick={() => handleFilterChange("actionable")}
            >
              ต้องจัดการก่อน
            </button>
          </div>
        </div>
      </div>

      {loadError ? (
        <div className="alert-box alert-error" role="alert">
          {loadError}
        </div>
      ) : null}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>ลำดับ</th>
              <th>หน่วยงาน</th>
              <th>ข้อความ</th>
              <th>ผลโมเดล</th>
              <th>สถานะ</th>
              <th>หลักฐาน (request_id / upstream)</th>
              {role === "reviewer" ? <th>จัดการ</th> : null}
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={role === "reviewer" ? 7 : 6} style={{ textAlign: "center", padding: 28, color: "var(--text-muted)" }}>
                  ยังไม่มีรายการในมุมมองนี้
                </td>
              </tr>
            ) : (
              items.map((item) => {
                const canOverride = role === "reviewer" && DECIDED_STATUSES.has(item.status);
                const latestOverride =
                  item.overrides.length > 0 ? item.overrides[item.overrides.length - 1] : null;
                return (
                  <tr
                    key={item.id}
                    data-testid="result-row"
                    data-item={String(item.item_no)}
                    data-unit={item.unit_code}
                    data-urgent={item.urgent ? "true" : "false"}
                    data-status={item.status}
                    data-original-status={item.original_status ?? ""}
                    data-seq={item.seq !== null ? String(item.seq) : ""}
                    data-attempts={String(item.attempts)}
                    data-upstream={item.upstream ?? ""}
                    data-request-id={item.request_id ?? ""}
                  >
                    <td>
                      <div>
                        <strong>#{item.item_no}</strong>
                        {item.urgent ? (
                          <span className="badge badge-urgent" style={{ marginLeft: 6 }}>
                            ด่วน
                          </span>
                        ) : null}
                      </div>
                      <div className="meta-sub mono">
                        seq:{item.seq ?? "-"} · try:{item.attempts}
                      </div>
                    </td>
                    <td>
                      <div>
                        <strong>{item.unit_code}</strong>
                      </div>
                      <div className="meta-sub">{item.unit_name}</div>
                    </td>
                    <td>
                      <div className="msg-body">{item.body}</div>
                      {item.last_error ? (
                        <div className="meta-sub" style={{ color: "var(--danger)" }}>
                          ข้อผิดพลาด: {item.last_error}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      {item.answer ? (
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <span className="badge badge-label">{item.answer.label}</span>
                          <span className="mono">{item.answer.conf_pct}%</span>
                        </div>
                      ) : (
                        <span className="meta-sub">-</span>
                      )}
                    </td>
                    <td>
                      <div>
                        <span className={statusBadgeClass(item.status)}>{item.status}</span>
                      </div>
                      {item.original_status && item.original_status !== item.status ? (
                        <div className="meta-sub">เดิม: {item.original_status}</div>
                      ) : null}
                      {latestOverride ? (
                        <div className="meta-sub">
                          แก้โดย {latestOverride.username}: {latestOverride.reason}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <div className="mono">req: {item.request_id ?? "-"}</div>
                      <div className="mono meta-sub">up: {item.upstream ?? "-"}</div>
                    </td>
                    {role === "reviewer" ? (
                      <td>
                        {canOverride ? (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            data-testid="override-open"
                            onClick={() => setEditingItem(item)}
                          >
                            แก้ผล
                          </button>
                        ) : (
                          <span className="meta-sub">-</span>
                        )}
                      </td>
                    ) : null}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {editingItem ? (
        <OverrideModal
          item={editingItem}
          onClose={() => setEditingItem(null)}
          onSuccess={() => fetchResults(filter)}
        />
      ) : null}
    </section>
  );
}
