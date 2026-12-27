/**
 * Explicit frontend data modes (server-side only; passed to views as a prop).
 * - "connected-sandbox" (DEFAULT): calls the local FastAPI sandbox backend via
 *   the same-origin BFF proxy. No silent fallback to mock data.
 * - "offline-demo": local synthetic mock data only; the UI shows an offline
 *   demo indicator.
 *   Development and test only (Mission 45): it needs no sign-in, so a server never shows it, whatever is set.
 * Never read credentials in this module; the backend token stays server-only.
 */
import { sessionOnly } from "./dev-principal";

export type ApiMode = "connected-sandbox" | "offline-demo";

export function getApiMode(): ApiMode {
  if (sessionOnly()) return "connected-sandbox";
  const raw = (process.env.BN_API_MODE ?? process.env.NEXT_PUBLIC_BN_API_MODE ?? "").trim().toLowerCase();
  if (raw === "offline-demo" || raw === "mock") return "offline-demo";
  return "connected-sandbox";
}

export function isOfflineDemo(mode: ApiMode): boolean {
  return mode === "offline-demo";
}
