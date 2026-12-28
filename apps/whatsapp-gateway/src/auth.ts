/**
 * Service-to-service authentication (backend -> gateway). Every request carries:
 *   x-bn-timestamp: unix milliseconds; x-bn-nonce: 16-64 chars [A-Za-z0-9_-]; x-bn-signature: hex HMAC-SHA256
 * over the canonical string  "bn-wa-v1\n" + METHOD + "\n" + PATH(with query) + "\n" + timestamp + "\n" + nonce + "\n"
 * + sha256hex(body). The Python bridge (publishing/whatsapp/signing.py) builds the identical string; a shared test
 * vector pins both. Clock skew window +-30 s; a nonce is accepted once within 2x the window (replay refused).
 */
import { createHash, createHmac, timingSafeEqual } from "node:crypto";

export const SKEW_MS = 30_000;
const NONCE_RE = /^[A-Za-z0-9_-]{16,64}$/;

export function canonical(method: string, path: string, timestamp: string, nonce: string, body: Buffer): string {
  const bodySha = createHash("sha256").update(body).digest("hex");
  return ["bn-wa-v1", method.toUpperCase(), path, timestamp, nonce, bodySha].join("\n");
}

export function sign(secret: Buffer, method: string, path: string, timestamp: string, nonce: string,
                     body: Buffer): string {
  return createHmac("sha256", secret).update(canonical(method, path, timestamp, nonce, body)).digest("hex");
}

export type AuthFailure = "AUTH_MISSING" | "AUTH_TIMESTAMP_SKEW" | "AUTH_NONCE_INVALID" | "AUTH_REPLAY" |
  "AUTH_SIGNATURE_INVALID";

export class ReplayGuard {
  private readonly seen = new Map<string, number>();
  private readonly maxEntries: number;
  private readonly now: () => number;
  constructor(now: () => number = Date.now, maxEntries = 100_000) {
    this.now = now;
    this.maxEntries = maxEntries;
  }

  /** true when the nonce is fresh (and records it); false on replay. */
  accept(nonce: string): boolean {
    const t = this.now();
    for (const [n, exp] of this.seen) { // insertion order == expiry order (constant TTL)
      if (exp > t) break;
      this.seen.delete(n);
    }
    if (this.seen.has(nonce)) return false;
    if (this.seen.size >= this.maxEntries) return false; // fail closed under a nonce flood
    this.seen.set(nonce, t + 2 * SKEW_MS);
    return true;
  }
}

export interface SignedHeaders {
  timestamp: string | undefined;
  nonce: string | undefined;
  signature: string | undefined;
}

export function verify(secret: Buffer, guard: ReplayGuard, method: string, path: string, h: SignedHeaders,
                       body: Buffer, now: number = Date.now()): AuthFailure | null {
  if (!h.timestamp || !h.nonce || !h.signature) return "AUTH_MISSING";
  if (!/^[0-9]{10,16}$/.test(h.timestamp) || Math.abs(now - Number(h.timestamp)) > SKEW_MS) {
    return "AUTH_TIMESTAMP_SKEW";
  }
  if (!NONCE_RE.test(h.nonce)) return "AUTH_NONCE_INVALID";
  if (!/^[0-9a-f]{64}$/.test(h.signature)) return "AUTH_SIGNATURE_INVALID";
  const want = Buffer.from(sign(secret, method, path, h.timestamp, h.nonce, body), "hex");
  const got = Buffer.from(h.signature, "hex");
  if (want.length !== got.length || !timingSafeEqual(want, got)) return "AUTH_SIGNATURE_INVALID";
  // the nonce is consumed only after a valid signature (an attacker cannot burn legitimate nonces)
  if (!guard.accept(h.nonce)) return "AUTH_REPLAY";
  return null;
}
