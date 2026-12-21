"use client";

import { useEffect, useRef, useState } from "react";

export type BuildStampData = {
  tag: string;
  mode: "mock" | "gpu";
  commit: string;
  utc_time: string;
  instance_id: string | null;
};

function formatUtcTimestamp(ms: number): string {
  const dt = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())} ` +
    `${pad(dt.getUTCHours())}:${pad(dt.getUTCMinutes())}:${pad(dt.getUTCSeconds())} UTC`
  );
}

export function BuildStamp({ initialStamp }: { initialStamp: BuildStampData }) {
  const [stamp, setStamp] = useState<BuildStampData>(initialStamp);
  const offsetMsRef = useRef<number>(0);
  const [utcDisplay, setUtcDisplay] = useState<string>(() => {
    const parsed = Date.parse(initialStamp.utc_time);
    return Number.isFinite(parsed) ? formatUtcTimestamp(parsed) : initialStamp.utc_time;
  });

  useEffect(() => {
    const parsed = Date.parse(stamp.utc_time);
    if (Number.isFinite(parsed)) {
      offsetMsRef.current = parsed - Date.now();
      setUtcDisplay(formatUtcTimestamp(parsed));
    }

    const timer = window.setInterval(() => {
      setUtcDisplay(formatUtcTimestamp(Date.now() + offsetMsRef.current));
    }, 1000);

    return () => window.clearInterval(timer);
  }, [stamp.utc_time]);

  useEffect(() => {
    let active = true;
    fetch("/api/stamp", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: BuildStampData | null) => {
        if (active && data && typeof data.tag === "string") {
          setStamp(data);
        }
      })
      .catch(() => {
        // Keep initial SSR stamp if refresh fails.
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <aside className="build-stamp" data-testid="build-stamp" aria-label="ข้อมูลระบบ">
      <span>{stamp.tag}</span>
      <span className="build-stamp-sep">|</span>
      <span>{stamp.mode}</span>
      <span className="build-stamp-sep">|</span>
      <span>{stamp.commit}</span>
      <span className="build-stamp-sep">|</span>
      <span>{utcDisplay}</span>
      {stamp.instance_id ? (
        <>
          <span className="build-stamp-sep">|</span>
          <span>{stamp.instance_id}</span>
        </>
      ) : null}
    </aside>
  );
}
