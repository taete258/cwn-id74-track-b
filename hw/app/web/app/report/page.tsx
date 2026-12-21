import { redirect } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { ReportView } from "@/components/ReportView";
import { getSessionUser } from "@/lib/auth";
import { getDailyReport, todayBangkokDate } from "@/lib/queries";

export const dynamic = "force-dynamic";

export default async function ReportPage() {
  const user = await getSessionUser();
  if (!user) {
    redirect("/login");
  }
  if (user.role !== "reviewer") {
    redirect("/login?denied=1");
  }

  const today = todayBangkokDate();
  const rows = await getDailyReport(today);

  return (
    <>
      <NavBar user={user} />
      <main className="main-container">
        <ReportView initialDate={today} initialRows={rows} />
      </main>
    </>
  );
}
