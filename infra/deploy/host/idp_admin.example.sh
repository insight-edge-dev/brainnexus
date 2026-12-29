#!/usr/bin/env bash
# BRAIN NEXUS accounts at the sign-in provider (topology/compose.idp.yml, PROPOSED). TEMPLATE: run as root on the server.
#   idp_admin.sh database              once, before the first start: role and database `keycloak` in the bundled PostgreSQL
#   idp_admin.sh setup                 at every start (install.sh does it): console address, e-mail, the account with which the
#                                      application manages people. For people themselves the page People & Access is the way
#   idp_admin.sh super-admins          part of setup, alone: whether Super Admins need the authenticator (BN_SUPER_ADMIN_PASSWORD_ONLY)
#   idp_admin.sh first-admin EMAIL     the first Super Admin's account; prints the command that makes it one
#   idp_admin.sh add EMAIL bn-platform-admins    account of a further Super Admin; prints the next command. All other people: in the app
#   idp_admin.sh groups EMAIL GROUP... exactly these groups from now on (the roles in the app are a second, separate limit)
#   idp_admin.sh disable|enable EMAIL  sign-in off / on. The person's open session ends in the app: Team -> Suspend or Remove
#   idp_admin.sh reset-password EMAIL  new one-time password (when no e-mail can be sent)
#   idp_admin.sh reset-authenticator EMAIL   lost phone: after checking by voice or in person who is asking
#   idp_admin.sh list                  accounts: state, address checked, groups
#   idp_admin.sh console-account NAME  personal account for the console, over the SSH tunnel
# The person sets their own password and authenticator: with e-mail configured through a one-time link (24 h), otherwise with a
# one-time password that is shown ONCE here and only on a terminal; it must be replaced at the first sign-in. Without e-mail
# nobody has proved the address: add --address-checked, which says that YOU checked it with the person.
# No password is an argument of any command, and none is stored. Settings: BN_DEPLOY_ENV=staging|production.
set -euo pipefail
P="${BN_COMPOSE_PROJECT:-brain-nexus-${BN_DEPLOY_ENV:?staging|production}}"
usage() { sed -n '3,15p' "$0" >&2; exit 2; }
cid() { docker ps -q --filter "label=com.docker.compose.project=$P" --filter "label=com.docker.compose.service=$1" | head -1 | grep . \
  || { echo "idp: service $1 of $P does not run" >&2; exit 2; }; }
checked=0; args=()
for a in "$@"; do if [ "$a" = --address-checked ]; then checked=1; else args+=("$a"); fi; done
set -- "${args[@]}"; cmd="${1:-}"; [ -n "$cmd" ] || usage; shift

if [ "$cmd" = database ]; then
  f="${BN_IDP_SECRETS_FILE:-/etc/brain-nexus/secrets/idp.env}"
  pw="$(sed -n 's/^KC_DB_PASSWORD=//p' "$f" | tr -d '\r')"
  [[ "$pw" =~ ^[A-Za-z0-9]{32,}$ ]] || { echo "idp: KC_DB_PASSWORD in $f must be 32 or more letters and digits (openssl rand -hex 32)" >&2; exit 2; }
  # its first start holds one lock while it makes its tables, longer than the 60 s the server allows everybody else
  # over standard input: never in a process list or a log
  printf '%s\n' "SET log_statement='none'; SET log_min_error_statement='panic';" "CREATE ROLE keycloak LOGIN PASSWORD '$pw';" \
    "ALTER ROLE keycloak SET idle_in_transaction_session_timeout='15min';" 'CREATE DATABASE keycloak OWNER keycloak;' 'REVOKE ALL ON DATABASE keycloak FROM PUBLIC;' \
    | docker exec -i "$(cid postgres)" sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres'
  echo "idp: role and database keycloak made"; exit 0
fi

case "$cmd" in
  setup|super-admins|list) [ $# -eq 0 ] || usage ;;
  first-admin) [ $# -eq 1 ] || usage; set -- "$1" bn-platform-admins ;;
  add|groups) [ $# -ge 2 ] || usage ;;
  disable|enable|reset-password|reset-authenticator|console-account) [ $# -eq 1 ] || usage ;;
  *) usage ;;
esac
case "$cmd" in
  setup|super-admins|list) ;;
  console-account) [[ "$1" =~ ^[a-z][a-z0-9._-]{2,31}$ ]] || { echo "idp: NAME must be 3-32 lower-case letters or digits" >&2; exit 2; } ;;
  *) [[ "$1" =~ ^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{3,190}$ ]] || { echo "idp: not an e-mail address" >&2; exit 2; } ;;
esac
for g in "${@:2}"; do [[ "$g" =~ ^bn-[a-z-]+$ ]] || { echo "idp: $g is not a group" >&2; exit 2; }; done
# the same line that the API reads (made by install.sh files from BN_SUPER_ADMIN_PASSWORD_ONLY): both sides always agree
alone=0; ! grep -qE '^BN_OIDC_MFA_EXEMPT_ROLES=.*platform_admin' "${BN_BACKEND_CONFIG_FILE:-/etc/brain-nexus/backend.config.env}" 2>/dev/null || alone=1
c="$(cid idp)"; tty=0; if [ -t 1 ] || [ "${BN_IDP_SHOW_ONE_TIME:-0}" = 1 ]; then tty=1; fi

# Everything below runs inside the provider's container; the service account's secret is already in its environment.
docker exec -i "$c" bash -s -- "$cmd" "$checked" "$tty" "$alone" "$@" <<'INNER'
set -euo pipefail
cmd="$1"; checked="$2"; tty="$3"; alone="$4"; shift 4
R=brain-nexus; cfg="$(mktemp -d)"; trap 'rm -rf "$cfg"' EXIT
export KC_CLI_CLIENT_SECRET="$KC_BOOTSTRAP_ADMIN_CLIENT_SECRET"
k() { /opt/keycloak/bin/kcadm.sh "$@" --config "$cfg/k"; }
die() { echo "idp: $*" >&2; exit 1; }
k config credentials --server http://localhost:8080 --realm master --client "$KC_BOOTSTRAP_ADMIN_CLIENT_ID" >/dev/null 2>&1 \
  || die "the service account cannot sign in (KC_BOOTSTRAP_ADMIN_CLIENT_SECRET of the FIRST start?)"
esc() { printf '%s' "$1" | sed 's/[\\"]/\\&/g'; }
uid() { k get users -r "${2:-$R}" -q "$3=$1" -q exact=true -c | tr -d '\n' | sed -n 's/^\[ *{ *"id" *: *"\([0-9a-f-]*\)".*/\1/p'; }
need() { id="$(uid "$1" "$R" email)"; [ -n "$id" ] || die "no account with this address"; }
one_time() { # user id, realm, extra words
  [ "$tty" = 1 ] || die "a one-time password is shown on a terminal only"
  local pw; pw="$(head -c 48 /dev/urandom | base64 | tr -dc 'A-HJ-NP-Za-km-z2-9' | head -c 20)"; [ ${#pw} -eq 20 ] || die "no random data"
  printf '{"type":"password","temporary":true,"value":"%s"}' "$pw" | k update "users/$1/reset-password" -r "$2" -n -f - >/dev/null
  echo "idp: one-time password, shown once, to be replaced at the first sign-in:  $pw"
}
gids() { tr '{' '\n' | sed -n 's/^"id":"\([0-9a-f-]*\)","name":"\([^"]*\)".*/\2 \1/p'; }
member() { k get "users/$1/groups" -r "$R" -c </dev/null | gids | grep -q "^$2 "; }
objects() { tr -d '\n' | sed 's/^\[//; s/\]$//; s/},{"id"/}\n{"id"/g'; echo; }
# Super Admins with the password alone (alone=1), or with the authenticator again (alone=0). Again and again the same result. The condition
# sits in front of the code: "not for people with this role". It counts only after its setting is stored. No authenticator is deleted.
# Somebody who also has another group that needs the second step is still asked for the code.
super_admins() {
  local g=bn-platform-admins role=password-only-sign-in flow="authentication/flows/bn%20authenticator/executions" gid x row todo
  gid="$(k get groups -r "$R" -q max=100 -c | gids | sed -n "s/^$g //p")"; [ -n "$gid" ] || die "no group $g"
  if [ "$alone" != 1 ]; then
    k add-roles -r "$R" --gname "$g" --rolename second-factor-required
    if k get "roles/$role" -r "$R" >/dev/null 2>&1; then
      k remove-roles -r "$R" --gname "$g" --rolename "$role"
      x="$(k get "$flow" -r "$R" -c | objects | sed -n '/"alias":"bn not password only"/s/^{"id":"\([0-9a-f-]*\)".*/\1/p')"
      [ -z "$x" ] || k delete "authentication/executions/$x" -r "$R"
      k delete "roles/$role" -r "$R"
    fi
    echo "idp: Super Admins sign in with password and authenticator"; return
  fi
  k get "roles/$role" -r "$R" >/dev/null 2>&1 || k create roles -r "$R" -s "name=$role" -s 'description=No authenticator code at sign-in. Never sent to the application.' >/dev/null
  row="$(k get "$flow" -r "$R" -c | objects | grep '"alias":"bn not password only"' || true)"
  if [ -z "$row" ]; then
    x="$(k create "$flow/execution" -r "$R" -i -b '{"provider":"conditional-user-role"}')"
    k create "authentication/executions/$x/config" -r "$R" -b "{\"alias\":\"bn not password only\",\"config\":{\"condUserRole\":\"$role\",\"negate\":\"true\"}}" >/dev/null
    row="$(k get "$flow" -r "$R" -c | objects | grep "\"id\":\"$x\"")" || die "the condition was not stored"
  fi
  printf '%s' "$row" | sed 's/"requirement":"[A-Z]*"/"requirement":"REQUIRED"/' | k update "$flow" -r "$R" -n -f -
  k get "$flow" -r "$R" -c | objects | grep '"alias":"bn not password only"' | grep -q '"requirement":"REQUIRED"' || die "the condition does not count"
  k add-roles -r "$R" --gname "$g" --rolename "$role"
  k remove-roles -r "$R" --gname "$g" --rolename second-factor-required
  for x in $(k get "groups/$gid/members" -r "$R" -q max=100 -c | objects | sed -n 's/^{"id":"\([0-9a-f-]*\)".*/\1/p'); do
    row="$(k get "users/$x" -r "$R" -c </dev/null | tr -d '\n')"
    case "$row" in *'"CONFIGURE_TOTP"'*) ;; *) continue ;; esac
    todo="$(printf '%s' "$row" | sed -n 's/.*"requiredActions":\[\([^]]*\)\].*/\1/p' | tr ',' '\n' | { grep -v CONFIGURE_TOTP || true; } | tr '\n' ',' | sed 's/,*$//')"
    k update "users/$x" -r "$R" -s "requiredActions=[$todo]" </dev/null
  done
  echo "idp: Super Admins sign in with the password alone"
}
signs_out() { k create "users/$1/logout" -r "$R" -b '{}' >/dev/null; }

case "$cmd" in
  super-admins) super_admins ;;
  setup)
    if [ -n "${BN_IDP_SMTP_HOST:-}" ]; then
      printf '{"smtpServer":{"host":"%s","port":"%s","from":"%s","fromDisplayName":"Brain Nexus","starttls":"%s","auth":"%s","user":"%s","password":"%s"}}' \
        "$(esc "$BN_IDP_SMTP_HOST")" "$BN_IDP_SMTP_PORT" "$(esc "${BN_IDP_SMTP_FROM:?set BN_IDP_SMTP_FROM}")" "$BN_IDP_SMTP_STARTTLS" "$BN_IDP_SMTP_AUTH" \
        "$(esc "${BN_IDP_SMTP_USER:-}")" "$(esc "${BN_IDP_SMTP_PASSWORD:-}")" | k update "realms/$R" -m -f -
      k update "realms/$R" -s resetPasswordAllowed=true
      echo "idp: e-mail set"
    else
      k update "realms/$R" -s resetPasswordAllowed=false   # a link that can never arrive is not offered
      echo "idp: NO e-mail: links and password recovery are off (reset-password is the way)"
    fi
    # groups that came later than the first installation (a new realm has them from idp/realm.json)
    for g in bn-billing-approvers bn-release-reviewers bn-release-approvers; do
      grep -q "^$g " <<<"$(k get groups -r "$R" -q max=100 -c </dev/null | gids)" || k create groups -r "$R" -s "name=$g" </dev/null >/dev/null 2>&1 || die "the group $g could not be made"
      k add-roles -r "$R" --gname "$g" --rolename second-factor-required </dev/null
    done
    super_admins
    # The application's own account (ADR-0086, PROPOSED): people of this realm, nothing else. Again and again the same result.
    if [ -n "${BN_IDP_PEOPLE_SECRET:-}" ]; then
      [[ "$BN_IDP_PEOPLE_SECRET" =~ ^[A-Za-z0-9]{32,}$ ]] || die "BN_IDP_PEOPLE_SECRET must be 32 or more letters and digits"
      app="$(k get clients -r "$R" -q clientId=brain-nexus-people -c | tr -d '\n' | sed -n 's/^\[ *{ *"id" *: *"\([0-9a-f-]*\)".*/\1/p')"
      about="$(printf '{"clientId":"brain-nexus-people","name":"Accounts of people, managed by the application","enabled":true,"protocol":"openid-connect","publicClient":false,"clientAuthenticatorType":"client-secret","secret":"%s","serviceAccountsEnabled":true,"fullScopeAllowed":true,"standardFlowEnabled":false,"implicitFlowEnabled":false,"directAccessGrantsEnabled":false,"redirectUris":[],"webOrigins":[]}' "$BN_IDP_PEOPLE_SECRET")"
      if [ -n "$app" ]; then printf '%s' "$about" | k update "clients/$app" -r "$R" -m -f -; else app="$(printf '%s' "$about" | k create clients -r "$R" -i -f -)" || die "the application's account could not be made"; fi
      # since 26.8 the provider's administration accepts only a token that was made for it; this scope says so and gives no right
      api="$(k get client-scopes -r "$R" -c | gids | sed -n 's/^kc-admin-api //p')"
      [ -z "$api" ] || k update "clients/$app/default-client-scopes/$api" -r "$R" -n -b '{}'
      k add-roles -r "$R" --uusername service-account-brain-nexus-people --cclientid realm-management --rolename manage-users --rolename view-users
      echo "idp: the application can manage people of this realm"
    fi
    # master = the console's own accounts: used through the SSH tunnel only, so its pages live on that address. Last: this
    # changes who issues the token this script holds, so the token ends here.
    k update realms/master -s "attributes.frontendUrl=$KC_HOSTNAME_ADMIN" -s registrationAllowed=false -s resetPasswordAllowed=false \
      -s bruteForceProtected=true -s failureFactor=5 -s eventsEnabled=true -s eventsExpiration=7776000 -s adminEventsEnabled=true \
      -s 'passwordPolicy=length(14) and notUsername(undefined)' -s otpPolicyCodeReusable=false ;;
  first-admin|add)
    email="$1"; shift
    [ -n "${BN_IDP_SMTP_HOST:-}" ] || [ "$checked" = 1 ] || die "no e-mail is configured: add --address-checked after checking the address with the person"
    [ -n "${BN_IDP_SMTP_HOST:-}" ] || [ "$tty" = 1 ] || die "a one-time password is shown on a terminal only"
    [ -z "$(uid "$email" "$R" email)" ] || die "this address already has an account"
    known="$(k get groups -r "$R" -q max=100 -c)"
    for g in "$@"; do case "$known" in *"\"name\":\"$g\""*) ;; *) die "unknown group $g" ;; esac; done
    groups="$(printf '"%s",' "$@")"; verified=false; [ -n "${BN_IDP_SMTP_HOST:-}" ] || verified=true
    todo='"UPDATE_PASSWORD"'
    case " $* " in " bn-platform-admins ") [ "$alone" = 1 ] || todo="$todo,\"CONFIGURE_TOTP\"" ;; *" bn-platform-admins "*|*" bn-client-admins "*|*" bn-client-approvers "*|*" bn-financial-reviewers "*|*" bn-billing-approvers "*|*" bn-release-reviewers "*|*" bn-release-approvers "*) todo="$todo,\"CONFIGURE_TOTP\"" ;; esac
    id="$(printf '{"username":"%s","email":"%s","enabled":true,"emailVerified":%s,"groups":[%s],"requiredActions":[%s]}' \
      "$email" "$email" "$verified" "${groups%,}" "$todo" | k create users -r "$R" -i -f -)"
    if [ -n "${BN_IDP_SMTP_HOST:-}" ]; then
      # VERIFY_EMAIL first: opening the link is the proof of the address. Without it the provider sends a second e-mail.
      if ! k update "users/$id/execute-actions-email" -r "$R" -n -q lifespan=86400 -b "[\"VERIFY_EMAIL\",$todo]" >"$cfg/out" 2>&1; then
        k delete "users/$id" -r "$R" || true; die "the e-mail could not be sent; no account was made"; fi
      echo "idp: one-time link sent, valid 24 hours"
    else one_time "$id" "$R"; fi
    echo "idp: account made. Subject (sub): $id"
    if [ "$cmd" = first-admin ]; then
      echo "idp: now, once:  bn run --rm --no-deps backend python scripts/deploy_identity.py bootstrap-admin --issuer $KC_HOSTNAME/realms/$R --subject $id --actor owner --confirm-first-admin"
      echo "idp: then the person signs in at https://$BN_PUBLIC_HOST/sign-in?client=platform-operator"
    fi
    if [ "$cmd" = add ]; then case " $* " in *" bn-platform-admins "*)
      echo "idp: now ask for the role (put in the three names and the reason; you type this yourself):"
      echo "  bn run --rm --no-deps backend python scripts/deploy_identity.py request-admin --issuer $KC_HOSTNAME/realms/$R --subject $id --actor SHORT-NAME --person \"FULL NAME\" --requested-by \"YOUR FULL NAME\" --reason \"WHY\""
      echo "idp: then a Super Admin who is there already says yes on the page People & Access" ;; esac; fi ;;
  groups)
    need "$1"; shift; known="$(k get groups -r "$R" -q max=100 -c | gids)"
    for g in "$@"; do grep -q "^$g " <<<"$known" || die "unknown group $g"; done
    while read -r name gid; do
      case " $* " in *" $name "*) k update "users/$id/groups/$gid" -r "$R" -n -b '{}' </dev/null ;; *) k delete "users/$id/groups/$gid" -r "$R" </dev/null ;; esac
    done <<<"$known"
    signs_out "$id"; echo "idp: groups set. They count at the next sign-in; end the open session in the app" ;;
  disable) need "$1"; k update "users/$id" -r "$R" -s enabled=false; signs_out "$id"; echo "idp: sign-in is off. End the open session in the app now: Team -> Suspend or Remove" ;;
  enable) need "$1"; k update "users/$id" -r "$R" -s enabled=true; echo "idp: sign-in is on" ;;
  reset-password) need "$1"; one_time "$id" "$R"; signs_out "$id" ;;
  reset-authenticator)
    need "$1"; n=0; totp=',"CONFIGURE_TOTP"'; if [ "$alone" = 1 ] && member "$id" bn-platform-admins; then totp=""; fi
    for x in $(k get "users/$id/credentials" -r "$R" -c | tr '{' '\n' | sed -n 's/^"id":"\([0-9a-f-]*\)","type":"otp".*/\1/p'); do k delete "users/$id/credentials/$x" -r "$R"; n=$((n + 1)); done
    # both: whoever has only the old password must not be the one who sets up the new authenticator
    if [ -n "${BN_IDP_SMTP_HOST:-}" ]; then
      k update "users/$id" -r "$R" -s "requiredActions=[\"UPDATE_PASSWORD\"$totp]"
      k update "users/$id/execute-actions-email" -r "$R" -n -q lifespan=86400 -b "[\"VERIFY_EMAIL\",\"UPDATE_PASSWORD\"$totp]" >/dev/null
      echo "idp: one-time link sent"
    else k update "users/$id" -r "$R" -s "requiredActions=[${totp#,}]"; one_time "$id" "$R"; fi
    signs_out "$id"; echo "idp: $n authenticator(s) removed" ;;
  list)
    k get users -r "$R" -q max=500 -c | tr -d '\n' | sed 's/},{"id"/}\n{"id"/g' | sed -n 's/^\[\{0,1\}{"id":"\([0-9a-f-]*\)".*/\1/p' | while read -r id || [ -n "$id" ]; do
      u="$(k get "users/$id" -r "$R" -c </dev/null)"; g="$(k get "users/$id/groups" -r "$R" -c </dev/null | tr '{' '\n' | sed -n 's/.*"name":"\([^"]*\)".*/\1/p' | tr '\n' ' ')"
      f() { printf '%s' "$u" | sed -n "s/.*\"$1\":\"\{0,1\}\([^\",]*\).*/\1/p"; }
      printf '%s  enabled=%s  address_checked=%s  authenticator=%s  %s\n' "$(f email)" "$(f enabled)" "$(f emailVerified)" "$(f totp)" "$g"
    done ;;
  console-account)
    [ -z "$(uid "$1" master username)" ] || die "this name exists"
    [ "$tty" = 1 ] || die "a one-time password is shown on a terminal only"
    id="$(printf '{"username":"%s","enabled":true,"requiredActions":["UPDATE_PASSWORD","CONFIGURE_TOTP"]}' "$1" | k create users -r master -i -f -)"
    k add-roles -r master --uusername "$1" --rolename admin; one_time "$id" master
    echo "idp: ssh -L ${KC_HOSTNAME_ADMIN##*:}:127.0.0.1:${KC_HOSTNAME_ADMIN##*:} <server>, then $KC_HOSTNAME_ADMIN/admin/" ;;
esac
INNER
