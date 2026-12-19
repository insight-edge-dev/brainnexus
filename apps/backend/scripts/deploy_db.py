"""Deployed database operations (staging / production). NON-DESTRUCTIVE only. PREPARED; production is on HOLD.

  python scripts/deploy_db.py status      # current revision vs head (read-only)
  python scripts/deploy_db.py provision   # create missing roles / database / extension / grants (keeps existing)
  python scripts/deploy_db.py migrate     # alembic upgrade head (forward-only; never drops data)

Refuses BN_ENV=development|test (use ./dev.sh sandbox ... and the test harness). Needs the migration-only admin
credentials (POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB) in its own environment; the API never gets them.
Take and verify a backup before ``migrate`` (docs/operations/DEPLOYMENT.md). Prints names and revisions only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.config.environment import DEPLOYED  # noqa: E402
from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.infra import bootstrap  # noqa: E402


def head_revision() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    if len(heads) != 1:
        raise SystemExit(f"refusing: migrations have {len(heads)} heads")
    return heads[0]


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    s = load_settings()
    if s.env not in DEPLOYED:
        raise SystemExit(f"deploy_db.py is for staging/production only (BN_ENV={s.env}); "
                         "development uses ./dev.sh sandbox, tests use the disposable harness")
    if cmd == "status":
        cur = bootstrap.current_revision(s) if bootstrap.database_exists(s) else None
        print(json.dumps({"environment": s.env, "database": s.db.name, "current": cur, "head": head_revision(),
                          "up_to_date": cur == head_revision()}))
        return 0
    if cmd == "provision":
        created = bootstrap.init_database(s, s.app_role_password)
        print(json.dumps({"environment": s.env, "database": s.db.name, "created": created}))
        return 0
    if cmd == "migrate":
        head_revision()
        bootstrap.migrate(s)
        print(json.dumps({"environment": s.env, "database": s.db.name, "current": bootstrap.current_revision(s)}))
        return 0
    raise SystemExit("usage: deploy_db.py status|provision|migrate")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
