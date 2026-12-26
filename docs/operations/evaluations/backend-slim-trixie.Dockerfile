# syntax=docker/dockerfile:1
# SUPERSEDED (Mission 39 lane I): the previous apps/backend/Dockerfile (Debian 13 slim runtime, has a shell), kept as
# the ROLLBACK reference for the distroless adoption. Not used by any build, CI job or deploy template. To roll back:
#   git show <commit-before-adoption>:apps/backend/Dockerfile > apps/backend/Dockerfile   (or copy this file back)
# BRAIN NEXUS backend image: API (+ in-process Temporal worker), migrations job and the independent watchdog
# (same image, different command). Build from the REPOSITORY ROOT so the root .dockerignore (allowlist) applies:
#   docker build -f apps/backend/Dockerfile -t brain-nexus-backend:<git-sha> .
# No secret is ever copied or baked in: configuration is injected at runtime (docs/operations/CONFIGURATION.md).
# Base images are pinned by registry (multi-arch index) digest, resolved 2026-12-20 from the local pull via
# `docker image inspect -f '{{.RepoDigests}}'` (B9-6). Refresh deliberately (security updates): re-resolve, rebuild,
# rescan (Trivy, `tools/ci/image_scan.sh`), record in docs/operations/SECURITY_VERIFICATION.md. T01 image lock stays REVIEW_PENDING.
# FM-7 (2026-12-21): Debian 13 (trixie) slim instead of 12 (bookworm): Trivy 0.77.0 scan of the built image
# 383 -> ~200 OS findings, CRITICAL 2 -> 0, HIGH 77 -> ~51; none of the remainder has a Debian fix yet
# (docs/operations/SECURITY_VERIFICATION.md). Same CPython 3.12 line; manylinux wheels unchanged.
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9

FROM ${UV_IMAGE} AS uv

# ---- build: resolve the locked dependency set into /app/.venv (no dev group) ---------------------------------
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY apps/backend/pyproject.toml apps/backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- runtime: no build tools, no uv, non-root ----------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src PATH=/app/.venv/bin:$PATH \
    BN_ENV=production
# No package manager for Python at runtime: the base image's pip (6 advisories, unused) is removed; the app's
# dependencies live in /app/.venv (built with uv, no pip). OS packages: no apt upgrade (no Debian fix pending;
# a moving upgrade would make the pinned build non-reproducible).
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip /usr/local/lib/python3.12/site-packages/pip-* \
           /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.12 \
 && groupadd --system --gid 10001 brainnexus \
 && useradd --system --uid 10001 --gid brainnexus --home-dir /app --shell /usr/sbin/nologin brainnexus \
 && mkdir -p /var/lib/brainnexus/tombstones /var/lib/brainnexus/watchdog /var/lib/brainnexus/media /var/lib/brainnexus/production-runs /var/lib/brainnexus/generation && chown -R brainnexus:brainnexus /var/lib/brainnexus \
 && chmod 0700 /var/lib/brainnexus/tombstones /var/lib/brainnexus/media /var/lib/brainnexus/production-runs /var/lib/brainnexus/generation \
 && mkdir -p /etc/brain-nexus && printf 'production\n' > /etc/brain-nexus/image-profile \
 && chmod 0444 /etc/brain-nexus/image-profile
# ^ Mission 38 (K-S1): root-owned image stamp; config.environment refuses BN_ENV=dev/test in this image.
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY apps/backend/alembic.ini ./alembic.ini
COPY apps/backend/migrations ./migrations
COPY apps/backend/src ./src
COPY apps/backend/scripts ./scripts
COPY infra/watchdog ./infra/watchdog
USER brainnexus:brainnexus
EXPOSE 8000
# Liveness only (never restarts on a dependency outage); orchestrators use /readyz for traffic.
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/livez', timeout=2).status == 200 else 1)"]
# Graceful shutdown: SIGTERM -> uvicorn drains in-flight requests (bounded) before exit.
# --no-proxy-headers: X-Forwarded-For is judged in one place only, by its trusted peers (core.rate_limit; Mission 45).
CMD ["uvicorn", "brain_nexus.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--no-proxy-headers", "--timeout-graceful-shutdown", "20", "--no-server-header"]
