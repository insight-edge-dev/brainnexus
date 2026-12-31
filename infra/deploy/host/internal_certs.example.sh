#!/usr/bin/env bash
# BRAIN NEXUS internal certificates TEMPLATE: one private CA for the bundled PostgreSQL and the bundled Temporal, and one
# client identity per process. PREPARED, NOT DEPLOYED. Run as root on the server; the keys never leave it, never enter Git.
#   internal_certs.example.sh /etc/brain-nexus temporal [days]      <directory> <BN_TEMPORAL_TLS_SERVER_NAME> [365]
#   internal_certs.example.sh /etc/brain-nexus temporal 365 worker-research     only the certificate of a program that came later
# Writes pg-tls/ (compose.db-tls.yml) and temporal-tls/{server,backend,worker-core,worker-media,worker-publisher,worker-generation,worker-research}
# (compose.workers-mtls.yml). Existing certificates are never overwritten: to renew, move the two directories away, run it
# again and restart. The CA key ends up in <directory>/internal-ca/ca.key: move it offline afterwards.
set -euo pipefail
umask 077
ROOT="${1:?target directory, e.g. /etc/brain-nexus}"; NAME="${2:?BN_TEMPORAL_TLS_SERVER_NAME, e.g. temporal}"; DAYS="${3:-365}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -d "$ROOT" ] || { echo "internal certs: $ROOT does not exist" >&2; exit 2; }
ROLES="backend worker-core worker-media worker-publisher worker-generation worker-research"; ONE="${4:-}"
ca="$ROOT/internal-ca"
if [ -n "$ONE" ]; then
  [[ " $ROLES " = *" $ONE "* ]] || { echo "internal certs: no program is called $ONE" >&2; exit 2; }
  [ ! -e "$ROOT/temporal-tls/$ONE" ] || { echo "internal certs: $ROOT/temporal-tls/$ONE exists; nothing changed" >&2; exit 2; }
  [ -s "$ca/ca.key" ] && [ -s "$ca/ca.crt" ] || { echo "internal certs: $ca/ca.key is not here" >&2; exit 2; }
  # another authority than the one the servers trust would make a certificate that nobody accepts
  cmp -s "$ca/ca.crt" "$ROOT/temporal-tls/server/ca.crt" || { echo "internal certs: $ca/ca.crt is not the authority of the certificates in use" >&2; exit 2; }
  [ "$(openssl x509 -in "$ca/ca.crt" -noout -pubkey)" = "$(openssl pkey -in "$ca/ca.key" -pubout)" ] || { echo "internal certs: $ca/ca.key does not belong to ca.crt" >&2; exit 2; }
else
  for d in pg-tls temporal-tls; do
    [ ! -e "$ROOT/$d" ] || { echo "internal certs: $ROOT/$d exists; nothing changed" >&2; exit 2; }
  done
fi
mkdir -p "$ca"
if [ ! -s "$ca/ca.crt" ]; then
  openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 3650 -subj "/CN=brain-nexus-internal-ca" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$ca/ca.key" -out "$ca/ca.crt" 2>/dev/null
fi

issue() { # directory, file name, common name, usage, DNS name
  local d="$1" f="$2" cn="$3" use="$4" san="DNS:$5"
  mkdir -p "$d"
  openssl req -newkey rsa:3072 -nodes -sha256 -subj "/CN=$cn" -keyout "$d/$f.key" -out "$d/$f.csr" 2>/dev/null
  printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=%s\nsubjectAltName=%s\n' \
    "$use" "$san" >"$d/$f.ext"
  openssl x509 -req -in "$d/$f.csr" -CA "$ca/ca.crt" -CAkey "$ca/ca.key" -CAcreateserial -sha256 -days "$DAYS" \
    -extfile "$d/$f.ext" -out "$d/$f.crt" 2>/dev/null
  rm -f "${d:?}/${f:?}.csr" "${d:?}/${f:?}.ext"
  cp "$ca/ca.crt" "$d/ca.crt"
}
own() { chown -R "$2:$2" "$1"; chmod 0500 "$1"; chmod 0400 "$1"/*; } # directory, uid of the container user
if [ -n "$ONE" ]; then
  issue "$ROOT/temporal-tls/$ONE" client "$ONE" clientAuth "$ONE"
  [ "$(id -u)" -ne 0 ] || own "$ROOT/temporal-tls/$ONE" 10001
  echo "internal certs: written to $ROOT/temporal-tls/$ONE, valid $DAYS days"; exit 0
fi

issue "$ROOT/pg-tls" server postgres serverAuth postgres
cp "$HERE/../topology/pg_hba.conf.example" "$ROOT/pg-tls/pg_hba.conf"
t="$ROOT/temporal-tls"
# between the Temporal services this certificate is server and client at once
issue "$t/server" server temporal-internode serverAuth,clientAuth temporal-internode
issue "$t/server" frontend "$NAME" serverAuth "$NAME"
for role in $ROLES; do issue "$t/$role" client "$role" clientAuth "$role"; done
if [ "$(id -u)" -eq 0 ]; then
  own "$ROOT/pg-tls" 999; own "$t/server" 1000
  for role in $ROLES; do own "$t/$role" 10001; done
  chmod 0755 "$t" "$ROOT/pg-tls"; chmod 0444 "$ROOT/pg-tls/ca.crt"  # the CA is also mounted into the database clients
else
  echo "internal certs: not root, owners not set (a test only)" >&2
fi
echo "internal certs: written to $ROOT/pg-tls and $ROOT/temporal-tls, valid $DAYS days"
