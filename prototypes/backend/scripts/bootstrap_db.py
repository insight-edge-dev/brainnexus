"""(Re)create ONLY bn_proto_test + bn_proto_* roles and migrate (PROTOTYPE).

Requires BN_PROTO_APP_PASSWORD in the environment (never stored). Usage:
  uv run python scripts/bootstrap_db.py            # drop+create bn_proto_test, migrate
  uv run python scripts/bootstrap_db.py --teardown # drop bn_proto_test and bn_proto_* roles
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.infra import bootstrap  # noqa: E402

if __name__ == "__main__":
    s = load_settings()
    if "--teardown" in sys.argv:
        bootstrap.teardown(s)
        print("dropped bn_proto_test and bn_proto_* roles")
    else:
        pw = os.environ.get("BN_PROTO_APP_PASSWORD")
        if not pw:
            raise SystemExit("set BN_PROTO_APP_PASSWORD (local-only value) first")
        bootstrap.recreate_database(s, pw)
        bootstrap.migrate(s)
        print("bn_proto_test ready")
