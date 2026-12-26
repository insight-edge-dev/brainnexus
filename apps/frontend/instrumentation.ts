/**
 * Mission 38 (K-S1): refuse to serve with an unsafe authentication configuration. Runs once when the Node server
 * starts (not during `next build`). Only setting NAMES are logged, never values.
 */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  if (process.env.NEXT_PHASE === "phase-production-build") return;
  const { unsafeAuthConfig } = await import("./src/lib/dev-principal");
  const problems = unsafeAuthConfig(process.env);
  if (problems.length > 0) {
    console.error(`[brain-nexus] refusing to start: unsafe authentication configuration: ${problems.join("; ")}`);
    process.exit(78); // EX_CONFIG
  }
}
