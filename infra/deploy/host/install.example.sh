#!/usr/bin/env bash
# BRAIN NEXUS first installation on one Ubuntu 24.04 server, in the only order that works. TEMPLATE: run as root on the server
# after host/bootstrap.example.sh, from the release folder. Every step can be repeated; it stops at the first problem.
# Production HOLD: this installs the application. It switches no paid provider and no publishing on by itself: the switches are in the form,
# and behind each of them the program still asks for what people approved (DEPLOYMENT_HANDOVER.md, section 11).
#   install.sh keys FORM ENV   optional: copies only the keys of outside services from an existing .env into the form. Nothing uses them yet
#   install.sh files FORM  FORM = your filled copy of infra/deploy/server.env.example. Makes the missing internal secrets once, puts all
#                          settings into /etc/brain-nexus, makes the internal certificates, installs the backup job and the command bn
#   install.sh switch FORM on an installed server, after a switch in the form was changed: files, check, start and health in one command, also back
#   install.sh build       staging rules only: makes the three images from this release folder (production takes them by digest)
#   install.sh check       settings accepted? images there?
#   install.sh database    PostgreSQL, roles, databases of the application, Temporal and Keycloak
#   install.sh temporal    tables, server and namespace of the workflow server
#   install.sh backup      the first encrypted backup away from this server (the migration refuses without it)
#   install.sh migrate     tables of the application
#   install.sh start       sign-in provider, then everything
#   install.sh health      what a person would look at; ends with an error if anything is not right
#   install.sh read-accounts   only by hand, a person at a terminal: plan, voices, presenters and balance of the provider accounts. Free reads.
#                          Normally not needed: the worker for real content does it by itself once a day while real content is open
#   install.sh cloudinary      only with BN_CLOUDINARY_ENABLED=1, by ONE person at a terminal, once: asks for name and limits. From then on
#                          finished media is also kept at Cloudinary; the page Media Storage does the same. `cloudinary-stop` ends every new upload, `cloudinary-status` only looks
# Afterwards `bn` is the command for everything else: bn ps, bn logs --tail 100 backend, bn stop proxy. Never: bn down -v
set -euo pipefail
E=/etc/brain-nexus
die() { echo "install: $*" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || die "run with sudo"
REL="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"; D="$REL/infra/deploy"
say() { echo "install: $*"; }
val() { sed -n "s/^$1=//p" "$E/${2:-deploy.env}" | tail -1; }
any_on() { local x; for x in YOUTUBE TELEGRAM FACEBOOK; do [ "$(val "BN_${x}_$1_ENABLED")" != 1 ] || return 0; done; return 1; }  # CONNECT or PUBLISH
goes_out() { [ "$(val BN_RESEARCH_COLLECTION)" = 1 ] || [ "$(val BN_ALERT_DELIVERY_ENABLED)" = 1 ]; }
step="${1:-}"

if [ "$step" = keys ]; then
  python3 "$D/host/make_server_files.example.py" "${2:?the form}" --take-keys "${3:?the existing .env}"
  say "keys done. Delete the .env now: shred -u $3"; exit 0
fi
if [ "$step" = switch ]; then
  [ -r "$E/deploy.env" ] || die "only on an installed server. First: install.sh files FORM, and the steps after it"; me="$D/host/install.example.sh"
  bash "$me" files "${2:?your filled form}"; for s in check start health; do bash "$me" $s; done; say "switch done: the server runs with the switches of the form"; exit 0
fi
if [ "$step" = files ]; then
  FORM="${2:?your filled copy of infra/deploy/server.env.example}"; was="$(sed -n 's/^BN_DEPLOY_ENV=//p' "$E/deploy.env" 2>/dev/null | tail -1 || true)"
  env="$(sed -n 's/^BN_DEPLOY_ENV=//p' "$FORM" | tail -1 | tr -d "\r\"' ")"; SRC="$(cd "$(dirname "$FORM")" && pwd)/$env/etc-brain-nexus"
  [ -z "$was" ] || [ "$was" = "$env" ] || die "this server is installed as $was; $env needs a server of its own"
  python3 "$D/host/make_server_files.example.py" "$FORM" || die "fill what is missing in $FORM, then repeat"
  [ -s "$SRC/deploy.env" ] && [ -s "$SRC/secrets/app.env" ] || die "$SRC does not hold the files"
  made() { [ "$(sed -n "s/^$1=//p" "$SRC/deploy.env" | tail -1)" = 1 ]; }
  # a server from before this worker existed has no certificate for it: known before anything is changed
  later=""; if made BN_RESEARCH_COLLECTION && [ -e "$E/pg-tls" ] && [ ! -s "$E/temporal-tls/worker-research/client.crt" ]; then later=worker-research
    [ -s "$E/internal-ca/ca.key" ] || die "the worker for collection needs a certificate of its own. Bring $E/internal-ca/ca.key back from its safe place for this command, then repeat. Nothing was changed"; fi
  install -d -m 0750 "$E" "$E/proxy"; install -d -m 0700 "$E/secrets"
  install -m 0640 "$SRC/deploy.env" "$SRC/backend.config.env" "$SRC/backup.env" "$SRC/backup-recipients.txt" "$E/"
  install -m 0644 "$SRC/proxy/Caddyfile" "$SRC/proxy/auth.caddy" "$E/proxy/"
  install -m 0600 "$SRC"/secrets/* "$E/secrets/"
  # what people confirmed (no secret). What was read of the accounts stays
  install -d -m 0755 "$E/generation"; install -d -o 10001 -g 10001 -m 0700 "$E/generation/accounts"; find "$E/generation" -maxdepth 1 -type f -delete
  for x in "$SRC"/generation/*; do [ ! -f "$x" ] || install -m 0644 "$x" "$E/generation/"; done
  install -d -o 10002 -g 10002 -m 0700 /var/lib/brain-nexus/caddy/data /var/lib/brain-nexus/caddy/config /var/log/brain-nexus/caddy
  install -d -m 0755 /var/lib/node_exporter/textfile; install -d -m 0750 /var/backups/brain-nexus /var/backups/brain-nexus/premigrate
  # A link from the beginning: otherwise the first container makes a folder of this name and the backup cannot replace it.
  if [ ! -e /var/backups/brain-nexus/premigrate/CURRENT ]; then
    install -d -m 0755 /var/backups/brain-nexus/premigrate/none; ln -s none /var/backups/brain-nexus/premigrate/CURRENT; fi
  if [ ! -e "$E/pg-tls" ]; then bash "$D/host/internal_certs.example.sh" "$E" "$(val BN_TEMPORAL_TLS_SERVER_NAME)"; else say "certificates exist, kept"; fi
  [ -z "$later" ] || bash "$D/host/internal_certs.example.sh" "$E" "$(val BN_TEMPORAL_TLS_SERVER_NAME)" 365 "$later"
  install -m 0755 "$D/backup/backup.example.sh" /usr/local/sbin/brain-nexus-backup; install -m 0644 "$D/backup/consistent_dump.sh" /usr/local/sbin/
  install -m 0755 "$D/host/idp_admin.example.sh" /usr/local/sbin/idp_admin.sh
  for u in service timer; do install -m 0644 "$D/backup/brain-nexus-backup.$u.example" "/etc/systemd/system/brain-nexus-backup.$u"; done
  systemctl daemon-reload
  more=""; ! any_on CONNECT || more+=" -f $D/topology/compose.youtube-connect.yml"
  if any_on PUBLISH; then more+=" -f $D/topology/compose.publisher.yml -f $D/topology/compose.youtube-publish.yml --profile publisher"
  else old="$(docker ps -aq --filter "label=com.docker.compose.project=brain-nexus-$env" --filter label=com.docker.compose.service=worker-publisher 2>/dev/null || true)"
    [ -z "$old" ] || { docker rm -f $old >/dev/null; say "the publisher worker is stopped and removed: nothing is uploaded any more"; }; fi
  if [ "$(val BN_GENERATION_WORKER_ENABLED)" = 1 ]; then more+=" -f $D/topology/compose.generation.yml --profile generation"
  else old="$(docker ps -aq --filter "label=com.docker.compose.project=brain-nexus-$env" --filter label=com.docker.compose.service=worker-generation 2>/dev/null || true)"
    [ -z "$old" ] || { docker rm -f $old >/dev/null; say "the worker for real content is stopped and removed; its files stay"; }; fi
  if [ "$(val BN_CLOUDINARY_ENABLED)" = 1 ]; then more+=" -f $D/topology/compose.cloudinary.yml"  # behind compose.generation.yml
    [ "$(val BN_GENERATION_WORKER_ENABLED)" != 1 ] || more+=" -f $D/topology/compose.cloudinary-generation.yml"; fi
  if [ "$(val BN_ALERT_DELIVERY_ENABLED)" = 1 ]; then more+=" -f $D/topology/compose.guardian-egress.yml"; fi
  if [ "$(val BN_RESEARCH_COLLECTION)" = 1 ]; then more+=" -f $D/topology/compose.research.yml --profile research"
  else old="$(docker ps -aq --filter "label=com.docker.compose.project=brain-nexus-$env" --filter label=com.docker.compose.service=worker-research 2>/dev/null || true)"
    [ -z "$old" ] || { docker rm -f $old >/dev/null; say "the worker for collection is stopped and removed: no website is read any more; what was collected stays"; }; fi
  # the rule before the networks: neither program has a way out for one moment without it. It goes only when nobody needs it
  if goes_out; then bash "$D/host/egress_firewall.example.sh"
  elif [ -x /usr/local/sbin/brain-nexus-egress-firewall ] && [ -z "$(docker ps -q --filter "network=brain-nexus-$env-guardian-egress" 2>/dev/null)" ]; then bash "$D/host/egress_firewall.example.sh" remove; fi
  cat >/usr/local/sbin/bn <<B
#!/usr/bin/env bash
# Docker Compose for Brain Nexus with all its files (written by install.sh). Never: bn down -v
unset BN_DEPLOY_ENV   # deploy.env says which installation this is; an exported value would win and reach the other one
exec docker compose -f $D/compose.yml -f $D/topology/compose.workers.yml -f $D/topology/compose.workers-mtls.yml -f $D/topology/compose.db-tls.yml \\
  -f $D/topology/compose.proxy.yml -f $D/topology/compose.idp.yml$more --env-file $E/deploy.env --profile bundled-db --profile bundled-temporal "\$@"
B
  chmod 0755 /usr/local/sbin/bn
  say "files are in $E. Take $E/internal-ca/ca.key to a safe place away from this server"; exit 0
fi

[ -r "$E/deploy.env" ] || die "first: install.sh files FORM"
export BN_DEPLOY_ENV; BN_DEPLOY_ENV="$(val BN_DEPLOY_ENV)"
bn() { /usr/local/sbin/bn "$@"; }
psql_in() { bn exec -T postgres sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres'; }
has() { [ "$(printf '%s' "$1" | bn exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d postgres')" = 1 ]; }
real() { [ "$(val BN_GENERATION_WORKER_ENABLED)" = 1 ]; }
publishes() { any_on PUBLISH; }
collects() { [ "$(val BN_RESEARCH_COLLECTION)" = 1 ]; }
store() { bn run --rm --no-deps -T backend python scripts/cloudinary_tool.py server-status; }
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
    say "API and both workers accept the settings"
    if publishes; then bn run --rm --no-deps -T worker-publisher python -m brain_nexus.workflows.worker_main check --role publisher >/dev/null || die "worker publisher refuses these settings"
      say "the publisher worker accepts the settings. It uploads only what people released: page Publishing says what is missing"; fi
    if collects; then bn run --rm --no-deps -T worker-research python -m brain_nexus.workflows.worker_main check --role research >/dev/null || die "worker research refuses these settings"
      say "the worker for collection accepts the settings; it reads only sources that two people approved"; fi
    if real; then bn run --rm --no-deps -T worker-generation python -m brain_nexus.workflows.worker_main check --role generation >/tmp/bn-gen.json 2>&1 \
        || { tail -c 600 /tmp/bn-gen.json >&2; die "the worker for real content refuses these settings"; }
      say "the worker for real content accepts the settings; it orders nothing until two people open it on the page Spending approvals"; fi ;;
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
    ! goes_out || brain-nexus-egress-firewall check || die "nothing was started: the way out of collection and alerts is not limited. Repeat: install.sh files FORM"
    bn up -d --wait --wait-timeout 420 idp; /usr/local/sbin/idp_admin.sh setup
    # files that people replaced under the same name are read only by a new container
    ! real || bn up -d --no-deps --force-recreate backend worker-core worker-generation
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
    if real; then py worker-generation http://127.0.0.1:8091/status | grep -q polling && say "ok    worker generation takes work" || { say "NOT   worker generation"; bad=1; }
      [ -n "$(find "$E/generation/accounts" -name provider_accounts.json -mtime -7 2>/dev/null)" ] || say "LOOK  provider accounts not read in the last 7 days. Right while nobody opened real content; otherwise: bn logs worker-generation"
    else say "off   real AI content"; fi
    if publishes; then py worker-publisher http://127.0.0.1:8091/status | grep -q polling && say "ok    worker publisher takes work" || { say "NOT   worker publisher"; bad=1; }
      said="$(brain-nexus-publisher-firewall check 2>&1)" && say "ok    $said" || { say "NOT   the way out of the upload program is not limited: publisher_firewall.example.sh"; bad=1; }
      for x in Telegram Facebook; do [ "$(val "BN_${x^^}_PUBLISH_ENABLED")" != 1 ] || grep -q "$x" <<<"$said" || { say "NOT   the firewall refuses $x: publisher_firewall.example.sh ${x,,}"; bad=1; }; done
    else say "off   publishing by the application"; fi
    if collects; then py worker-research http://127.0.0.1:8091/status | grep -q polling && say "ok    worker research takes work" || { say "NOT   worker research"; bad=1; }
    else say "off   automatic collection from websites"; fi
    if [ "$(val BN_ALERT_DELIVERY_ENABLED)" = 1 ]; then say "on    alerts to people: send the test message on the page Alert receivers and have the person confirm it"
    else say "off   alerts outside the application"; fi
    if goes_out; then said="$(brain-nexus-egress-firewall check 2>&1)" && say "ok    $said" || { say "NOT   $said"; bad=1; }; fi
    if [ "$(val BN_CLOUDINARY_ENABLED)" = 1 ]; then store >/dev/null 2>&1 && say "ok    finished media also goes to Cloudinary" \
        || say "LOOK  nothing goes to Cloudinary (media is kept on this server): the Super Admin connects it on the page Media Storage"
    else say "off   media at Cloudinary"; fi
    n="$(bn ps -a --format '{{.Service}} {{.Status}}' | grep -vE 'healthy\)' || true)"; [ -z "$n" ] && say "ok    every service healthy" || { say "NOT   healthy: $n"; bad=1; }
    # also a website on one fixed address of the server; only loopback is not "outside"
    p="$(docker ps --format '{{.Ports}}' | { grep -oE '[^ ,]+:[0-9]+->' || true; } | { grep -vE '^(127\.|\[::1\])' || true; } | sort -u | tr '\n' ' ')"; say "open to the outside: ${p:-nothing}"
    [ "$bad" = 0 ] || die "not healthy" ;;
  read-accounts)
    real || die "BN_REAL_CONTENT_ENABLED is 0"; new=/run/brain-nexus/accounts-new
    # the program itself refuses to do this for anybody but a person at a terminal
    bn run --rm --no-deps -v "$E/generation/accounts:$new" -e BN_PROVIDER_ACCOUNTS=$new/provider_accounts.json -e BN_HEYGEN_CATALOG=$new/heygen_catalog.json \
      worker-generation python scripts/activate_benchmark.py --read-accounts ;;
  cloudinary|cloudinary-stop)
    # the program refuses anybody but a person at a terminal. No request to Cloudinary, no cost: it is one record with limits
    [ "$step" = cloudinary-stop ] || [ "$(val BN_CLOUDINARY_ENABLED)" = 1 ] || die "BN_CLOUDINARY_ENABLED is 0 in the form"
    w=activate; [ "$step" = cloudinary ] || w=stop
    bn run --rm --no-deps backend python scripts/cloudinary_tool.py "server-$w" "${@:2}" ;;
  cloudinary-status) store || true ;;
  *) sed -n '6,21p' "$0" >&2; exit 2 ;;
esac
say "$step done"
