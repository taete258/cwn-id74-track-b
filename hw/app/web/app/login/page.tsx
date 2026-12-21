import { redirect } from "next/navigation";
import { LoginForm } from "@/components/LoginForm";
import { homePathForRole } from "@/components/roleHome";
import { getSessionUser } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ denied?: string }> }) {
  const { denied } = await searchParams;
  const user = await getSessionUser();
  if (denied) {
    return (
      <>
        <p role="alert" className="error">บัญชีนี้ไม่มีสิทธิ์เปิดหน้านั้น เข้าสู่ระบบด้วยบัญชีอื่น</p>
        <LoginForm />
      </>
    );
  }
  if (user) {
    redirect(homePathForRole(user.role));
  }
  return <LoginForm />;
}
