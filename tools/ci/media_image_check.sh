#!/usr/bin/env bash
# Does the media image render? One still and one clip with sound from test fixtures, with the limits worker-media has on the
# server: no network, read-only, uid 10001, no capabilities (deployment gap B2).
#   tools/ci/media_image_check.sh MEDIA_IMAGE [OUTPUT_FOLDER]       BN_MEDIA_CHECK_MEMORY=4g  BN_MEDIA_CHECK_SCRATCH=1536m
# The folder gets still.png, clip.mp4 and proof.json (ffprobe, times, highest memory use). They are marked TEST FIXTURE.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; IMG="${1:?usage: $0 MEDIA_IMAGE [OUTPUT_FOLDER]}"
MEM="${BN_MEDIA_CHECK_MEMORY:-4g}"
export MSYS_NO_PATHCONV=1
command -v cygpath >/dev/null 2>&1 && ROOT="$(cygpath -m "$ROOT")"
c="bn-media-check-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')"
trap 'docker rm -f -v "$c" >/dev/null 2>&1 || true' EXIT
docker run --name "$c" --network none -v /out --user 0:0 --entrypoint chown "$IMG" 10001:10001 /out  # holds the output volume
rc=0
docker run --rm --volumes-from "$c" --network none --read-only --tmpfs "/tmp:size=${BN_MEDIA_CHECK_SCRATCH:-1536m}" \
  --cap-drop ALL --security-opt no-new-privileges:true --memory "$MEM" --memory-swap "$MEM" --cpus 2 --pids-limit 512 \
  -v "$ROOT/tools/ci/media_render_proof.py:/proof/media_render_proof.py:ro" \
  -v "$ROOT/apps/backend/src/brain_nexus/tests/m44_media.py:/proof/m44_media.py:ro" \
  "$IMG" python /proof/media_render_proof.py /out || rc=$?
if [ -n "${2:-}" ]; then mkdir -p "$2"; docker cp "$c:/out/." "$2" >/dev/null; fi
[ "$rc" = 0 ] || { echo "media image: FAILED ($rc)" >&2; exit 1; }
echo "media image: OK"
