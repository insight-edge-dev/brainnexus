# syntax=docker/dockerfile:1
# BRAIN NEXUS backend image: API (+ in-process Temporal worker), migrations job, workers and the independent watchdog
# (same image, different command). Build from the REPOSITORY ROOT so the root .dockerignore (allowlist) applies:
#   docker build -f apps/backend/Dockerfile -t brain-nexus-backend:<git-sha> .
#   docker build -f apps/backend/Dockerfile --target media -t brain-nexus-media:<git-sha> .    (worker-media: it renders)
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
# --- media image only (every download is checked against its sha256 or the lockfile; packages come from one snapshot day)
ARG NODE_IMAGE=node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6
ARG DEBIAN_SNAPSHOT=20261226T023110Z
ARG FFMPEG_VERSION=9.0.3
ARG FFMPEG_SHA256=ca9648b3add91f598ae8fecdddc18d8e58adc210efff22fd14a3ed39664aa7da
ARG CHROMIUM_REVISION=1260
ARG CHROMIUM_VERSION=161.0.8219.4
ARG CHROMIUM_SHA256=5a72bbd73f9031eaca95a604d8e0c2a88286bf35109f2036928ca28c0152a430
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
    /out/var/lib/brainnexus/media /out/var/lib/brainnexus/production-runs /out/var/lib/brainnexus/generation && printf 'production\n' > /out/etc/brain-nexus/image-profile \
 && chmod 0444 /out/etc/brain-nexus/image-profile && chown -R 10001:10001 /out/var/lib/brainnexus && chmod 0700 /out/var/lib/brainnexus/tombstones \
    /out/var/lib/brainnexus/media /out/var/lib/brainnexus/production-runs /out/var/lib/brainnexus/generation
# Bytecode of the application: the server's filesystem is read-only, so without it every start compiles everything again.
COPY apps/backend/src ./src
COPY apps/backend/scripts ./scripts
RUN python -m compileall -q --invalidation-mode unchecked-hash src scripts
# ---- media image (deployment gap B2): the same application plus FFmpeg, Node, Playwright's Chromium and the layout fonts.
# Debian slim instead of distroless: Chromium needs about 60 system libraries. Only worker-media runs it; it has no secret,
# no database and no way out. FFmpeg is built without GPL or nonfree parts and encodes H.264 with OpenH264 (BSD). That is
# option A of docs/sandbox/B8_C_ffmpeg_licensing.md so that the worker can render; the licence decision D-9 stays with the
# owner (H.264 patent fees included), and BN_FFMPEG_PATH / BN_MEDIA_H264_ENCODERS change it without a code change.
FROM ${PYTHON_IMAGE} AS media-base
ARG DEBIAN_SNAPSHOT
# The signed package lists are those of one day in Debian's archive, so versions and checksums are fixed. The files come from
# the fast mirror while it still has them, else from the archive; apt compares both with the lists.
RUN set -e; rm -f /etc/apt/sources.list.d/* /etc/apt/sources.list; \
    for a in debian debian-security; do \
      printf 'http://snapshot.debian.org/archive/%s/%s/\tpriority:2\nhttp://deb.debian.org/%s/\tpriority:1 type:deb\n' \
        "$a" "$DEBIAN_SNAPSHOT" "$a" > "/etc/apt/mirrors-$a"; done; \
    for a in "debian trixie" "debian trixie-updates" "debian-security trixie-security"; do set -- $a; \
      echo "deb [check-valid-until=no signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] mirror+file:/etc/apt/mirrors-$1 $2 main"; \
    done > /etc/apt/sources.list; \
    printf 'Acquire::Retries "8";\nAcquire::http::Timeout "60";\n' > /etc/apt/apt.conf.d/80snapshot; \
    apt-get update; apt-get install -y --no-install-recommends fontconfig fonts-liberation \
      libass9 libfontconfig1 libfreetype6 libharfbuzz0b libopenh264-8 libopus0 libvpx9 zlib1g \
      libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 libcups2t64 libdbus-1-3 libdrm2 libgbm1 \
      libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 \
      libxkbcommon0 libxrandr2; \
    rm -rf /var/lib/apt/lists/*; fc-cache -f

FROM scratch AS ffmpeg-src
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256
ADD --checksum=sha256:${FFMPEG_SHA256} https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz /

FROM scratch AS chromium-src
ARG CHROMIUM_VERSION
ARG CHROMIUM_SHA256
ADD --checksum=sha256:${CHROMIUM_SHA256} https://cdn.playwright.dev/builds/cft/${CHROMIUM_VERSION}/linux64/chrome-headless-shell-linux64.zip /

FROM media-base AS ffmpeg-build
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256
ARG BUILD_JOBS=2
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev make nasm pkg-config xz-utils libass-dev \
      libfontconfig-dev libfreetype-dev libharfbuzz-dev libopenh264-dev libopus-dev libvpx-dev zlib1g-dev
COPY --from=ffmpeg-src / /src/
# shared libraries, no network code, no devices but the test sources; the source goes along with the binary (LGPL)
RUN set -e; cd /src; echo "$FFMPEG_SHA256  ffmpeg-$FFMPEG_VERSION.tar.xz" | sha256sum -c -; tar xJf "ffmpeg-$FFMPEG_VERSION.tar.xz"; \
    cd "ffmpeg-$FFMPEG_VERSION"; \
    ./configure --prefix=/opt/ffmpeg --enable-shared --disable-static --enable-rpath --disable-doc --disable-debug --disable-ffplay \
      --disable-network --disable-autodetect --disable-devices --enable-indev=lavfi --enable-zlib --enable-libass --enable-libfontconfig \
      --enable-libfreetype --enable-libharfbuzz --enable-libopenh264 --enable-libopus --enable-libvpx; \
    make -j"$BUILD_JOBS"; make install; rm -rf /opt/ffmpeg/include /opt/ffmpeg/lib/pkgconfig /opt/ffmpeg/share; \
    mkdir -p /opt/ffmpeg/source; cp COPYING.LGPLv2.1 LICENSE.md "/src/ffmpeg-$FFMPEG_VERSION.tar.xz" /opt/ffmpeg/source/; \
    /opt/ffmpeg/bin/ffmpeg -hide_banner -version | tee /opt/ffmpeg/source/BUILD.txt; ! grep -Eq -- '--enable-(gpl|nonfree)' /opt/ffmpeg/source/BUILD.txt

# Playwright and the Geist font files in the versions of the frontend's lockfile, checked against its integrity values
FROM ${NODE_IMAGE} AS media-node
ARG CHROMIUM_REVISION
ARG CHROMIUM_VERSION
COPY apps/frontend/package-lock.json /lock/
RUN node - <<'JS'
const fs = require('fs'), { createHash } = require('crypto'), { execFileSync } = require('child_process');
const lock = JSON.parse(fs.readFileSync('/lock/package-lock.json', 'utf8')).packages;
const get = async (url) => { for (let i = 1; ; i++) try { const r = await fetch(url); if (!r.ok) throw Error(`${r.status}`);
  return Buffer.from(await r.arrayBuffer()); } catch (e) { if (i === 5) throw e; } };
const unpack = async (name, dest, only = []) => {
  const { resolved, integrity } = lock[`node_modules/${name}`], [alg, want] = integrity.split('-');
  const tgz = await get(resolved);
  if (createHash(alg).update(tgz).digest('base64') !== want) throw Error(`${name}: integrity`);
  fs.writeFileSync('/tmp/p.tgz', tgz); fs.mkdirSync(dest, { recursive: true });
  execFileSync('tar', ['xzf', '/tmp/p.tgz', '-C', dest, '--strip-components=1', '--no-same-owner', ...only.map((f) => `package/${f}`)]);
};
(async () => {
  for (const p of ['playwright', 'playwright-core']) await unpack(p, `/out/node_modules/${p}`);
  await unpack('next', '/out/apps/frontend/node_modules/next', ['license.md', 'dist/compiled/@vercel/og/Geist-Regular.ttf',
    'dist/next-devtools/server/font/geist-latin.woff2', 'dist/next-devtools/server/font/geist-latin-ext.woff2']);
  const b = JSON.parse(fs.readFileSync('/out/node_modules/playwright-core/browsers.json', 'utf8')).browsers
    .find((x) => x.name === 'chromium-headless-shell');
  if (b.revision !== process.env.CHROMIUM_REVISION || b.browserVersion !== process.env.CHROMIUM_VERSION)
    throw Error(`Playwright wants Chromium ${b.revision} (${b.browserVersion}): update CHROMIUM_* and its sha256`);
})();
JS

FROM media-base AS media-chromium
ARG CHROMIUM_REVISION
COPY --from=chromium-src / /src/
RUN set -e; d="/opt/ms-playwright/chromium_headless_shell-$CHROMIUM_REVISION"; mkdir -p "$d"; python -m zipfile -e /src/*.zip "$d"; \
    cd "$d/chrome-headless-shell-linux64"; chmod 0755 chrome-headless-shell; touch "$d/INSTALLATION_COMPLETE"; \
    ! ldd ./chrome-headless-shell | grep 'not found'

FROM media-base AS media
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip /usr/local/lib/python3.12/site-packages/pip-* /usr/local/bin/pip*
COPY --from=media-node /usr/local/bin/node /usr/local/bin/node
COPY --from=media-node /out/ /app/
COPY --from=media-chromium /opt/ms-playwright /opt/ms-playwright
COPY --from=ffmpeg-build /opt/ffmpeg /opt/ffmpeg
COPY --from=build /out/etc/brain-nexus /etc/brain-nexus
COPY --from=build /out/var/lib/brainnexus /var/lib/brainnexus
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin \
    BN_ENV=production BN_FFMPEG_PATH=/opt/ffmpeg/bin/ffmpeg BN_MEDIA_FFMPEG_LICENSE_POLICY=lgpl_only \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/src ./src
COPY --from=build /app/scripts ./scripts
USER 10001:10001
# the build fails when the engine would not find its encoder, its browser or its fonts here
RUN ["python", "-m", "brain_nexus.media.render.selfcheck"]
EXPOSE 8091
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8091/livez', timeout=3).status == 200 else 1)"]
CMD ["python", "-m", "brain_nexus.workflows.worker_main", "run", "--role", "media", "--health-host", "0.0.0.0"]

# ---- API image (the default target: keep it last)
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
# --no-proxy-headers: X-Forwarded-For is judged in one place only, by its trusted peers (core.rate_limit; Mission 45).
CMD ["/app/.venv/bin/uvicorn", "brain_nexus.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--timeout-graceful-shutdown", "20", "--no-server-header"]
