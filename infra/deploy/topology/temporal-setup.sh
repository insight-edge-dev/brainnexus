#!/bin/sh
# One-time setup of the BUNDLED Temporal (compose.yml: temporal-schema, temporal-namespace). PREPARED, NOT DEPLOYED;
# tried locally with temporalio/admin-tools 1.32.4 (tools/ci/rc_up_check.sh). Check it again for another version.
#   schema      tables of the two existing databases, then the versioned updates (repeat it at every Temporal upgrade)
#   namespace   creates BN_TEMPORAL_NAMESPACE if it is missing; never changes or deletes one
# Prints no secret. It creates no database and no role, and it never drops anything.
set -eu

case "${1:-}" in
  schema)
    : "${POSTGRES_SEEDS:?database host}" "${POSTGRES_USER:?role of Temporal}" "${POSTGRES_PWD:?}"
    export SQL_PASSWORD="$POSTGRES_PWD"  # read by the tool from its environment, never on the command line
    set -- --plugin postgres12 --ep "$POSTGRES_SEEDS" -p "${DB_PORT:-5432}" -u "$POSTGRES_USER"
    if [ -n "${BN_TEMPORAL_DB_CA_FILE:-}" ]; then
      set -- "$@" --tls --tls-ca-file "$BN_TEMPORAL_DB_CA_FILE" --tls-server-name "$POSTGRES_SEEDS"
    fi
    root="${BN_TEMPORAL_SCHEMA_ROOT:-/etc/temporal/schema/postgresql/v12}"
    for pair in temporal:temporal temporal_visibility:visibility; do
      db="${pair%%:*}"; dir="$root/${pair#*:}/versioned"
      [ -d "$dir" ] || { echo "temporal-setup: $dir is not in this image (wrong version?)" >&2; exit 2; }
      temporal-sql-tool "$@" --db "$db" setup-schema -v 0.0
      temporal-sql-tool "$@" --db "$db" update-schema -d "$dir"
      echo "temporal-setup: schema of $db is up to date"
    done ;;
  namespace)
    : "${BN_TEMPORAL_TARGET:?host:port}" "${BN_TEMPORAL_NAMESPACE:?}"
    set -- --address "$BN_TEMPORAL_TARGET"
    if [ -n "${BN_TEMPORAL_TLS_CA_FILE:-}" ]; then
      set -- "$@" --tls-ca-path "$BN_TEMPORAL_TLS_CA_FILE" --tls-cert-path "$BN_TEMPORAL_TLS_CERT_FILE" \
        --tls-key-path "$BN_TEMPORAL_TLS_KEY_FILE" --tls-server-name "$BN_TEMPORAL_TLS_SERVER_NAME"
    fi
    temporal operator cluster health "$@"  # a server that does not answer stops here
    if temporal operator namespace describe "$@" --namespace "$BN_TEMPORAL_NAMESPACE" >/dev/null 2>&1; then
      echo "temporal-setup: namespace $BN_TEMPORAL_NAMESPACE exists; unchanged"
    else
      : "${BN_TEMPORAL_RETENTION:?retention of finished workflows in hours, e.g. 720h (owner decision)}"
      temporal operator namespace create "$@" --namespace "$BN_TEMPORAL_NAMESPACE" --retention "$BN_TEMPORAL_RETENTION"
      echo "temporal-setup: namespace $BN_TEMPORAL_NAMESPACE created"
    fi ;;
  *) echo "usage: temporal-setup.sh schema|namespace" >&2; exit 2 ;;
esac
