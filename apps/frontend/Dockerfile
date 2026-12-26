# syntax=docker/dockerfile:1
# BRAIN NEXUS console (Next.js) image. Build from the REPOSITORY ROOT (root .dockerignore allowlist applies):
#   docker build -f apps/frontend/Dockerfile -t brain-nexus-frontend:<git-sha> .
# Secrets: none at build time. The backend token (BN_SANDBOX_API_TOKEN) and base URL are read server-side by the
# BFF route at runtime; no NEXT_PUBLIC_* variable may ever hold a secret (they are inlined into the bundle).
# Base image pinned by registry (multi-arch index) digest, resolved 2026-12-20 from the local pull (B9-6); refresh
# deliberately and rescan with tools/ci/image_scan.sh (docs/operations/SECURITY_VERIFICATION.md). T01 image lock stays REVIEW_PENDING.
# Mission 37 lane A1: build stages on Debian 13 (node:24-trixie-slim, same glibc as the runtime); the runtime is
# distroless Node 24 on Debian 13 (no shell, no package manager, no npm): Trivy 0 CRITICAL / 0 HIGH, where the
# Debian 12 slim runtime had 1 CRITICAL (zlib minizip CVE-2023-45853) + 9 HIGH (SECURITY_VERIFICATION.md).
ARG NODE_IMAGE=node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6
ARG RUNTIME_IMAGE=gcr.io/distroless/nodejs24-debian13:nonroot@sha256:5fdb66b60fd1637afb585b529db7d4a3c58df77d6deecae93e6fb918844497fe

FROM ${NODE_IMAGE} AS deps
WORKDIR /app
COPY apps/frontend/package.json apps/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM ${NODE_IMAGE} AS build
# BN_BUILD_PROFILE=production is inlined into the server bundle (next.config.ts env): the image's auth guard can
# never be relaxed at runtime (Mission 38, K-S1).
ENV NEXT_TELEMETRY_DISABLED=1 BN_NEXT_OUTPUT=standalone BN_BUILD_PROFILE=production
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY apps/frontend/ ./
RUN npx next build

FROM ${RUNTIME_IMAGE} AS runtime
# BN_ENV=production fails closed when the image is started outside infra/deploy/compose.yml (K-S1); the startup
# guard (instrumentation.ts) exits if it is overridden to a development mode or dev credentials are injected.
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000 BN_ENV=production
# Distroless ships only node (/nodejs/bin/node, the image ENTRYPOINT): there is no npm, npx, corepack or yarn to remove
# (FM-7 removed them from the old Debian runtime) and no shell, so the image has no RUN step.
WORKDIR /app
# uid/gid 1000 as before (the deploy compose tmpfs for /app/.next/cache is uid=1000); numeric, so no passwd entry needed.
COPY --from=build --chown=1000:1000 /app/.next/standalone ./
COPY --from=build --chown=1000:1000 /app/.next/static ./.next/static
USER 1000:1000
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["/nodejs/bin/node", "-e", "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
# node receives SIGTERM directly (exec-form ENTRYPOINT /nodejs/bin/node) and the Next server shuts down gracefully.
CMD ["server.js"]
