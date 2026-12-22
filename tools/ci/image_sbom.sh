#!/usr/bin/env bash
# Image SBOM + licence inventory (Mission 39 lane I; sandbox). Same offline pattern as image_scan.sh: `docker save`,
# then the SAME digest-pinned Trivy container reads the tarball (no registry login, no upload). Writes per image:
#   <name>.cdx.json       CycloneDX SBOM of the image (OS packages + language packages)
#   <name>.licenses.json  Trivy licence scan (severity = Trivy's licence category)
# and prints a licence summary. Exit 1 when Trivy reports a CRITICAL/HIGH licence finding (forbidden/restricted
# category, e.g. GPL/AGPL in a language package or OS package) that is not in the reviewed list; never silent.
#   tools/ci/image_sbom.sh brain-nexus-backend:<tag> [brain-nexus-frontend:<tag> ...]
# Env: BN_SBOM_OUT=<dir> (default .local/sbom/images, git-ignored). BN_SBOM_LICENSE_FAIL=0 reports only.
set -euo pipefail
TRIVY_IMAGE="aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
[ $# -ge 1 ] || { echo "usage: $0 IMAGE [IMAGE ...]" >&2; exit 2; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
out="${BN_SBOM_OUT:-$ROOT/.local/sbom/images}"; mkdir -p "$out"
trap 'rm -f "$out"/*.tar' EXIT
w="$out"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$out")"
PY=""; for _c in "${BN_PYTHON:-}" python3 python; do
  [ -n "$_c" ] && command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys' >/dev/null 2>&1 && { PY="$_c"; break; }
done; [ -n "$PY" ] || { echo "no working python (set BN_PYTHON)" >&2; exit 2; }
REVIEW="$ROOT/tools/ci/license_review.json"; command -v cygpath >/dev/null 2>&1 && REVIEW="$(cygpath -m "$REVIEW")"
rc=0
for img in "$@"; do
  name="$(printf '%s' "$img" | tr '/:@' '___')"
  docker save -o "$out/$name.tar" "$img"
  MSYS_NO_PATHCONV=1 docker run --rm --network bridge -v bn-trivy-cache:/root/.cache/trivy -v "$w:/scan" \
    "$TRIVY_IMAGE" image --input "/scan/$name.tar" --format cyclonedx --output "/scan/$name.cdx.json" --quiet --timeout 30m
  MSYS_NO_PATHCONV=1 docker run --rm --network bridge -v bn-trivy-cache:/root/.cache/trivy -v "$w:/scan" \
    "$TRIVY_IMAGE" image --input "/scan/$name.tar" --scanners license --license-full=false --format json \
    --output "/scan/$name.licenses.json" --quiet --timeout 30m
  rm -f "$out/$name.tar"
  "$PY" -I - "$out/$name.cdx.json" "$out/$name.licenses.json" "$img" "$REVIEW" "${BN_SBOM_LICENSE_FAIL:-1}" <<'EOF' || rc=1
import collections, json, sys
cdx, lic, img, review, fail = sys.argv[1:6]
bom = json.load(open(cdx, encoding="utf-8"))
comps = bom.get("components") or []
kinds = collections.Counter((c.get("type"), (c.get("purl") or "pkg:?/").split(":", 1)[1].split("/", 1)[0]) for c in comps)
print(f"== {img}: CycloneDX {bom.get('specVersion')} with {len(comps)} components "
      + ", ".join(f"{k[1]}={n}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])))
accepted = {(e.get("ecosystem"), e.get("name")) for e in json.load(open(review, encoding="utf-8")).get("entries", [])
            if e.get("decision") == "accepted" and (e.get("reviewer") or "").strip()}
d = json.load(open(lic, encoding="utf-8"))
sev = collections.Counter(); names = collections.Counter(); bad = []
for r in d.get("Results") or []:
    for l in r.get("Licenses") or []:
        sev[l.get("Severity")] += 1; names[(l.get("Category"), l.get("Name"))] += 1
        if l.get("Severity") in ("CRITICAL", "HIGH") and ("image", l.get("PkgName")) not in accepted:
            bad.append(l)
print(f"  licences by Trivy severity: {dict(sev)}")
for (cat, n), k in sorted(names.items(), key=lambda kv: (str(kv[0][0]), -kv[1])):
    if cat not in ("notice", "unencumbered", "permissive"):
        print(f"    {cat}: {n} x{k}")
seen = set()
for l in bad:
    key = (l.get("PkgName"), l.get("Name"))
    if key in seen:
        continue
    seen.add(key)
    print(f"  FLAG {l.get('Severity')} {l.get('Category')} {l.get('PkgName')}: {l.get('Name')} ({l.get('FilePath') or 'os package'})")
print(f"  image licence policy: {'FLAG ' + str(len(seen)) if seen else 'no CRITICAL/HIGH licence findings'}")
sys.exit(1 if (seen and fail != "0") else 0)
EOF
done
exit $rc
