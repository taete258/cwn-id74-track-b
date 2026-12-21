"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import type { AuthUser } from "@/lib/auth";

const ROLE_LABELS: Record<AuthUser["role"], string> = {
  staff: "ผู้ส่งงาน",
  reviewer: "ผู้ตรวจทาน",
  admin: "ผู้ดูแลระบบ",
};

type NavItem = {
  href: string;
  label: string;
};

function getNavItems(role: AuthUser["role"]): NavItem[] {
  if (role === "staff") {
    return [
      { href: "/submit", label: "ส่งข้อความ" },
      { href: "/results", label: "ผลข้อความ" },
    ];
  }
  if (role === "reviewer") {
    return [
      { href: "/results", label: "ผลข้อความ" },
      { href: "/report", label: "รายงานรายวัน" },
    ];
  }
  return [{ href: "/telemetry", label: "สถานะระบบ" }];
}

export function NavBar({ user }: { user: AuthUser }) {
  const pathname = usePathname();
  const router = useRouter();
  const [loggingOut, setLoggingOut] = useState(false);
  const navItems = getNavItems(user.role);

  async function handleLogout() {
    setLoggingOut(true);
    try {
      await fetch("/api/logout", { method: "POST" });
    } finally {
      router.push("/login");
      router.refresh();
    }
  }

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="brand">
          <img src="/logo.png" alt="VoiceOfCustomer" className="brand-logo" />
          <span>VoiceOfCustomer</span>
        </Link>

        <nav className="nav-links" aria-label="เมนูหลัก">
          {navItems.map((item) => {
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`nav-link${active ? " nav-link-active" : ""}`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="user-area">
          <span className="user-pill">
            <strong>{user.username}</strong>
            <span>({ROLE_LABELS[user.role]}</span>
            {user.unitCode ? <span>· {user.unitCode}</span> : null}
            <span>)</span>
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleLogout}
            disabled={loggingOut}
          >
            {loggingOut ? "กำลังออก..." : "ออกจากระบบ"}
          </button>
        </div>
      </div>
    </header>
  );
}
