import type { NextConfig } from "next";
import { realpathSync } from "node:fs";
import path from "node:path";

/**
 * Workspace root for Turbopack and output file tracing (Mission 37 lane A1).
 *
 * Lane worktrees often link `node_modules` (a junction/symlink) to another checkout. Turbopack only resolves files
 * inside its root, which by default is this app directory, so a linked `node_modules` outside it fails with
 * "Could not find the Next.js package". When `node_modules` really lives elsewhere, the root becomes the nearest
 * directory containing both this app and the real `node_modules`. With an ordinary `node_modules` nothing changes.
 * BN_NEXT_ROOT overrides the detection. On Windows, two different drives have no common directory: then no root is
 * set and the build must use `next build --webpack` (dev.sh test frontend does this automatically).
 */
export function workspaceRoot(appDir: string = process.cwd()): string | undefined {
  if (process.env.BN_NEXT_ROOT) return path.resolve(process.env.BN_NEXT_ROOT);
  let modules: string;
  let app: string;
  try {
    app = realpathSync(appDir);
    modules = realpathSync(path.join(appDir, "node_modules"));
  } catch {
    return undefined;
  }
  const inside = (dir: string, p: string) => {
    const rel = path.relative(dir, p);
    return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
  };
  if (inside(app, modules)) return undefined;
  let root = app;
  while (!inside(root, modules)) {
    const parent = path.dirname(root);
    if (parent === root) return undefined;
    root = parent;
  }
  // A filesystem root (e.g. "C:\\" or "/") as the workspace would make Turbopack watch the whole disk.
  return path.dirname(root) === root ? undefined : root;
}

const root = workspaceRoot();

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // Mission 38 (K-S1): inlined at build time; the Dockerfile builds with BN_BUILD_PROFILE=production so the image's
  // auth guard cannot be relaxed by a runtime environment variable (src/lib/dev-principal.ts).
  env: { BN_BUILD_PROFILE: process.env.BN_BUILD_PROFILE ?? "" },
  reactStrictMode: true,
  // Optional alternate build directory so a new build can be verified while another build is being served.
  distDir: process.env.BN_NEXT_DIST_DIR || ".next",
  // Container builds only (apps/frontend/Dockerfile sets BN_NEXT_OUTPUT=standalone): a self-contained server.js.
  // Local `next start` (./dev.sh) keeps the default output.
  ...(process.env.BN_NEXT_OUTPUT === "standalone" ? { output: "standalone" as const } : {}),
  ...(root ? { turbopack: { root }, outputFileTracingRoot: root } : {}),
};

export default nextConfig;
