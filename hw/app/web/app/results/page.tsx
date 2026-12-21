import { redirect } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { ResultsView } from "@/components/ResultsView";
import { getSessionUser } from "@/lib/auth";
import { getResultsForUser } from "@/lib/queries";

export const dynamic = "force-dynamic";

export default async function ResultsPage() {
  const user = await getSessionUser();
  if (!user) {
    redirect("/login");
  }
  if ((user.role !== "staff" && user.role !== "reviewer")) {
    redirect("/login?denied=1");
  }

  const initial = await getResultsForUser(user, { filter: "all" });

  return (
    <>
      <NavBar user={user} />
      <main className="main-container">
        <ResultsView
          role={user.role}
          unitCode={user.unitCode}
          initialItems={initial.items}
          initialHasPending={initial.hasPending}
        />
      </main>
    </>
  );
}
