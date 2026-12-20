/** Server-only BFF helper (Batch 7 lane G). */
import type { NextRequest } from "next/server";
/** The request Origin, only when it equals this frontend's own origin (Host + forwarded proto); else null. */
export function sameOrigin(req: NextRequest): string | null {
  const origin = req.headers.get("origin");
  const host = req.headers.get("host");
  if (!origin || !host) return null;
  const proto = (req.headers.get("x-forwarded-proto") ?? new URL(req.url).protocol.replace(":", "")).split(",")[0].trim();
  return origin === `${proto}://${host}` ? origin : null;
}
