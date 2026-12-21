import { redirect } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { SubmitForm } from "@/components/SubmitForm";
import { getSessionUser } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function SubmitPage() {
  const user = await getSessionUser();
  if (!user) {
    redirect("/login");
  }
  if (user.role !== "staff") {
    redirect("/login?denied=1");
  }

  return (
    <>
      <NavBar user={user} />
      <main className="main-container">
        <SubmitForm unitCode={user.unitCode} />
      </main>
    </>
  );
}
