import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  // Optional alternate build directory so a new build can be verified while another build is being served.
  distDir: process.env.BN_NEXT_DIST_DIR || ".next",
};

export default nextConfig;
