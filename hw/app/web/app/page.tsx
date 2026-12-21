import { redirect } from "next/navigation";
import { homePathForRole } from "@/components/roleHome";
import { getSessionUser } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const user = await getSessionUser();
  if (!user) {
    redirect("/login");
  }
  redirect(homePathForRole(user.role));
}
