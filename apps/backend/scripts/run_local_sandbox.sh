#!/usr/bin/env bash
# Superseded by the root runner. Kept so old instructions fail safe: this script no longer
# bootstraps, resets or reseeds any database. It starts the persistent sandbox non-destructively.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
echo "run_local_sandbox.sh is superseded: running ./dev.sh up (non-destructive) from $ROOT" >&2
exec bash "$ROOT/dev.sh" up
