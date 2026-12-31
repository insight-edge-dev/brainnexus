
# From here: the update of a server that runs the release of today, by the commands of the procedure, and the way back with the backup. Throwaway machine only.
t0=0; clock() { t0=$SECONDS; }; took() { say "TIME $1: $((SECONDS - t0)) s"; }
revision() { ask "SELECT version_num FROM alembic_version"; }
old="$(git -C "$ROOT" rev-parse HEAD)"; was="$(revision)"; say "FROM ${old:0:12} tables $was TO ${NEW:0:12}"
[ "$was" = 0135_release_roles ] || fail "the tables of the release of today"
# marks that must live through all of it
owner="$(sed -n 's/^BN_DB_OWNER_ROLE=//p' /etc/brain-nexus/deploy.env)"; sql() { printf '%s\n' "$1" | bn exec -T postgres sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d brain_nexus_staging'; }
sql "CREATE TABLE rehearsal_rows (seq bigserial PRIMARY KEY, words text); ALTER TABLE rehearsal_rows OWNER TO \"$owner\"; ALTER TABLE rehearsal_rows ENABLE ROW LEVEL SECURITY; ALTER TABLE rehearsal_rows FORCE ROW LEVEL SECURITY; CREATE POLICY all_of_it ON rehearsal_rows USING (true); INSERT INTO rehearsal_rows (words) VALUES ('before')"
person() { bn exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d keycloak -c "$1"' _ "SELECT id FROM user_entity WHERE email = 'owner@bn.test'" </dev/null; }
row() { ask "SELECT string_agg(words, ',' ORDER BY seq) FROM rehearsal_rows"; }
members() { ask "SELECT count(*) || ' ' || md5(string_agg(to_jsonb(m)::text, '' ORDER BY to_jsonb(m)::text)) FROM tenant_memberships m"; }
who="$(person)"; m="$(members)"; [ "$who" = "$sub" ] || fail "the account of the Super Admin"; form="$(sha256sum <$F)"; keys="$(sha256sum <$w/staging/internal-secrets.env)"

say "== the update: code, files, build, check while the old release still works"
clock; git -C "$ROOT" checkout -q --detach "$NEW"; files; [ "$form" = "$(sha256sum <$F)" ] || fail "the form was changed"; say "the form of the old release is accepted as it is"
i build; i check; took "build and check (the website works on)"
say "== stop, backup, tables, start"
clock; bn stop; bn up -d --wait postgres; i backup; took "stop and backup"; copy="$(ls -t /srv/other-provider/backups/staging/*.tar.age | head -1)"; say "the backup before the change: ${copy##*/}"
clock; i migrate; took "tables"; [ "$(revision)" = 0137_telegram_facebook ] || fail "tables: $(revision)"
i start; took "tables and start"; i health | tee $w/health
for x in "off   real AI content" "off   publishing by the application" "off   automatic collection" "off   alerts outside the application"; do grep -q -- "$x" $w/health || fail "not off: $x"; done
for x in worker-publisher worker-generation worker-research; do bn ps --services | grep -qx "$x" && fail "$x runs"; done
bn exec -T backend python -c '
import os
on = [k for k in os.environ if k.startswith("BN_") and k.endswith(("_CONNECT_ENABLED", "_PUBLISH_ENABLED", "_UPLOAD_ENABLED", "_DELIVERY_ENABLED", "_RELEASE_ENABLED", "REAL_ENABLED", "RESEARCH_COLLECTION")) and os.environ[k] not in ("", "0")]
assert not on, on' || fail "a switch is on"; say "every switch is off"
bn ps --format '{{.Image}}' | grep -q "brain-nexus-backend:${NEW:0:12}" || fail "not the new program"
[ "$(row)" = before ] && [ "$(person)" = "$who" ] && [ "$(members)" = "$m" ] && [ "$keys" = "$(sha256sum <$w/staging/internal-secrets.env)" ] || fail "data, account or secrets are not the same"
bn run --rm --no-deps -T migrate python scripts/deploy_db.py audit-verify | grep -q '"audit_chains"' || fail "the audit trail"
[ -z "$(ask "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=relnamespace WHERE nspname='public' AND relkind='r' AND NOT relforcerowsecurity AND relname <> 'alembic_version'" | head -3)" ] || say "LOOK tables without forced row security: $(ask "SELECT string_agg(relname, ',') FROM pg_class c JOIN pg_namespace n ON n.oid=relnamespace WHERE nspname='public' AND relkind='r' AND NOT relforcerowsecurity")"
say "UPDATED: healthy, tables new, everything of before is there"
sql "INSERT INTO rehearsal_rows (words) VALUES ('after')"

say "== the way back: only the code is refused, then with the backup"
clock; git -C "$ROOT" checkout -q --detach "$old"; files
bash "$H/install.example.sh" start >/dev/null 2>$w/refused && fail "the old program started on the new tables"; grep -q 'only a restore helps' $w/refused || { cat $w/refused; fail "wrong refusal"; }; say "refused: the old program on the new tables"
move() { echo "::group::move $1"; bash "$H/move_data.example.sh" "$@"; echo "::endgroup::"; }
bn stop; move unpack "$copy" $w/key.txt; d="$(ls -dt /root/brain-nexus-setup/data/2*/ | head -1)"; d="${d%/}"
move aside "$d" --confirm brain_nexus_staging; i database; i temporal; move check "$d"; move restore "$d"; move finish; i start; took "the way back"; i health; i backup
[ "$(revision)" = "$was" ] && [ "$(row)" = before ] && [ "$(person)" = "$who" ] || fail "not what was there before: $(revision) $(row)"
bn ps --format '{{.Image}}' | grep -q "brain-nexus-backend:${old:0:12}" || fail "not the old program"
say "BACK: the release of today, its tables and its data; healthy"

say "== and the update once more"
git -C "$ROOT" checkout -q --detach "$NEW"; files; i check; bn stop; bn up -d --wait postgres; i backup; i migrate; i start; i health; [ "$(revision)" = 0137_telegram_facebook ] && [ "$(row)" = before ] || fail "the second update"
say "UPDATED AGAIN: healthy"
