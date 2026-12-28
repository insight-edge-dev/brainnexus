#!/bin/sh
# Official RC4 offline verification on native Linux (WSL2 Ubuntu ext4), run as an unprivileged user.
# Runs the EXACT commands from the inner START_HERE.md. Never edits reference scripts.
# Usage: sh linux_official_verify.sh <path-to-inner-HOLD.zip> <evidence-dir>
set -u
# Optional: NODE_HOME=<official nodejs.org build dir>. Debian/Ubuntu "+dfsg" nodejs lacks TypeScript
# stripping, which START_HERE requires ("Node 22.13+ (node:sqlite and TypeScript stripping)").
[ -n "${NODE_HOME:-}" ] && export PATH="$NODE_HOME/bin:$PATH"
ZIP_SRC=$1
EVID=$2
OWNER_SHA=19ae96c8a852e582672ead56cf505a93969c8faddd726b34c589ada0ef667497
TS=$(date -u +%Y%m%dT%H%M%SZ)
WORK="$HOME/rc4-verify-$TS"            # fresh, never reused
mkdir -p "$EVID" "$WORK"
LEDGER="$EVID/COMMAND_LEDGER.txt"
log() { echo "$*" | tee -a "$LEDGER"; }
run() {  # name, cwd, command...
  name=$1; cwd=$2; shift 2
  s=$(date -u +%FT%TZ)
  ( cd "$cwd" && "$@" ) > "$EVID/$name.log" 2>&1
  rc=$?
  log "$name | cwd=$cwd | start=$s end=$(date -u +%FT%TZ) | exit=$rc | cmd=$*"
  return 0
}

log "# Linux official RC4 verification $TS user=$(id -un) uid=$(id -u) host=$(uname -sr)"
log "# python3=$(python3 --version 2>&1) node=$(node --version 2>&1) ($(command -v node)) ffmpeg=$(ffmpeg -version 2>/dev/null | head -1 | cut -d' ' -f3) sh=$(readlink -f /bin/sh)"

cp "$ZIP_SRC" "$WORK/inner.zip"
GOT=$(sha256sum "$WORK/inner.zip" | cut -d' ' -f1)
if [ "$GOT" != "$OWNER_SHA" ]; then log "DIGEST MISMATCH $GOT"; exit 3; fi
log "inner digest OK $GOT"

python3 -m venv "$WORK/venv" && "$WORK/venv/bin/pip" install -q --disable-pip-version-check jsonschema==4.26.0
"$WORK/venv/bin/pip" freeze > "$EVID/venv_freeze.txt"
export PATH="$WORK/venv/bin:$PATH"

# Safe extraction (same rules as tools/h0 safe_extract: no abs paths, traversal or symlinks)
python3 -I - "$WORK/inner.zip" "$WORK/frozen" <<'EOF'
import os, stat, sys, zipfile
z, dest = zipfile.ZipFile(sys.argv[1]), os.path.realpath(sys.argv[2])
os.makedirs(dest)
assert z.testzip() is None
for i in z.infolist():
    t = os.path.realpath(os.path.join(dest, i.filename))
    assert not os.path.isabs(i.filename) and t.startswith(dest + os.sep), i.filename
    assert not stat.S_ISLNK(i.external_attr >> 16), i.filename
z.extractall(dest)
print("extracted", len(z.infolist()))
EOF
log "extracted to $WORK/frozen"

F="$WORK/frozen"
C="$WORK/rc4-candidate"           # absolute, new, absent
run 01_verify_directory      "$F" python verify_release.py verify-directory .
run 02_prepare_candidate     "$F" python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py "$C"
run 03_run_candidate         "$F" sh RC4_CORRECTIVE_OVERLAY/run_candidate_rc4.sh "$C"
run 04_verify_only           "$F" python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py --verify-only "$C"
# Frozen tree must be unchanged after the run
run 05_verify_directory_post "$F" python verify_release.py verify-directory .
log "workdir=$WORK"
