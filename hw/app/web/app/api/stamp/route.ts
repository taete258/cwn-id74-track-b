import { NextResponse } from "next/server";
import { getBuildStamp } from "@/lib/queries";

export const dynamic = "force-dynamic";

export async function GET(): Promise<NextResponse> {
  const stamp = await getBuildStamp();
  return NextResponse.json(stamp, { status: 200 });
}
