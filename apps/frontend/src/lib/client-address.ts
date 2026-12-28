import { isIP } from "node:net";

/**
 * The visitor's address for the backend's rate limit (Mission 45). Without it every visitor who is not signed in counts as
 * this server, and one of them can use up the allowance of all.
 *
 * - Only with BN_TRUST_PROXY_CLIENT_ADDRESS=1 (server-only), which the deployment sets where nothing but the TLS proxy can
 *   reach this server (infra/deploy/compose.yml). Without it, X-Forwarded-For is whatever a browser wrote: nothing is sent.
 * - Then only the last entry counts: that is the one our own proxy wrote. Entries before it come from outside.
 * - One checked address goes on in a new header. The header that came in is never passed on.
 * The backend takes it only from its own trusted peers (BN_RATE_LIMIT_TRUSTED_PROXIES).
 */
export function clientAddress(forwardedFor: string | null, env: Record<string, string | undefined> = process.env): string | null {
  if (env.BN_TRUST_PROXY_CLIENT_ADDRESS !== "1" || !forwardedFor) return null;
  const last = (forwardedFor.split(",").pop() ?? "").trim();
  return isIP(last) && !last.includes("%") ? last : null;
}

/** Adds the header to a call to the backend, if there is an address to tell. */
export function withClientAddress(headers: Record<string, string>, req: { headers: Headers }): void {
  const ip = clientAddress(req.headers.get("x-forwarded-for"));
  if (ip) headers["X-Forwarded-For"] = ip;
}
