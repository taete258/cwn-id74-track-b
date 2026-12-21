import { redirect } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { TelemetryView } from "@/components/TelemetryView";
import { getSessionUser } from "@/lib/auth";
import { getTelemetry } from "@/lib/dispatcher";

export const dynamic = "force-dynamic";

export default async function TelemetryPage() {
  const user = await getSessionUser();
  if (!user) {
    redirect("/login");
  }
  if (user.role !== "admin") {
    redirect("/login?denied=1");
  }

  const telemetry = await getTelemetry();

  return (
    <>
      <NavBar user={user} />
      <main className="main-container">
        <TelemetryView initialData={telemetry} />
      </main>
    </>
  );
}
