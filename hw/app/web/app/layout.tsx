import type { Metadata } from "next";
import type { ReactNode } from "react";
import { BuildStamp } from "@/components/BuildStamp";
import { getBuildStamp } from "@/lib/queries";
import "./globals.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "VoiceOfCustomer",
  description: "ระบบคัดแยกข้อความลูกค้าภาษาไทย — บริษัท ไฟฟ้าดีโฮม จำกัด",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const stamp = await getBuildStamp();

  return (
    <html lang="th">
      <body>
        <div className="app-shell">
          {children}
          <BuildStamp initialStamp={stamp} />
        </div>
      </body>
    </html>
  );
}
