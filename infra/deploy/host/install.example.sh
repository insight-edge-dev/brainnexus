#!/usr/bin/env bash
# BRAIN NEXUS first installation on one Ubuntu 24.04 server, in the only order that works. TEMPLATE: run as root on the server
# after host/bootstrap.example.sh, from the release folder. Every step can be repeated; it stops at the first problem.
# Production HOLD: this installs the application. It switches no paid provider and no publishing on.
#   install.sh keys FORM ENV   optional: copies only the keys of outside services from an existing .env into the form. Nothing uses them yet
#   install.sh files FORM  FORM = your filled copy of infra/deploy/server.env.example. Makes the missing internal secrets once, puts all
#                          settings into /etc/brain-nexus, makes the internal certificates, installs the backup job and the command bn
#   install.sh build       staging rules only: makes the three images from this release folder (production takes them by digest)
#   install.sh check       settings accepted? images there?
#   install.sh database    PostgreSQL, roles, databases of the application, Temporal and Keycloak
#   install.sh temporal    tables, server and namespace of the workflow server
#   install.sh backup      the first encrypted backup away from this server (the migration refuses without it)
#   install.sh migrate     tables of the application
#   install.sh start       sign-in provider, then everything
#   install.sh health      what a person would look at; ends with an error if anything is not right
# Afterwards `bn` is the command for everything else: bn ps, bn logs --tail 100 backend, bn stop proxy. Never: bn down -v
set -euo pipefail
E=/etc/brain-nexus
die() { echo "install: $*" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || die "run with sudo"
REL="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"; D="$REL/infra/deploy"
say() { echo "install: $*"; }
val() { sed -n "s/^$1=//p" "$E/${2:-deploy.env}" | tail -1; }
step="${1:-}"

if [ "$step" = keys ]; then
  python3 "$D/host/make_server_files.example.py" "${2:?the form}" --take-keys "${3:?the existing .env}"
  say "keys done. Delete the .env now: shred -u $3"; exit 0
fi
if [ "$step" = files ]; then
  FORM="${2:?your filled copy of infra/deploy/server.env.example}"; was="$(sed -n 's/^BN_DEPLOY_ENV=//p' "$E/deploy.env" 2>/dev/null | tail -1 || true)"
  env="$(sed -n 's/^BN_DEPLOY_ENV=//p' "$FORM" | tail -1 | tr -d "\r\"' ")"; SRC="$(cd "$(dirname "$FORM")" && pwd)/$env/etc-brain-nexus"
  [ -z "$was" ] || [ "$was" = "$env" ] || die "this server is installed as $was; $env needs a server of its own"
  python3 "$D/host/make_server_files.example.py" "$FORM" || die "fill what is missing in $FORM, then repeat"
  [ -s "$SRC/deploy.env" ] && [ -s "$SRC/secrets/app.env" ] || die "$SRC does not hold the files"
  install -d -m 0750 "$E" "$E/proxy"; install -d -m 0700 "$E/secrets"
  install -m 0640 "$SRC/deploy.env" "$SRC/backend.config.env" "$SRC/backup.env" "$SRC/backup-recipients.txt" "$E/"
  install -m 0644 "$SRC/proxy/Caddyfile" "$SRC/proxy/auth.caddy" "$E/proxy/"
  install -m 0600 "$SRC"/secrets/* "$E/secrets/"
  install -d -o 10002 -g 10002 -m 0700 /var/lib/brain-nexus/caddy/data /var/lib/brain-nexus/caddy/config /var/log/brain-nexus/caddy
  install -d -m 0755 /var/lib/node_exporter/textfile; install -d -m 0750 /var/backups/brain-nexus /var/backups/brain-nexus/premigrate
  # A link from the beginning: otherwise the first container makes a folder of this name and the backup cannot replace it.
  if [ ! -e /var/backups/brain-nexus/premigrate/CURRENT ]; then
    install -d -m 0755 /var/backups/brain-nexus/premigrate/none; ln -s none /var/backups/brain-nexus/premigrate/CURRENT; fi
  if [ ! -e "$E/pg-tls" ]; then bash "$D/host/internal_certs.example.sh" "$E" "$(val BN_TEMPORAL_TLS_SERVER_NAME)"; else say "certificates exist, kept"; fi
  install -m 0755 "$D/backup/backup.example.sh" /usr/local/sbin/brain-nexus-backup; install -m 0644 "$D/backup/consistent_dump.sh" /usr/local/sbin/
  install -m 0755 "$D/host/idp_admin.example.sh" /usr/local/sbin/idp_admin.sh
  for u in service timer; do install -m 0644 "$D/backup/brain-nexus-backup.$u.example" "/etc/systemd/system/brain-nexus-backup.$u"; done
  systemctl daemon-reload
  cat >/usr/local/sbin/bn <<B
#!/usr/bin/env bash
# Docker Compose for Brain Nexus with all its files (written by install.sh). Never: bn down -v
unset BN_DEPLOY_ENV   # deploy.env says which installation this is; an exported value would win and reach the other one
exec docker compose -f $D/compose.yml -f $D/topology/compose.workers.yml -f $D/topology/compose.workers-mtls.yml -f $D/topology/compose.db-tls.yml \\
  -f $D/topology/compose.proxy.yml -f $D/topology/compose.idp.yml --env-file $E/deploy.env --profile bundled-db --profile bundled-temporal "\$@"
B
  chmod 0755 /usr/local/sbin/bn
  say "files are in $E. Take $E/internal-ca/ca.key to a safe place away from this server"; exit 0
fi

[ -r "$E/deploy.env" ] || die "first: install.sh files FORM"
export BN_DEPLOY_ENV; BN_DEPLOY_ENV="$(val BN_DEPLOY_ENV)"
bn() { /usr/local/sbin/bn "$@"; }
psql_in() { bn exec -T postgres sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres'; }
has() { [ "$(printf '%s' "$1" | bn exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d postgres')" = 1 ]; }
py() { bn exec -T "$1" python -c "import urllib.request as u; print(u.urlopen('$2', timeout=5).read().decode()[:400])"; }

case "$step" in
  build)
    [ "$BN_DEPLOY_ENV" = staging ] || die "production needs images by digest (GitHub -> Actions -> Release images)"
    # one after the other: together they need more memory than a small server has. BN_BUILD_ARGS: e.g. another source of the uv image
    for x in "BN_BACKEND_IMAGE backend/Dockerfile" "BN_MEDIA_WORKER_IMAGE backend/Dockerfile --target media --build-arg BUILD_JOBS=4" "BN_FRONTEND_IMAGE frontend/Dockerfile"; do
      read -r name file more <<<"$x"; ref="$(val "$name")"; case "$ref" in *@*) die "$name is a digest: nothing to build" ;; esac
      say "building $ref (the media image takes longest)"; extra=""; [ "$file" = frontend/Dockerfile ] || extra="${BN_BUILD_ARGS:-}"
      docker build -q -f "$REL/apps/$file" $more $extra -t "$ref" "$REL"; done ;;
  check)
    bn config --quiet; say "compose accepts the settings"
    case "$(val BN_BACKEND_IMAGE)" in *@sha256:*) bn --profile temporal-setup pull --quiet ;; *) [ "$BN_DEPLOY_ENV" = staging ] || die "production needs images by digest"
      for n in BACKEND FRONTEND MEDIA_WORKER; do docker image inspect "$(val "BN_${n}_IMAGE")" >/dev/null 2>&1 || die "no image $(val "BN_${n}_IMAGE"): first install.sh build"; done; say "images made on this server: there" ;; esac
    bn run --rm --no-deps -T backend python -m brain_nexus.config.check >/tmp/bn-check.json || { grep -A12 '"refusals"' /tmp/bn-check.json; die "the application refuses these settings"; }
    for r in core media; do bn run --rm --no-deps -T "worker-$r" python -m brain_nexus.workflows.worker_main check --role "$r" >/dev/null || die "worker $r refuses these settings"; done
    say "API and both workers accept the settings" ;;
  database)
    bn up -d --wait postgres
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py provision
    if ! has "select 1 from pg_roles where rolname='temporal'"; then
      pw="$(val POSTGRES_PWD secrets/temporal.env)"; [[ "$pw" =~ ^[A-Za-z0-9]{32,}$ ]] || die "POSTGRES_PWD in temporal.env must be 32 or more letters and digits"
      printf '%s\n' "SET log_statement='none'; SET log_min_error_statement='panic';" "CREATE ROLE temporal LOGIN PASSWORD '$pw';" | psql_in; fi
    for db in temporal temporal_visibility; do has "select 1 from pg_database where datname='$db'" || printf '%s\n' "CREATE DATABASE $db OWNER temporal;" "REVOKE ALL ON DATABASE $db FROM PUBLIC;" | psql_in; done
    has "select 1 from pg_roles where rolname='keycloak'" || /usr/local/sbin/idp_admin.sh database
    bn create >/dev/null 2>&1 || bn create   # makes the storage of the services: the first backup copies it
    say "databases ready" ;;
  temporal)
    bn run --rm --no-deps -T temporal-schema; bn up -d --wait temporal; bn run --rm --no-deps -T temporal-namespace ;;
  backup)
    [ -s "$E/rclone.conf" ] || die "first: rclone config --config $E/rclone.conf   (remote \"offsite\")"
    systemctl start brain-nexus-backup.service || { journalctl -u brain-nexus-backup.service -n 30 --no-pager; die "no backup"; }
    journalctl -u brain-nexus-backup.service -n 2 --no-pager -o cat; systemctl enable --now brain-nexus-backup.timer; say "backup made; the timer makes one every night" ;;
  migrate)
    bn run --rm --no-deps -T migrate
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py status | tee /dev/stderr | grep -q '"up_to_date": true' || die "the database is not up to date" ;;
  start)
    # also the safety of an update and of the way back: a program never runs on tables of another release
    bn up -d --wait postgres
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py status 2>/dev/null | grep -q '"up_to_date": true' \
      || die "the tables do not belong to this release. Newer release: backup, then migrate. Older release: only a restore helps (DEPLOYMENT_HANDOVER.md, Rollback)"
    m=/var/lib/brain-nexus/data-move
    [ ! -s "$m" ] || grep -q '^finished ' "$m" || die "moved data waits for its last step: move_data.sh finish"
    p=/var/lib/brain-nexus/promotion   # promote.sh: from staging to production rules, or the way back
    [ ! -s "$p" ] || grep -q '^finished ' "$p" || die "the switch of this server is not ended: move_data.sh restore and finish, or promote.sh back --confirm staging"
    [ ! -s "$p" ] || echo "started $(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$p"
    bn up -d --wait --wait-timeout 420 idp; /usr/local/sbin/idp_admin.sh setup
    bn up -d --wait --wait-timeout 420; bn restart proxy >/dev/null 2>&1; bn up -d --wait --wait-timeout 120   # reads a changed Caddyfile
    bn ps --format 'table {{.Service}}\t{{.Status}}' ;;
  health)
    host="$(val BN_PUBLIC_HOST)"; auth="$(val BN_AUTH_HOST)"; bad=0; k="${BN_INSTALL_CURL:-}"
    c() { local got; got="$(curl $k -s -m 20 -o /dev/null -w '%{http_code}' "$2" || true)"; [ "$got" = "$1" ] && say "ok    $3" || { say "NOT   $3: $got instead of $1"; bad=1; }; }
    c 200 "https://$host/" "website over https"; c 308 "http://$host/" "http goes to https"
    c 200 "https://$auth/realms/brain-nexus/.well-known/openid-configuration" "sign-in provider"; c 404 "https://$auth/admin/" "its administration is closed from outside"
    c 404 "https://$host/webhooks/heygen" "no webhook is open"
    py backend http://127.0.0.1:8000/readyz | grep -q '"ready"' && say "ok    API ready" || { say "NOT   API"; bad=1; }
    for r in core media; do py "worker-$r" http://127.0.0.1:8091/status | grep -q polling && say "ok    worker $r takes work" || { say "NOT   worker $r"; bad=1; }; done
    n="$(bn ps -a --format '{{.Service}} {{.Status}}' | grep -vE 'healthy\)' || true)"; [ -z "$n" ] && say "ok    every service healthy" || { say "NOT   healthy: $n"; bad=1; }
    p="$(docker ps --format '{{.Ports}}' | grep -oE '(0\.0\.0\.0|\[::\]):[0-9]+->' | sort -u | tr '\n' ' ')"; say "open to the outside: $p"
    [ "$bad" = 0 ] || die "not healthy" ;;
  *) sed -n '5,17p' "$0" >&2; exit 2 ;;
esac
say "$step done"
