"""DISPOSABLE TEST database only (bn_proto_test + bn_proto_* roles) — PROTOTYPE.

Destructive. Refused unless BN_ENV=test, BN_TEST_PG_DISPOSABLE=1 and the cluster holds no
persistent database (see brain_nexus.infra.bootstrap.assert_disposable_cluster). The test suite
does this itself; this script exists for manual work on a throwaway Postgres.
For the persistent development sandbox use `./dev.sh sandbox init|migrate|status|reset`.

  BN_ENV=test BN_TEST_PG_DISPOSABLE=1 BN_COMPOSE_ENV_FILE=<throwaway env> BN_PROTO_APP_PASSWORD=... \
    python scripts/bootstrap_db.py [--teardown]
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.infra import bootstrap  # noqa: E402

if __name__ == "__main__":
    s = load_settings()
    if s.env != "test":
        raise SystemExit("bootstrap_db.py only manages the disposable test DB (BN_ENV=test); "
                         "use ./dev.sh sandbox ... for the persistent sandbox")
    try:
        if "--teardown" in sys.argv:
            bootstrap.teardown(s)
            print(f"dropped {s.db.name} and its roles")
        else:
            pw = os.environ.get("BN_PROTO_APP_PASSWORD")
            if not pw:
                raise SystemExit("set BN_PROTO_APP_PASSWORD (local-only value) first")
            bootstrap.recreate_database(s, pw)
            bootstrap.migrate(s)
            print(f"{s.db.name} ready")
    except bootstrap.DestructiveOperationRefused as e:
        raise SystemExit(f"REFUSED: {e}") from None
