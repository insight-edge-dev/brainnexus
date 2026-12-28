/**
 * Optional endpoints: a GET whose absence (HTTP 404 or 405 from the backend) is a normal, honestly reported state
 * rather than an error. Any other failure still throws and becomes the page's connection error.
 */
import { SandboxApiError, sandboxGet } from "./sandbox-client";

export type Optional<T> = { available: true; data: T } | { available: false; reason: string };

/**
 * Only a route-level 404/405 (the framework's plain `{"detail": ...}` body, which has no structured error_code) means
 * "endpoint absent". A structured domain error such as NOT_FOUND ("brand not found") stays an error.
 */
export function absentReason(e: unknown, what: string): string | null {
  if (e instanceof SandboxApiError && (e.status === 404 || e.status === 405) && e.errorCode === `HTTP_${e.status}`) {
    return `The server does not offer it: ${what} (code ${e.status})`;
  }
  return null;
}

export async function optionalGet<T>(path: string, what: string, fetchImpl: typeof fetch = fetch): Promise<Optional<T>> {
  try {
    return { available: true, data: await sandboxGet<T>(path, fetchImpl) };
  } catch (e) {
    const reason = absentReason(e, what);
    if (reason) return { available: false, reason };
    throw e;
  }
}
