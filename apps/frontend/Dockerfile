# syntax=docker/dockerfile:1
# BRAIN NEXUS console (Next.js) image. Build from the REPOSITORY ROOT (root .dockerignore allowlist applies):
#   docker build -f apps/frontend/Dockerfile -t brain-nexus-frontend:<git-sha> .
# Secrets: none at build time. The backend token (BN_SANDBOX_API_TOKEN) and base URL are read server-side by the
# BFF route at runtime; no NEXT_PUBLIC_* variable may ever hold a secret (they are inlined into the bundle).
# Base image pinned by registry (multi-arch index) digest, resolved 2026-12-20 from the local pull (B9-6); refresh
# deliberately and rescan with tools/ci/image_scan.sh (docs/operations/SECURITY_VERIFICATION.md). T01 image lock stays REVIEW_PENDING.
ARG NODE_IMAGE=node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202

FROM ${NODE_IMAGE} AS deps
WORKDIR /app
COPY apps/frontend/package.json apps/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM ${NODE_IMAGE} AS build
ENV NEXT_TELEMETRY_DISABLED=1 BN_NEXT_OUTPUT=standalone
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY apps/frontend/ ./
RUN npx next build

FROM ${NODE_IMAGE} AS runtime
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
# FM-7: the standalone server needs only `node`. The base image's package managers are removed from the runtime
# stage: its bundled npm carried every fixable Trivy finding (tar, glob, minimatch: 22 HIGH + 6 MEDIUM), and
# yarn/corepack are unused. Debian bookworm is kept (trixie scanned with more HIGH findings; SECURITY_VERIFICATION.md).
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack /opt/yarn-* \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
# node receives SIGTERM directly (exec form) and the Next server shuts down gracefully.
CMD ["node", "server.js"]
