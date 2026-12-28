#!/usr/bin/env bash
# The first installation of a server, step by step as on the real one, on a throwaway Ubuntu 24.04 machine of GitHub.
#   sudo tools/ci/install_walk.sh BACKEND_IMAGE FRONTEND_IMAGE
# Differs from a real server only in: names in /etc/hosts, certificates of a throwaway authority, images without a digest
# (therefore staging rules), the media worker runs the API's image (it takes work, it cannot render), "another provider" is a folder.
# Writes to /etc/brain-nexus: refused outside CI.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] && [ ! -e /etc/brain-nexus/deploy.env ] || { echo "only on a throwaway machine" >&2; exit 2; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; H="$ROOT/infra/deploy/host"; BE="$1"; FE="$2"
say() { echo "walk: $*"; }; fail() { echo "walk: FAILED: $*" >&2; exit 1; }
trap 'rc=$?; [ $rc = 0 ] || { bn ps -a || true; bn logs --tail 25 2>&1 | tail -120 || true; }' EXIT
apt-get -qq update >/dev/null; apt-get -qq install -y age rclone >/dev/null
echo "127.0.0.1 console.bn.test auth.bn.test" >>/etc/hosts
w=/root/setup; mkdir -p $w; age-keygen -o $w/key.txt 2>/dev/null; export BN_SERVER_FILES_DIR=$w
cat >$w/owner-values.staging.env <<V
CONSOLE_HOST=console.bn.test
AUTH_HOST=auth.bn.test
CERTIFICATE_EMAIL=nobody@bn.test
BACKEND_IMAGE=$BE
FRONTEND_IMAGE=$FE
MEDIA_IMAGE=$BE
LEDGER_S3_ENDPOINT=https://ledger.bn.test
LEDGER_S3_BUCKET=ledger
LEDGER_S3_REGION=test-1
LEDGER_S3_KEY_ID=throwaway
LEDGER_S3_SECRET=throwaway
BACKUP_BUCKET=backups
BACKUP_REGION=test-1
BACKUP_KEEP_DAYS=30
BACKUP_APPROVED_BY=CI rehearsal
BACKUP_APPROVED_ON=2026-12-28
BACKUP_AGE_PUBLIC_KEY=$(grep -o 'age1[a-z0-9]*' $w/key.txt)
V
python3 "$H/make_server_files.example.py" staging | tee $w/out; grep -q 'missing from the owner: nothing' $w/out || fail "values missing"
grep -qE '[0-9a-f]{64}' $w/out && fail "a secret was printed"
sum="$(sha256sum <$w/staging/internal-secrets.env)"; python3 "$H/make_server_files.example.py" staging >/dev/null
[ "$sum" = "$(sha256sum <$w/staging/internal-secrets.env)" ] || fail "secrets were made again"; say "secrets made once, kept, never printed"
i() { echo "::group::install $1"; bash "$H/install.example.sh" "$@"; echo "::endgroup::"; }
i files $w/staging/etc-brain-nexus
# the only change of a file: where the certificates come from
sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' /etc/brain-nexus/proxy/Caddyfile
mkdir -p /srv/other-provider; printf '[offsite]\ntype = alias\nremote = /srv/other-provider\n' >/etc/brain-nexus/rclone.conf; chmod 0600 /etc/brain-nexus/rclone.conf
i check; i database
bash "$H/install.example.sh" migrate >/dev/null 2>$w/refused && fail "migrated without a backup"; say "refused: a migration without a backup"
i temporal; i backup; i migrate; i start
export BN_INSTALL_CURL=-k; i health
ls /srv/other-provider/backups/staging/*.tar.age >/dev/null || fail "no encrypted copy at the other provider"

export BN_DEPLOY_ENV=staging BN_IDP_SHOW_ONE_TIME=1
idp_admin.sh first-admin owner@bn.test --address-checked >$w/admin; sub="$(sed -n 's/^idp: account made. Subject (sub): //p' $w/admin)"
[ -n "$sub" ] || fail "no account for the first Super Admin"
first() { bn run --rm --no-deps -T backend python scripts/deploy_identity.py bootstrap-admin --issuer https://auth.bn.test/realms/brain-nexus --subject "$1" --actor owner --confirm-first-admin; }
first "$sub" | grep -q '"created": true' || fail "first Super Admin"
first another-person >/dev/null 2>&1 && fail "a second first administrator"; say "first Super Admin made once, the second time refused"
idp_admin.sh list | sed 's/^/walk: account /'

say "a reboot: everything stops and comes back by itself"
systemctl restart docker; for n in $(seq 60); do [ -z "$(bn ps -a --format '{{.Status}}' | grep -v 'healthy)' || true)" ] && break; sleep 5; done; i health
say "installing again changes nothing"; i database; i migrate; i start
i backup
install -d -m 0750 /var/backups/brain-nexus-drill
sed -i "s#^BN_RESTORE_DRILL_REPO=.*#BN_RESTORE_DRILL_REPO=$ROOT#" /etc/brain-nexus/backup.env
echo "::group::restore"; RCLONE_CONFIG=/etc/brain-nexus/rclone.conf BN_RESTORE_DRILL_DRY_RUN=0 BN_RESTORE_DRILL_AGE_IDENTITY_FILE=$w/key.txt \
  bash "$ROOT/infra/deploy/backup/restore_drill.example.sh" /etc/brain-nexus/backup.env >$w/drill 2>&1 || { tail -40 $w/drill; fail "restore"; }; tail -1 $w/drill; echo "::endgroup::"
say "backup opened and compared with the state at the time of the backup"
say "ALL DONE"
