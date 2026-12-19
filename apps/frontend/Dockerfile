# syntax=docker/dockerfile:1
# BRAIN NEXUS console (Next.js) image. Build from the REPOSITORY ROOT (root .dockerignore allowlist applies):
#   docker build -f apps/frontend/Dockerfile -t brain-nexus-frontend:<git-sha> .
# Secrets: none at build time. The backend token (BN_SANDBOX_API_TOKEN) and base URL are read server-side by the
# BFF route at runtime; no NEXT_PUBLIC_* variable may ever hold a secret (they are inlined into the bundle).
# Release builds pass a digest-pinned base image (T01 image lock): --build-arg NODE_IMAGE=node:24-bookworm-slim@sha256:<digest>
ARG NODE_IMAGE=node:24-bookworm-slim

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
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
# node receives SIGTERM directly (exec form) and the Next server shuts down gracefully.
CMD ["node", "server.js"]
