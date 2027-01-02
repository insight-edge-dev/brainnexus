# From here: the guarded upgrade script of the operator, on a throwaway machine that runs the release of today.
old="$(git -C "$ROOT" rev-parse HEAD)"; revision() { ask "SELECT version_num FROM alembic_version"; }
owner="$(sed -n 's/^BN_DB_OWNER_ROLE=//p' /etc/brain-nexus/deploy.env)"; sql() { printf '%s\n' "$1" | bn exec -T postgres sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d brain_nexus_staging'; }
sql "CREATE TABLE rehearsal_rows (seq bigserial PRIMARY KEY, words text); ALTER TABLE rehearsal_rows OWNER TO \"$owner\"; ALTER TABLE rehearsal_rows ENABLE ROW LEVEL SECURITY; ALTER TABLE rehearsal_rows FORCE ROW LEVEL SECURITY; INSERT INTO rehearsal_rows (words) VALUES ('before')"
cat >$w/hook <<'H'
sed -i 's/^BN_INGRESS_BIND_ADDR=.*/BN_INGRESS_BIND_ADDR=127.0.0.1/' /etc/brain-nexus/deploy.env
grep -q local_certs /etc/brain-nexus/proxy/Caddyfile || sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' /etc/brain-nexus/proxy/Caddyfile
H
git -C "$ROOT" config advice.detachedHead false; git -C "$ROOT" checkout -q -f --detach "$old"; rm -f "$ROOT/tools/ci/upgrade_walk.sh"
mkdir -p /root/brain-nexus-setup; cp "$RUNNER_TEMP/bn-upgrade.sh" /root/bn-upgrade.sh
up() { BN_UPGRADE_REHEARSAL=1 BN_UPGRADE_DIR="$ROOT" BN_UPGRADE_FORM="$F" BN_UPGRADE_HOOK=$w/hook bash /root/bn-upgrade.sh "$1" "$NEW"; }
running() { bn ps --format '{{.Image}}' | grep -q "brain-nexus-backend:${1:0:12}"; }
say "== look"; up look || fail "look"
say "== upgrade without prepare is refused"; up upgrade && fail "went on without prepare"; running "$old" || fail "changed"
say "== prepare"; up prepare || fail "prepare"; running "$old" || fail "the old program does not run"; [ "$(revision)" = 0135_release_roles ] || fail "tables"
say "== a backup that fails: back by itself"; mv /srv/other-provider /srv/away; printf x >/srv/other-provider
up upgrade && fail "went on without a backup"; running "$old" && [ "$(revision)" = 0135_release_roles ] && [ "$(git -C "$ROOT" rev-parse HEAD)" = "$old" ] || fail "not back on the old release"
bash "$H/install.example.sh" health || fail "not healthy after the way back"
rm /srv/other-provider; mv /srv/away /srv/other-provider
say "== prepare again and upgrade"; up prepare || fail "prepare again"; up upgrade || fail "upgrade"
running "$NEW" && [ "$(revision)" = 0137_telegram_facebook ] && [ "$(ask "SELECT words FROM rehearsal_rows")" = before ] || fail "not upgraded"
grep -qE '[0-9a-f]{64}' <(grep -v sha256 /var/log/bn-upgrade.log) && say "LOOK a long number is in the log"; grep -q throwaway /var/log/bn-upgrade.log && fail "a secret is in the log"
say "SCRIPT OK: refused, went back by itself, upgraded, healthy"; exit 0
