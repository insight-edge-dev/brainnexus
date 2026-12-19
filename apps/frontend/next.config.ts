import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  // Optional alternate build directory so a new build can be verified while another build is being served.
  distDir: process.env.BN_NEXT_DIST_DIR || ".next",
  // Container builds only (apps/frontend/Dockerfile sets BN_NEXT_OUTPUT=standalone): a self-contained server.js.
  // Local `next start` (./dev.sh) keeps the default output.
  ...(process.env.BN_NEXT_OUTPUT === "standalone" ? { output: "standalone" as const } : {}),
};

export default nextConfig;
