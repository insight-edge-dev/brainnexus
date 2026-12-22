#!/usr/bin/env bash
# Image SBOM + licence inventory (Mission 39 lane I; sandbox). Same offline pattern as image_scan.sh: `docker save`,
# then the SAME digest-pinned Trivy container reads the tarball (no registry login, no upload). Writes per image:
#   <name>.cdx.json       CycloneDX SBOM of the image (OS packages + language packages)
#   <name>.licenses.json  Trivy licence scan (severity = Trivy's licence category)
# and prints a licence summary. Language packages are classified with tools/ci/license_policy.json (same policy as
# tools/ci/sbom.py): strong copyleft / unknown = FLAG (exit 1 unless accepted by a named reviewer in
# license_review.json, ecosystem "image"); weak copyleft = REVIEW. Debian OS packages are listed for review (their
# copyright files name GPL/LGPL for auxiliary files; expected for a Debian base) and never fail the run. Never silent.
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
TOOLS="$ROOT/tools/ci"; command -v cygpath >/dev/null 2>&1 && TOOLS="$(cygpath -m "$TOOLS")"
REVIEW="$TOOLS/license_review.json"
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
  "$PY" -I - "$out/$name.cdx.json" "$out/$name.licenses.json" "$img" "$REVIEW" "${BN_SBOM_LICENSE_FAIL:-1}" "$TOOLS" <<'EOF' || rc=1
import collections, importlib.util, json, sys
cdx, lic, img, review, fail, tools = sys.argv[1:7]
spec = importlib.util.spec_from_file_location("bn_sbom", f"{tools}/sbom.py")
sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb)
policy = json.load(open(f"{tools}/license_policy.json", encoding="utf-8"))["spdx"]
bom = json.load(open(cdx, encoding="utf-8"))
comps = bom.get("components") or []
kinds = collections.Counter((c.get("purl") or "pkg:none/").split(":", 1)[1].split("/", 1)[0] for c in comps)
print(f"== {img}: CycloneDX {bom.get('specVersion')} with {len(comps)} components ("
      + ", ".join(f"{k}={n}" for k, n in kinds.most_common()) + ")")
accepted = {(e.get("ecosystem"), e.get("name")) for e in json.load(open(review, encoding="utf-8")).get("entries", [])
            if e.get("decision") == "accepted" and (e.get("reviewer") or "").strip()
            and not str(e.get("reviewer")).upper().startswith(("PENDING", "HELD", "TBD"))}
d = json.load(open(lic, encoding="utf-8"))
os_cat, flags, reviews = collections.Counter(), {}, {}
for r in d.get("Results") or []:
    for l in r.get("Licenses") or []:
        pkg, name = l.get("PkgName"), l.get("Name")
        if not l.get("FilePath"):
            # Debian OS package: its copyright file lists licences of all its files (tools, docs, tests); a
            # GPL/LGPL entry there is expected for a Debian base. Listed for the T01 licence review, never silent.
            os_cat[l.get("Category")] += 1
            if l.get("Category") in ("restricted", "forbidden", "reciprocal", "unknown"):
                reviews.setdefault(("os", pkg), set()).add(name)
            continue
        cat = sb.classify(name, policy)  # language package: same policy as the lockfile inventory
        if ("image", pkg) in accepted:
            continue
        if cat in ("strong-copyleft", "unknown"):
            flags.setdefault(pkg, set()).add(f"{name} ({cat}; {l.get('FilePath')})")
        elif cat == "weak-copyleft":
            reviews.setdefault(("lang", pkg), set()).add(name)
print(f"  OS package licence entries by Trivy category: {dict(os_cat)}")
for (kind, pkg), names in sorted(reviews.items()):
    print(f"  REVIEW [{kind}] {pkg}: {', '.join(sorted(names))}")
for pkg, names in sorted(flags.items()):
    print(f"  FLAG   [lang] {pkg}: {', '.join(sorted(names))}")
print(f"  image licence policy: {'FAIL' if flags else 'PASS'} ({len(flags)} language packages flagged, "
      f"{sum(1 for k in reviews if k[0] == 'lang')} language + {sum(1 for k in reviews if k[0] == 'os')} OS packages for review)")
sys.exit(1 if (flags and fail != "0") else 0)
EOF
done
exit $rc
