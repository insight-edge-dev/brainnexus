import { NextRequest, NextResponse } from "next/server";
import { sameOrigin } from "../../../src/lib/bff-origin";
import { sessionOnly, configuredPrincipals, DEV_PRINCIPAL_COOKIE, isValidLabel, tokenFor } from "../../../src/lib/dev-principal";

/**
 * Batch 9 lane 5: list / choose the sandbox dev principal LABEL used by the BFF when no identity-provider session
 * exists. Returns labels only (never a token). Choosing needs this frontend's own Origin. The backend authorizes
 * every request for that principal's server-side scope; this route cannot widen any scope.
 */
const NO_STORE = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };

export async function GET(req: NextRequest) {
  if (sessionOnly()) return new NextResponse(null, { status: 404, headers: NO_STORE });
  const labels = [...configuredPrincipals().keys()];
  const current = tokenFor(req.cookies.get(DEV_PRINCIPAL_COOKIE)?.value)?.label ?? null;
  const session = !!req.cookies.get("__Host-bn_session")?.value;
  return NextResponse.json({ labels, current, session_overrides: session, synthetic: true }, { headers: NO_STORE });
}

export async function POST(req: NextRequest) {
  if (sessionOnly()) return new NextResponse(null, { status: 404, headers: NO_STORE });
  if (!sameOrigin(req)) {
    return NextResponse.json({ error_code: "ORIGIN_REQUIRED", message: "Same-origin request required.", correlation_id: crypto.randomUUID(), retryable: false, details: null }, { status: 403, headers: NO_STORE });
  }
  let label: unknown = null;
  try {
    const body: unknown = await req.json();
    label = body && typeof body === "object" ? (body as Record<string, unknown>).label : null;
  } catch {
    label = null;
  }
  if (!isValidLabel(label)) {
    return NextResponse.json({ error_code: "VALIDATION_FAILED", message: "Unknown sandbox principal.", correlation_id: crypto.randomUUID(), retryable: false, details: null }, { status: 422, headers: NO_STORE });
  }
  const res = NextResponse.json({ labels: [...configuredPrincipals().keys()], current: label, session_overrides: !!req.cookies.get("__Host-bn_session")?.value, synthetic: true }, { headers: NO_STORE });
  res.cookies.set(DEV_PRINCIPAL_COOKIE, label, { httpOnly: true, sameSite: "strict", path: "/", maxAge: 60 * 60 * 12 });
  return res;
}

export const dynamic = "force-dynamic";
