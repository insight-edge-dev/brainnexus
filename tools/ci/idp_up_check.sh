#!/usr/bin/env bash
# The sign-in of a server, tried on this computer (Mission 44; compose.idp.yml, PROPOSED), and everything removed again.
#   tools/ci/idp_up_check.sh BACKEND_IMAGE FRONTEND_IMAGE      BN_RC_ADMIN_PORT=18081   BN_RC_KEEP=1
# The real files of infra/deploy with staging rules: PostgreSQL with TLS, API, website, Caddy (https, throwaway CA) and
# Keycloak with the committed realm. No worker and no Temporal: sign-in needs neither. Then tools/ci/idp_up_check.py behaves
# as the owner's and two clients' browser, through the public names, with real tokens and a real authenticator calculation.
# Only 127.0.0.1:BN_RC_ADMIN_PORT is published (the console). E-mails go to a sink inside the project; none leaves it.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BE="${1:?usage: $0 BACKEND_IMAGE FRONTEND_IMAGE}"; FE="${2:?frontend image}"; ADMIN="${BN_RC_ADMIN_PORT:-18081}"
export MSYS_NO_PATHCONV=1
D="$ROOT/infra/deploy"; T="$ROOT/tools/ci"
if command -v cygpath >/dev/null 2>&1; then D="$(cygpath -m "$D")"; T="$(cygpath -m "$T")"; fi
P="bn-idp-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')"
tmp="$(mktemp -d)"; w="$tmp"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$tmp")"
PG_IMAGE="$(sed -n 's/^ *image: \(pgvector\/[^ ]*\)$/\1/p' "$D/compose.yml" | tr -d '\r')"
CADDY="${BN_RC_CADDY_IMAGE:-caddy:2.11.9@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7}"
rnd() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
step() { echo "idp: $*"; }
fail() { echo "idp: FAILED: $*" >&2; exit 1; }

docker volume create --label bn-rc=1 "$P-certs" >/dev/null
C="$(docker volume inspect -f '{{.Mountpoint}}' "$P-certs")"
files=(-f "$D/compose.yml" -f "$D/topology/compose.workers.yml" -f "$D/topology/compose.db-tls.yml" -f "$D/topology/compose.proxy.yml"
       -f "$D/topology/compose.idp.yml" -f "$w/names.yml")
dc() { docker compose -p "$P" "${files[@]}" --env-file "$w/deploy.env" --profile bundled-db "$@"; }
remove() { dc --profile migrate --profile bundled-temporal --profile temporal-setup down -v --remove-orphans >/dev/null 2>&1 || true
           docker volume rm "$P-certs" >/dev/null 2>&1 || true; rm -rf "${tmp:?}"; }
cleanup() { local rc=$?
  if [ "$rc" != 0 ]; then dc ps -a 2>/dev/null || true; dc logs --tail 25 2>/dev/null | tail -100 || true; fi
  if [ "${BN_RC_KEEP:-0}" = 1 ]; then
    echo "idp: left running. Remove: docker compose -p $P down -v; docker volume rm $P-certs; and the folder $w"
  else
    remove
    echo "idp: removed; left over: $(docker ps -aq --filter "label=com.docker.compose.project=$P" | wc -l) containers," \
      "$(docker volume ls -q | grep -c "^$P" || true) volumes, $(docker network ls --format '{{.Name}}' | grep -c "^$P" || true) networks"
  fi; }
trap cleanup EXIT

csec="$(rnd)"; psec="$(rnd)"; I=https://auth.bn.test/realms/brain-nexus
{ echo "networks:"; for n in edge data db temporal-rpc idp-web idp-db; do printf '  %s: { name: %s-%s }\n' "$n" "$P" "$n"; done
  echo "volumes:"; for v in pgdata watchdog-state tombstones media production-runs idp-build; do printf '  %s: { name: %s-%s }\n' "$v" "$P" "$v"; done
  cat <<YML
services:
  proxy:
    ports: !reset []
    volumes: ["$C:/check-ca:ro"]
    networks: { edge: { aliases: ["console.bn.test", "auth.bn.test"] } }
  # the throwaway CA, added to the public CAs the API trusts: its own https check stays as it is
  backend:
    volumes: ["$C/bundle.pem:/app/.venv/lib/python3.12/site-packages/certifi/cacert.pem:ro"]
    # /readyz waits for Temporal, which is not part of this check (tools/ci/rc_up_check.sh has it)
    healthcheck: { test: ["CMD", "python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/livez', timeout=3)"] }
  mailsink: &tool
    image: $BE
    command: ["python", "/check/idp_up_check.py", "mailsink"]
    volumes:
      - "$T/idp_up_check.py:/check/idp_up_check.py:ro"
      - "$C/bundle.pem:/app/.venv/lib/python3.12/site-packages/certifi/cacert.pem:ro"
    networks: [edge, idp-web]
    healthcheck: { disable: true }
    environment: { CHECK_PEOPLE_SECRET: "$psec" }
  browser:
    <<: *tool
    command: ["python", "-c", "import time; time.sleep(86400)"]
    networks: [edge]
    env_file: ["$w/backend.config.env"]  # the same sign-in settings as the API, for its own check of a token
    environment: { CHECK_CLIENT_SECRET: "$csec", CHECK_PEOPLE_SECRET: "$psec", BN_IDP_CLIENT_SECRET_VALUE: "$csec", BN_ENV: staging }
YML
} >"$tmp/names.yml"

{ printf 'BN_PROTO_APP_PASSWORD=%s\nBN_PROTO_AUDIT_HMAC_KEY=%s\nBN_PROTO_AUDIT_KEY_ID=rc-1\n' "$(rnd)" "$(rnd)"
  printf 'BN_MEDIA_ACCESS_SIGNING_KEY=%s\nBN_IDP_CLIENT_SECRET_VALUE=%s\n' "$(rnd)" "$csec"; } >"$tmp/app.env"
printf 'POSTGRES_USER=bn_rc_admin\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=postgres\n' "$(rnd)" | tee "$tmp/migration.env" >"$tmp/db-server.env"
: >"$tmp/frontend.env"; : >"$tmp/temporal.env"
printf 'KC_DB_PASSWORD=%s\nKC_BOOTSTRAP_ADMIN_CLIENT_SECRET=%s\nBN_IDP_CLIENT_SECRET_VALUE=%s\nBN_IDP_PEOPLE_SECRET=%s\n' "$(rnd)" "$(rnd)" "$csec" "$psec" >"$tmp/idp.env"
printf 'BN_IDP_PEOPLE_SECRET=%s\n' "$psec" >"$tmp/people.env"
# the settings of backend.config.env.example between its two marks, with this check's names in them
sed -n '/^# KEYCLOAK-BEGIN/,/^# KEYCLOAK-END/s/^# \(BN_[A-Z_]*=\)/\1/p' "$D/backend.config.env.example" | tr -d '\r' \
  | sed -e 's/auth\.example\.invalid/auth.bn.test/g' -e 's/console\.example\.invalid/console.bn.test/g' >"$tmp/backend.config.env"
grep -q "^BN_OIDC_ISSUER=$I\$" "$tmp/backend.config.env" || fail "no Keycloak settings in backend.config.env.example"
# the template of the proxy, unchanged but for the source of its certificates
sed -e 's/^\tadmin localhost:2019/&\n\tpki {\n\t\tca local {\n\t\t\troot {\n\t\t\t\tformat pem_file\n\t\t\t\tcert \/check-ca\/root.crt\n\t\t\t\tkey \/check-ca\/root.key\n\t\t\t}\n\t\t}\n\t}\n\tlocal_certs\n\tskip_install_trust/' \
  "$D/proxy/Caddyfile.example" | tr -d '\r' >"$tmp/Caddyfile"
tr -d '\r' <"$D/proxy/auth.caddy.example" >"$tmp/auth.caddy"
mkdir -p "$tmp/premigrate"
cat >"$tmp/deploy.env" <<EOF
BN_DEPLOY_ENV=staging
BN_BACKEND_IMAGE=$BE
BN_FRONTEND_IMAGE=$FE
BN_MEDIA_WORKER_IMAGE=$BE
BN_PG_HOST=postgres
BN_DB_NAME=brain_nexus_staging
BN_DB_OWNER_ROLE=brain_nexus_owner
BN_DB_APP_ROLE=brain_nexus_app
BN_TEMPORAL_TARGET=temporal:7233
BN_TEMPORAL_NAMESPACE=brain-nexus-staging
BN_OBJECTSTORE_ENDPOINT=objectstore.example.invalid:443
BN_BACKEND_CONFIG_FILE=$w/backend.config.env
BN_APP_SECRETS_FILE=$w/app.env
BN_MIGRATION_SECRETS_FILE=$w/migration.env
BN_FRONTEND_SECRETS_FILE=$w/frontend.env
BN_DB_SERVER_SECRETS_FILE=$w/db-server.env
BN_TEMPORAL_SECRETS_FILE=$w/temporal.env
BN_TEMPORAL_SERVER_IMAGE=unused
BN_TEMPORAL_ADMIN_TOOLS_IMAGE=unused
BN_PREMIGRATE_BACKUP_DIR=$w/premigrate
BN_PG_SSLMODE=verify-full
BN_PG_CA_FILE=$C/pg-tls/ca.crt
BN_PG_SSLROOTCERT=/run/brain-nexus/pg-ca/ca.crt
BN_PG_TLS_DIR=$C/pg-tls
BN_CADDY_IMAGE=$CADDY
BN_PUBLIC_HOST=console.bn.test
BN_ACME_EMAIL=nobody@bn.test
BN_CADDYFILE=$w/Caddyfile
BN_CADDY_DATA_DIR=$C/caddy/data
BN_CADDY_CONFIG_DIR=$C/caddy/config
BN_CADDY_LOG_DIR=$C/caddy/log
BN_AUTH_HOST=auth.bn.test
BN_IDP_CADDYFILE=$w/auth.caddy
BN_IDP_SECRETS_FILE=$w/idp.env
BN_IDP_PEOPLE_SECRETS_FILE=$w/people.env
BN_IDP_ADMIN_PORT=$ADMIN
EOF

step "project $P (staging rules)"
docker run --rm --network none --user 0:0 -v "$P-certs:/certs" -v "$D:/deploy:ro" --entrypoint bash "$PG_IMAGE" -c '
  bash /deploy/host/internal_certs.example.sh /certs temporal 2 && cd /certs && mkdir -p caddy/data caddy/config caddy/log && chown -R 10002:10002 caddy
  openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 30 -subj "/CN=throwaway check CA" -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" -keyout root.key -out root.crt 2>/dev/null && chown 10002 root.key root.crt && chmod 0444 root.crt'
docker run --rm --network none --user 0:0 -v "$P-certs:/certs" --entrypoint python "$BE" -c '
import certifi, os; open("/certs/bundle.pem","wb").write(open(certifi.where(),"rb").read()+b"\n"+open("/certs/root.crt","rb").read()); os.chmod("/certs/bundle.pem", 0o444)'
dc config --quiet
one() { dc run --rm --no-deps -T "$@"; }
one backend python -m brain_nexus.config.check >"$tmp/check.json" || { cat "$tmp/check.json"; fail "config.check"; }
step "the API accepts these settings under staging rules"

dc up -d --wait postgres
one migrate python scripts/deploy_db.py provision >/dev/null
dc exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$1" -Fc' _ brain_nexus_staging >"$tmp/premigrate/brain_nexus_staging.dump"
(cd "$tmp/premigrate" && sha256sum ./*.dump | sed 's# [ *]\./#  #' >SHA256SUMS)
one migrate >/dev/null; step "database migrated"
nobody="$(dc exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d brain_nexus_staging -c "
  SELECT (SELECT count(*) FROM users), (SELECT count(*) FROM tenant_memberships), (SELECT count(*) FROM client_team_members),
         (SELECT count(*) FROM client_invitations), (SELECT count(*) FROM tenants)"' | tr -d '\r')"
[ "$nobody" = "0|0|0|0|0" ] || fail "a new database is not empty of people and clients: $nobody"
step "a new database holds no person, no membership, no invitation and no client: no demo account"
adm() { BN_COMPOSE_PROJECT="$P" BN_DEPLOY_ENV=staging BN_IDP_SECRETS_FILE="$tmp/idp.env" bash "$D/host/idp_admin.example.sh" "$@"; }
adm database
dc up -d --wait idp; step "Keycloak healthy: read-only, no capability, database over verified TLS"
adm setup
dc up -d --wait backend frontend proxy; dc up -d mailsink browser
b() { dc exec -T browser python /check/idp_up_check.py "$@"; }
b public
ck="$(curl -s "http://127.0.0.1:$ADMIN/admin/master/console/" | tr -d ' \n')"
[[ "$ck" == *"http://localhost:$ADMIN"* && "$ck" != *'"authServerUrl":"https://auth.bn.test'* ]] || fail "the console is not usable on the loopback address"
step "the console opens on 127.0.0.1:$ADMIN, with its own sign-in there"

# --- the owner, without any e-mail service
if adm first-admin owner@bn.test >/dev/null 2>&1; then fail "an unchecked address was accepted"; fi
if adm first-admin owner@bn.test --address-checked >"$tmp/pipe.txt" 2>&1; then fail "the one-time password went into a file"; fi
[ -z "$(adm list)" ] || fail "an account was left behind by a refused command"
step "refused: an address nobody checked, and a one-time password that would not appear on a terminal; no account left behind"
BN_IDP_SHOW_ONE_TIME=1 adm first-admin owner@bn.test --address-checked >"$tmp/first.txt"
sub="$(sed -n 's/^idp: account made. Subject (sub): //p' "$tmp/first.txt")"
sed -n 's/.*first sign-in:  //p' "$tmp/first.txt" | b owner_first_time; rm -f "$tmp/first.txt"
b owner_mfa
b denied owner platform-operator NO_MEMBERSHIP
admin=(backend python scripts/deploy_identity.py bootstrap-admin --issuer "$I")
one "${admin[@]}" --subject "$sub" --actor owner --confirm-first-admin >/dev/null || fail "first administrator"
if one "${admin[@]}" --subject "$sub" --actor owner --confirm-first-admin >/dev/null 2>&1; then fail "a second first administrator was accepted"; fi
if one "${admin[@]}" --subject other --actor other --confirm-first-admin >/dev/null 2>&1; then fail "another first administrator was accepted"; fi
step "first Super Admin made once; the second time refused, also for another person"
b owner_in
b no_second_factor
b tokens

# --- people from the application itself (ADR-0086, PROPOSED), still without e-mail: no command on the server
# as on a server that was installed before there were these groups: the next start makes them, with the second factor
docker exec -i "$(dc ps -q idp)" bash -s <<'IN' >/dev/null
set -e; export KC_CLI_CLIENT_SECRET="$KC_BOOTSTRAP_ADMIN_CLIENT_SECRET"; k() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kk; }
k config credentials --server http://localhost:8080 --realm master --client "$KC_BOOTSTRAP_ADMIN_CLIENT_ID" 2>/dev/null
for n in bn-billing-approvers bn-release-reviewers bn-release-approvers; do
  g="$(k get groups -r brain-nexus -q max=100 -c </dev/null | tr '{' '\n' | sed -n "s/^\"id\":\"\([0-9a-f-]*\)\",\"name\":\"$n\".*/\1/p")"
  [ -n "$g" ]; k delete "groups/$g" -r brain-nexus </dev/null
done; rm -f /tmp/kk
IN
adm setup >/dev/null; b door; dc exec -T mailsink python /check/idp_up_check.py door_behind
b app_never mallory
b app_invite rita platform-operator financial_reviewer; b app_first rita; b accept rita platform-operator; b app_in rita platform-operator financial_reviewer mfa
b app_again rita platform-operator renew; b app_ended rita; b app_first rita; b app_in rita platform-operator financial_reviewer mfa
b app_invite olaf platform-operator billing_approver; b app_first olaf; b accept olaf platform-operator; b app_in olaf platform-operator billing_approver mfa
step "a reviewer was invited, signed in with an authenticator and got a new sign-in after a lost phone, all from the application"

# --- now with e-mail (a restart of the provider: accounts and realm stay)
printf 'BN_IDP_SMTP_HOST=mailsink\nBN_IDP_SMTP_PORT=2525\nBN_IDP_SMTP_FROM=signin@bn.test\nBN_IDP_SMTP_STARTTLS=false\nBN_IDP_SMTP_AUTH=false\n' >>"$tmp/deploy.env"
dc up -d --wait idp backend; adm setup; b owner_in
b clients
b app_invite mia client-a tenant_admin; b by_link mia account; b accept mia client-a; b app_in mia client-a tenant_admin mfa
b app_invite cora client-a brand_editor mia; b by_link cora account; b accept cora client-a; b app_in cora client-a brand_editor
b app_refused mia client-a billing_approver ROLE_BY_PLATFORM; b app_refused mia client-a release_human ROLE_BY_PLATFORM
b app_invite cleo client-a billing_approver; b by_link cleo account; b accept cleo client-a; b app_in cleo client-a billing_approver mfa; b app_orders cleo client-a mia
b app_invite rolf client-a release_reviewer; b by_link rolf account; b accept rolf client-a; b app_in rolf client-a release_reviewer mfa
b app_invite gwen client-a release_human; b by_link gwen account; b accept gwen client-a; b app_in gwen client-a release_human mfa
b app_roles cora client-a publisher; b app_ended cora; b app_in cora client-a publisher
b app_life cora client-a suspended; b app_ended cora; b locked_out cora; b app_life cora client-a active; b app_in cora client-a publisher
b app_again cora client-a renew; b app_ended cora; b by_link cora account; b app_in cora client-a publisher
dc stop idp; b app_life cora client-a suspended no; b app_ended cora; dc up -d --wait idp; b app_again cora client-a repeat; b locked_out cora
step "people of a client: invited, changed, suspended, taken back, renewed from the application; also finished after the provider was away"
adm add bea@bn.test bn-client-admins; b by_link bea account; b invite bea client-b tenant_admin; b accept bea client-b; b member bea client-b tenant_admin client-a
adm add ann@bn.test bn-client-viewers; b by_link ann account; b invite ann client-a client_viewer; b accept ann client-a; b portal ann client-a client-b
b recover ann client-a; b recover owner platform-operator

for g in bn-client-editors bn-client-viewers; do
  adm groups ann@bn.test "$g"; adm list >"$tmp/list.txt"; grep -q "^ann@bn.test .*  $g *\$" "$tmp/list.txt" || fail "groups"
done
# a member without any group at the provider, and a person with a group who is a member of nothing
docker exec -i "$(dc ps -q idp)" bash -s <<'IN' >/dev/null
set -e; export KC_CLI_CLIENT_SECRET="$KC_BOOTSTRAP_ADMIN_CLIENT_SECRET"; k() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kk; }
k config credentials --server http://localhost:8080 --realm master --client "$KC_BOOTSTRAP_ADMIN_CLIENT_ID" 2>/dev/null
id="$(k get users -r brain-nexus -q email=ann@bn.test -c | sed -n 's/^\[ *{"id":"\([0-9a-f-]*\)".*/\1/p')"
for g in $(k get "users/$id/groups" -r brain-nexus -c | tr '{' '\n' | sed -n 's/^"id":"\([0-9a-f-]*\)".*/\1/p'); do k delete "users/$id/groups/$g" -r brain-nexus; done; rm -f /tmp/kk
IN
b no_role ann client-a; adm groups ann@bn.test bn-client-viewers
adm add eve@bn.test bn-client-admins; b by_link eve account; b denied eve client-a NO_MEMBERSHIP; b denied eve platform-operator NO_MEMBERSHIP
adm disable bea@bn.test; b disabled_only bea; b only_admin bea client-b; b locked_out bea
adm disable ann@bn.test; b suspend ann client-a; b locked_out ann; adm enable ann@bn.test; b guessing ann
adm reset-authenticator owner@bn.test; b by_link owner account; b owner_in; b owner_same_person
adm list | sed 's/^/idp:   /'

# --- the API's own check: an administrator for whom the provider asks no second factor (made on purpose, throwaway)
docker exec -i "$(dc ps -q idp)" bash -s <<'IN' >/dev/null
set -e; export KC_CLI_CLIENT_SECRET="$KC_BOOTSTRAP_ADMIN_CLIENT_SECRET"; k() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kk; }
k config credentials --server http://localhost:8080 --realm master --client "$KC_BOOTSTRAP_ADMIN_CLIENT_ID" 2>/dev/null
id="$(k get users -r brain-nexus -q email=owner@bn.test -c | sed -n 's/^\[ *{"id":"\([0-9a-f-]*\)".*/\1/p')"
x="$(k get "users/$id/credentials" -r brain-nexus -c | tr '{' '\n' | sed -n 's/^"id":"\([0-9a-f-]*\)","type":"otp".*/\1/p')"
k delete "users/$id/credentials/$x" -r brain-nexus
k remove-roles -r brain-nexus --gname bn-platform-admins --rolename second-factor-required; rm -f /tmp/kk
IN
b one_factor_admin
dc exec -T proxy sh -c 'cat /var/log/caddy/auth-access.log' >"$tmp/access.log"
[ -s "$tmp/access.log" ] || fail "the proxy wrote no log of the sign-in site"
if grep -Eq '[?&](key|code|session_code|state)=' "$tmp/access.log"; then fail "a one-time key or code is in the proxy's log"; fi
step "no one-time key or code in the proxy's log of the sign-in site"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' $(dc ps -q)
echo "idp: OK"
