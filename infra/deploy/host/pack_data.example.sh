#!/usr/bin/env bash
# BRAIN NEXUS: on the OLD computer (Git Bash or Linux), after `./dev.sh sandbox backup`. Makes ONE encrypted file for move_data.example.sh:
#   bash infra/deploy/host/pack_data.example.sh .local/backups/<folder> /path/outside/the/repository/brain-nexus-data.tar.gpg [.local/sandbox.env]
# Inside: the backup and the values that its signed or encrypted rows depend on (names in old-keys.env; never printed here).
# The password is made by chance and written to <file>.password.txt. Tell it by telephone; never send it together with the file.
# It holds everything about every client. The backup itself is only read. Delete the file and the password after the move.
set -euo pipefail
umask 077
die() { echo "pack-data: $*" >&2; exit 2; }
[ $# -ge 2 ] || { sed -n '3p' "$0" >&2; exit 2; }
SRC="$(cd "$1" 2>/dev/null && pwd)" || die "no folder $1"; OUT="$2"; KEYS="${3:-$(dirname "${BASH_SOURCE[0]}")/../../../.local/sandbox.env}"
command -v gpg >/dev/null || die "gpg is missing (it is part of Git for Windows and of Ubuntu)"
[ -s "$SRC/SHA256SUMS" ] && [ -s "$SRC/expected_status.json" ] || die "$SRC is no backup of this application"
(cd "$SRC" && sha256sum -c --quiet --strict SHA256SUMS) || die "the backup is damaged"
[ -r "$KEYS" ] || die "no file $KEYS (third argument: the file with the keys of the old installation)"
[ ! -e "$OUT" ] && [ ! -e "$OUT.password.txt" ] || die "$OUT or its password exists already"
to="$(cd "$(dirname "$OUT")" 2>/dev/null && pwd)" || die "no folder for $OUT"
! git -C "$to" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "$to is inside a repository: choose a folder outside"
val() { sed -n "s/^$1=//p" "$KEYS" | tail -1 | tr -d "\r\"'"; }
work="$(mktemp -d)"; trap 'rm -rf -- "$work"' EXIT
for p in "BN_PROTO_AUDIT_HMAC_KEY BN_SANDBOX_AUDIT_KEY" "BN_PROTO_AUDIT_KEY_ID BN_SANDBOX_AUDIT_KEY_ID" "BN_YOUTUBE_TOKEN_KEY BN_YOUTUBE_TOKEN_KEY"; do
  read -r new old <<<"$p"; v="$(val "$old")"; [ -n "$v" ] || v="$(val "$new")"
  if [ -n "$v" ]; then printf '%s=%s\n' "$new" "$v" >>"$work/old-keys.env"; echo "pack-data: $new taken along"
  elif [ "$new" != BN_YOUTUBE_TOKEN_KEY ]; then die "$old is not in $KEYS: without it nobody can check the audit trail"; fi; done
head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-HJ-NP-Za-km-z2-9' | head -c 32 >"$work/password" || true
[ "$(wc -c <"$work/password")" -eq 32 ] || die "no password could be made"
mkdir -m 700 "$work/gpg"
tar -cf - -C "$work" old-keys.env -C "$(dirname "$SRC")" "$(basename "$SRC")" \
  | gpg --homedir "$work/gpg" --batch --quiet --pinentry-mode loopback --passphrase-file "$work/password" --symmetric --cipher-algo AES256 \
      --s2k-digest-algo SHA512 --s2k-count 65011712 --compress-algo none -o "$OUT.part" || { rm -f -- "$OUT.part"; die "nothing was made"; }
gpgconf --homedir "$work/gpg" --kill all 2>/dev/null || true
mv "$OUT.part" "$OUT"; cp "$work/password" "$OUT.password.txt"; echo >>"$OUT.password.txt"
(cd "$to" && sha256sum "$(basename "$OUT")" >"$(basename "$OUT").sha256")
echo "pack-data: $OUT ($(du -h "$OUT" | cut -f1)) and .sha256: may be copied. Password: $OUT.password.txt, only by another way"
