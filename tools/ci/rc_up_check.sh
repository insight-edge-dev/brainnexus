#!/usr/bin/env bash
# Start a release candidate on this computer exactly as infra/deploy describes it, check it, remove it (Mission 44).
#   tools/ci/rc_up_check.sh BACKEND_IMAGE FRONTEND_IMAGE MEDIA_IMAGE    BN_RC_ENV=staging|production  BN_RC_PORT=3311  BN_RC_KEEP=1
# The real compose files with the workers, the database TLS and the Temporal mTLS overlays, and the bundled PostgreSQL and
# Temporal. Everything carries a throwaway project name (containers, networks, volumes); secrets and certificates are made
# here and removed at the end (BN_RC_KEEP=1 leaves the project running and prints how to remove it). Only the frontend is
# published, on 127.0.0.1. No provider, no identity provider, nobody can sign in. It never touches brain-nexus-*.
# BN_RC_ENV=production uses production RULES on this computer; it is no deployment and releases nothing.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BE="${1:?usage: $0 BACKEND_IMAGE FRONTEND_IMAGE MEDIA_IMAGE}"; FE="${2:?frontend image}"; ME="${3:?media image}"
ENVN="${BN_RC_ENV:-staging}"; PORT="${BN_RC_PORT:-3311}"
case "$ENVN" in staging|production) ;; *) echo "rc: BN_RC_ENV must be staging|production" >&2; exit 2 ;; esac
export MSYS_NO_PATHCONV=1
D="$ROOT/infra/deploy"; command -v cygpath >/dev/null 2>&1 && D="$(cygpath -m "$D")"
P="bn-rc-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')"
tmp="$(mktemp -d)"; w="$tmp"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$tmp")"
val() { sed -n "s/^$1=//p" "$D/deploy.env.example" | tr -d '\r'; }
PG_IMAGE="$(sed -n 's/^ *image: \(pgvector\/[^ ]*\)$/\1/p' "$D/compose.yml" | tr -d '\r')"
rnd() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
step() { echo "rc: $*"; }
fail() { echo "rc: FAILED: $*" >&2; exit 1; }

# certificates on a Linux volume (owners and modes matter); compose mounts them by their path there
docker volume create --label bn-rc=1 "$P-certs" >/dev/null
C="$(docker volume inspect -f '{{.Mountpoint}}' "$P-certs")"
files=(-f "$D/compose.yml" -f "$D/topology/compose.workers.yml" -f "$D/topology/compose.workers-mtls.yml"
       -f "$D/topology/compose.db-tls.yml" -f "$w/names.yml")
dc() { docker compose -p "$P" "${files[@]}" --env-file "$w/deploy.env" --profile bundled-db --profile bundled-temporal "$@"; }
remove() { dc --profile migrate --profile temporal-setup down -v --remove-orphans >/dev/null 2>&1 || true
           docker volume rm "$P-certs" >/dev/null 2>&1 || true; rm -rf "${tmp:?}"; }
cleanup() { local rc=$?
  if [ "$rc" != 0 ]; then dc ps -a 2>/dev/null || true; dc logs --tail 25 2>/dev/null | tail -120 || true; fi
  if [ "${BN_RC_KEEP:-0}" = 1 ] && [ "$rc" = 0 ]; then
    echo "rc: left running. Remove: docker compose -p $P down -v; docker volume rm $P-certs; and the folder $w"
  else remove; fi; }
trap cleanup EXIT

{ echo "networks:"; for n in edge data db temporal-rpc; do printf '  %s: { name: %s-%s }\n' "$n" "$P" "$n"; done
  echo "volumes:"; for v in pgdata:pgdata watchdog-state:watchdog tombstones:tombstones media:media production-runs:runs; do
    printf '  %s: { name: %s-%s }\n' "${v%%:*}" "$P" "${v#*:}"; done; } >"$tmp/names.yml"
pgpw="$(rnd)"; apppw="$(rnd)"; tpw="$(rnd)"; idp=https://idp.example.invalid/realms/rc
{ printf 'BN_PROTO_APP_PASSWORD=%s\nBN_PROTO_AUDIT_HMAC_KEY=%s\nBN_PROTO_AUDIT_KEY_ID=rc-1\n' "$apppw" "$(rnd)"
  printf 'BN_MEDIA_ACCESS_SIGNING_KEY=%s\nBN_TOMBSTONE_S3_ACCESS_KEY_ID=rc\nBN_TOMBSTONE_S3_SECRET_ACCESS_KEY=%s\n' "$(rnd)" "$(rnd)"
} >"$tmp/app.env"
printf 'POSTGRES_USER=bn_rc_admin\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=postgres\n' "$pgpw" | tee "$tmp/migration.env" >"$tmp/db-server.env"
: >"$tmp/frontend.env"
printf 'DB=postgres12\nDB_PORT=5432\nPOSTGRES_USER=temporal\nPOSTGRES_PWD=%s\nPOSTGRES_SEEDS=postgres\n' "$tpw" >"$tmp/temporal.env"
cat >"$tmp/backend.config.env" <<EOF
BN_OIDC_ISSUER=$idp
BN_OIDC_CLIENT_ID=brain-nexus-console
BN_OIDC_DISCOVERY=false
BN_OIDC_AUTHORIZATION_ENDPOINT=$idp/authorize
BN_OIDC_TOKEN_ENDPOINT=$idp/token
BN_OIDC_JWKS_URI=$idp/jwks
BN_OIDC_REDIRECT_ALLOWLIST=["https://console.example.invalid/auth/callback"]
BN_OIDC_ROLE_CLAIM=groups
BN_OIDC_ROLE_MAP={"bn-platform-admins":["platform_admin"]}
BN_AUTH_ALLOWED_ORIGINS=["https://console.example.invalid"]
BN_TOMBSTONE_OFFHOST_BACKEND=s3
BN_TOMBSTONE_S3_ENDPOINT=https://ledger.example.invalid
BN_TOMBSTONE_S3_BUCKET=rc
BN_TOMBSTONE_S3_REGION=rc
EOF
mkdir -p "$tmp/premigrate"
cat >"$tmp/deploy.env" <<EOF
BN_DEPLOY_ENV=$ENVN
BN_BACKEND_IMAGE=$BE
BN_FRONTEND_IMAGE=$FE
BN_MEDIA_WORKER_IMAGE=$ME
BN_PG_HOST=postgres
BN_DB_NAME=brain_nexus_$ENVN
BN_DB_OWNER_ROLE=brain_nexus_owner
BN_DB_APP_ROLE=brain_nexus_app
BN_TEMPORAL_TARGET=temporal:7233
BN_TEMPORAL_NAMESPACE=brain-nexus-$ENVN
BN_TEMPORAL_RETENTION=720h
BN_OBJECTSTORE_ENDPOINT=objectstore.example.invalid:443
BN_FRONTEND_HOST_PORT=$PORT
BN_BACKEND_CONFIG_FILE=$w/backend.config.env
BN_APP_SECRETS_FILE=$w/app.env
BN_MIGRATION_SECRETS_FILE=$w/migration.env
BN_FRONTEND_SECRETS_FILE=$w/frontend.env
BN_DB_SERVER_SECRETS_FILE=$w/db-server.env
BN_TEMPORAL_SECRETS_FILE=$w/temporal.env
BN_TEMPORAL_SERVER_IMAGE=$(val BN_TEMPORAL_SERVER_IMAGE)
BN_TEMPORAL_ADMIN_TOOLS_IMAGE=$(val BN_TEMPORAL_ADMIN_TOOLS_IMAGE)
BN_PREMIGRATE_BACKUP_DIR=$w/premigrate
BN_PG_SSLMODE=verify-full
BN_PG_CA_FILE=$C/pg-tls/ca.crt
BN_PG_SSLROOTCERT=/run/brain-nexus/pg-ca/ca.crt
BN_PG_TLS_DIR=$C/pg-tls
BN_TEMPORAL_TLS_SERVER_NAME=temporal
BN_TEMPORAL_SERVER_TLS_DIR=$C/temporal-tls/server
BN_BACKEND_TLS_DIR=$C/temporal-tls/backend
BN_WORKER_CORE_TLS_DIR=$C/temporal-tls/worker-core
BN_WORKER_MEDIA_TLS_DIR=$C/temporal-tls/worker-media
EOF

step "project $P, environment rules: $ENVN"
docker run --rm --network none --user 0:0 -v "$P-certs:/certs" -v "$D:/deploy:ro" --entrypoint bash "$PG_IMAGE" \
  /deploy/host/internal_certs.example.sh /certs temporal 2
dc config --quiet
one() { dc run --rm --no-deps -T "$@"; }
one backend python -m brain_nexus.config.check >"$tmp/check.json" || { cat "$tmp/check.json"; fail "config.check"; }
one worker-core python -m brain_nexus.workflows.worker_main check --role core >/dev/null || fail "core worker check"
one worker-media python -m brain_nexus.workflows.worker_main check --role media >/dev/null || fail "media worker check"
step "configuration and both worker role checks accepted"

dc up -d --wait postgres
one migrate python scripts/deploy_db.py provision
if one migrate >/dev/null 2>&1; then fail "migrate ran without a backup"; fi
step "migrate refused without a backup"
dc exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$1" -Fc' _ "brain_nexus_$ENVN" >"$tmp/premigrate/brain_nexus_$ENVN.dump"
(cd "$tmp/premigrate" && sha256sum ./*.dump | sed 's# \*\?\./#  #' >SHA256SUMS)
one migrate; one migrate python scripts/deploy_db.py status | tee "$tmp/status.json"
grep -q '"up_to_date": true' "$tmp/status.json" || fail "schema is not at head"

printf '%s\n' "CREATE ROLE temporal LOGIN PASSWORD '$tpw';" 'CREATE DATABASE temporal OWNER temporal;' \
  'CREATE DATABASE temporal_visibility OWNER temporal;' | dc exec -T postgres sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres'
one temporal-schema 2>&1 | grep '^temporal-setup'
dc up -d --wait temporal
one temporal-namespace 2>&1 | grep '^temporal-setup'

dc up -d --wait
dc ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
get() { dc exec -T "$1" python -c 'import sys,urllib.request as u; print(u.urlopen(sys.argv[1],timeout=5).read().decode())' "$2"; }
step "backend /livez:  $(get backend http://127.0.0.1:8000/livez)"
step "backend /readyz: $(get backend http://127.0.0.1:8000/readyz)"
for r in core media; do get "worker-$r" http://127.0.0.1:8091/status | tee "$tmp/w.json"; grep -q '"polling"' "$tmp/w.json" || fail "worker-$r does not poll"; done
dc exec -T worker-media python -m brain_nexus.media.render.selfcheck || fail "worker-media cannot render"
step "worker-media can render: encoder, browser and fonts found in the running container"
for q in proto-core proto-core-scheduler proto-core-approvals proto-media; do
  n="$(one --entrypoint sh temporal-namespace -c 'temporal task-queue describe --task-queue "$1" --address "$BN_TEMPORAL_TARGET" --namespace "$BN_TEMPORAL_NAMESPACE" \
    --tls-ca-path "$BN_TEMPORAL_TLS_CA_FILE" --tls-cert-path "$BN_TEMPORAL_TLS_CERT_FILE" --tls-key-path "$BN_TEMPORAL_TLS_KEY_FILE" \
    --tls-server-name "$BN_TEMPORAL_TLS_SERVER_NAME"' _ "$q" | grep -c '@' || true)"
  [ "$n" -ge 1 ] || fail "nobody polls $q"; step "queue $q: $n poller entries"
done
code() { curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT$1"; }
[ "$(code /)" = 200 ] || fail "frontend / answers $(code /)"
[ "$(code /api/dev-principal)" = 404 ] && [ "$(code /api/sandbox/context)" = 401 ] || fail "frontend sign-in rules"
step "frontend: / 200, development principal 404, API without a session 401"
if one --entrypoint sh temporal-namespace -c 'temporal operator cluster health --address "$BN_TEMPORAL_TARGET" --tls-ca-path "$BN_TEMPORAL_TLS_CA_FILE" --tls-server-name "$BN_TEMPORAL_TLS_SERVER_NAME"' >/dev/null 2>&1; then
  fail "Temporal accepts a client without a certificate"; fi
step "Temporal refuses a client without a certificate"

admin=(backend python scripts/deploy_identity.py bootstrap-admin --issuer "$idp" --subject rc-sub --actor rc-admin --confirm-first-admin)
one "${admin[@]}" >/dev/null || fail "first administrator"
if one "${admin[@]}" >/dev/null 2>&1; then fail "a second first administrator was accepted"; fi
step "first administrator created once, refused the second time"

for s in backend frontend watchdog worker-core worker-media postgres temporal; do
  pol="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "$(dc ps -q "$s")")"; [ "$pol" = unless-stopped ] || fail "$s restart policy $pol"
done
cid="$(dc ps -q worker-media)"
dc exec -T worker-media python -c 'import os,signal; os.kill(1, signal.SIGTERM)' || true
for _ in $(seq 60); do [ "$(docker inspect -f '{{.RestartCount}}/{{.State.Health.Status}}' "$cid")" = 1/healthy ] && break; sleep 2; done
[ "$(docker inspect -f '{{.RestartCount}}/{{.State.Health.Status}}' "$cid")" = 1/healthy ] || fail "worker-media did not come back"
step "every service restarts by itself; worker-media stopped and came back"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' $(dc ps -q)
echo "rc: OK ($ENVN rules)"
