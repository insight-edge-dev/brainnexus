#!/usr/bin/env bash
# Local container vulnerability scan (FM-7). No account, no login, no upload: the image is exported with
# `docker save` and scanned OFFLINE by a digest-pinned Trivy container; only Trivy's public vulnerability database is
# downloaded (cached in the docker volume bn-trivy-cache). Exit 1 when a FIXABLE HIGH/CRITICAL finding exists
# (unfixed OS findings are reported, not failed: they have no Debian fix yet; see SECURITY_VERIFICATION.md).
#   tools/ci/image_scan.sh brain-nexus-backend:<tag> [brain-nexus-frontend:<tag> ...]
# Env: BN_SCAN_OUT=<dir> keeps the JSON reports (default: a temp dir, removed).
set -euo pipefail
TRIVY_IMAGE="aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
[ $# -ge 1 ] || { echo "usage: $0 IMAGE [IMAGE ...]" >&2; exit 2; }
out="${BN_SCAN_OUT:-}"; cleanup=0
if [ -z "$out" ]; then out="$(mktemp -d)"; cleanup=1; fi
mkdir -p "$out"; trap '[ $cleanup -eq 1 ] && rm -rf "$out"; rm -f "$out"/*.tar' EXIT
w="$out"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$out")"
# Mission 38 lane H: first interpreter that actually runs (Windows `python3` may be the Microsoft Store alias).
PY=""; for _c in "${BN_PYTHON:-}" python3 python; do
  [ -n "$_c" ] && command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys' >/dev/null 2>&1 && { PY="$_c"; break; }
done; [ -n "$PY" ] || { echo "no working python (set BN_PYTHON)" >&2; exit 2; }
IGNORE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; command -v cygpath >/dev/null 2>&1 && IGNORE_DIR="$(cygpath -m "$IGNORE_DIR")"
rc=0
for img in "$@"; do
  name="$(printf '%s' "$img" | tr '/:@' '___')"
  docker save -o "$out/$name.tar" "$img"
  MSYS_NO_PATHCONV=1 docker run --rm --network bridge -v bn-trivy-cache:/root/.cache/trivy -v "$w:/scan" \
    -v "$IGNORE_DIR:/cfg:ro" "$TRIVY_IMAGE" image --ignorefile /cfg/trivyignore --input "/scan/$name.tar" --scanners vuln --timeout 30m --format json --output "/scan/$name.json" --quiet
  rm -f "$out/$name.tar"
  "$PY" -I - "$out/$name.json" "$img" <<'EOF' || rc=1
import collections, json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
bad = 0
print(f"== {sys.argv[2]} ({(d.get('Metadata') or {}).get('OS')})")
for r in d.get("Results", []):
    vs = r.get("Vulnerabilities") or []
    sev = collections.Counter(v["Severity"] for v in vs)
    fixable = [v for v in vs if v.get("FixedVersion")]
    print(f"  {r['Target']} [{r.get('Type')}]: {len(vs)} findings {dict(sev)}; fixable {len(fixable)}")
    for v in fixable:
        if v["Severity"] in ("HIGH", "CRITICAL"):
            bad += 1
            print(f"    FIXABLE {v['Severity']} {v['VulnerabilityID']} {v['PkgName']} {v['InstalledVersion']} -> "
                  f"{v['FixedVersion']} ({v.get('PkgPath') or ''})")
sys.exit(1 if bad else 0)
EOF
done
exit $rc
