# syntax=docker/dockerfile:1
# BRAIN NEXUS backend image: API (+ in-process Temporal worker), migrations job, workers and the independent watchdog
# (same image, different command). Build from the REPOSITORY ROOT so the root .dockerignore (allowlist) applies:
#   docker build -f apps/backend/Dockerfile -t brain-nexus-backend:<git-sha> .
# No secret is ever copied or baked in: configuration is injected at runtime (docs/operations/CONFIGURATION.md).
# Mission 39 lane I: ADOPTED from the Mission 38 evaluation. Runtime on distroless cc-debian13 (no shell, no package
# manager) with the same CPython 3.12 build and locked venv as before. The interpreter's and the venv's
# shared-library closure is copied in and each copied library's Debian package is registered in
# /var/lib/dpkg/status.d so scanners still see it. Evidence (smoke, auth check, D1, topology up-check, Trivy 51 -> 10
# HIGH): docs/operations/SECURITY_VERIFICATION.md (Mission 39 lane I). Every service runs a Python argv (no `sh -c`).
# Debugging: there is no shell in the container; use a debug sidecar (docs/operations/MONITORING.md section 7).
# Rollback: docs/operations/evaluations/backend-slim-trixie.Dockerfile (the previous Debian 13 slim image).
# Base images pinned by digest (B9-6); refresh deliberately: re-resolve, rebuild, rescan (tools/ci/image_scan.sh).
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9
ARG RUNTIME_IMAGE=gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY apps/backend/pyproject.toml apps/backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip /usr/local/lib/python3.12/site-packages/pip-* /usr/local/bin/pip* /usr/local/bin/uv \
 && rm -f /usr/local/lib/python3.12/lib-dynload/readline.*.so /usr/local/lib/python3.12/lib-dynload/_curses*.so
# shared-library closure of the interpreter, its extension modules and every native module in the venv
# (under the resolved directory: /lib is a link to usr/lib in the runtime base, and a folder cannot be copied onto a link)
RUN set -e; mkdir -p /out; \
    find /usr/local/bin/python3.12 /usr/local/lib -name '*.so*' -o -name python3.12 -type f | sort -u > /tmp/objs; \
    find /app/.venv -name '*.so*' -type f >> /tmp/objs; \
    xargs -a /tmp/objs ldd 2>/dev/null | awk '/=> \//{print $3}' | sort -u > /tmp/libs; \
    for l in $(cat /tmp/libs); do case "$l" in /usr/local/*|/app/*) continue;; esac; \
      r="$(readlink -f "$l")"; t="$(readlink -f "$(dirname "$l")")/$(basename "$l")"; \
      mkdir -p "/out$(dirname "$t")" "/out$(dirname "$r")"; cp -an "$r" "/out$r"; [ "$r" = "$t" ] || ln -sf "$r" "/out$t"; done; \
    cat /tmp/libs > /out/LIBS.txt; \
    mkdir -p /out/var/lib/dpkg/status.d; \
    for l in $(cat /tmp/libs); do case "$l" in /usr/local/*|/app/*) continue;; esac; \
      pkg="$(dpkg -S "$(readlink -f "$l")" 2>/dev/null | head -1 | cut -d: -f1)"; [ -n "$pkg" ] || pkg="$(dpkg -S "$l" 2>/dev/null | head -1 | cut -d: -f1)"; \
      [ -n "$pkg" ] && dpkg-query -s "$pkg" > "/out/var/lib/dpkg/status.d/$pkg" || true; done; \
    ls /out/var/lib/dpkg/status.d > /out/PKGS.txt
RUN mkdir -p /out/etc/brain-nexus /out/var/lib/brainnexus/tombstones /out/var/lib/brainnexus/watchdog \
    /out/var/lib/brainnexus/media /out/var/lib/brainnexus/production-runs && printf 'production\n' > /out/etc/brain-nexus/image-profile \
 && chmod 0444 /out/etc/brain-nexus/image-profile && chown -R 10001:10001 /out/var/lib/brainnexus && chmod 0700 /out/var/lib/brainnexus/tombstones \
    /out/var/lib/brainnexus/media /out/var/lib/brainnexus/production-runs
# Bytecode of the application: the server's filesystem is read-only, so without it every start compiles everything again.
COPY apps/backend/src ./src
COPY apps/backend/scripts ./scripts
RUN python -m compileall -q --invalidation-mode unchecked-hash src scripts
FROM ${RUNTIME_IMAGE} AS runtime
COPY --from=build /usr/local /usr/local
COPY --from=build /out/ /
# numeric non-root user (no /etc/passwd entry needed); same uid as apps/backend/Dockerfile
ENV HOME=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin \
    BN_ENV=production LD_LIBRARY_PATH=/usr/local/lib
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY apps/backend/alembic.ini ./alembic.ini
COPY apps/backend/migrations ./migrations
COPY --from=build /app/src ./src
COPY --from=build /app/scripts ./scripts
COPY infra/watchdog ./infra/watchdog
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/livez', timeout=2).status == 200 else 1)"]
CMD ["/app/.venv/bin/uvicorn", "brain_nexus.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "20", "--no-server-header"]
