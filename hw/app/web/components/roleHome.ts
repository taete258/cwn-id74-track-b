import type { Role } from "@/lib/auth";

export function homePathForRole(role: Role): string {
  if (role === "staff") return "/submit";
  if (role === "reviewer") return "/results";
  return "/telemetry";
}
