"""Migration validation on a DISPOSABLE cluster (CI / ./dev.sh test backend environment only).

Checks: exactly one head; upgrade base -> head; downgrade head -> base; upgrade base -> head again (every
migration reversible and re-appliable). Refused unless BN_ENV=test and BN_TEST_PG_DISPOSABLE=1 on a cluster that
holds no persistent database (bootstrap.assert_disposable_cluster).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.infra import bootstrap  # noqa: E402


STEP = 40


def main() -> int:
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    s = load_settings()
    if s.env != "test":
        raise SystemExit("validate_migrations.py runs only with BN_ENV=test on a throwaway cluster")
    bootstrap.assert_disposable_cluster(s)
    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    scripts = ScriptDirectory.from_config(cfg)
    heads = scripts.get_heads()
    if len(heads) != 1:
        raise SystemExit(f"FAIL: {len(heads)} migration heads")
    bootstrap.recreate_database(s, os.environ["BN_PROTO_APP_PASSWORD"])
    command.upgrade(cfg, "head")
    assert bootstrap.current_revision(s) == heads[0]
    # In parts: the whole way back in one transaction holds more locks (13,600 on 2026-12-31) than PostgreSQL has room for as shipped. The way
    # up needs 5,800 and stays one transaction, as on a server; no server ever goes all the way back.
    for rev in [r.revision for r in scripts.walk_revisions()][STEP::STEP]:
        command.downgrade(cfg, rev)
        assert bootstrap.current_revision(s) == rev
    command.downgrade(cfg, "base")
    assert bootstrap.current_revision(s) in (None,)
    command.upgrade(cfg, "head")
    assert bootstrap.current_revision(s) == heads[0]
    bootstrap.teardown(s)
    print(f"migrations ok: single head {heads[0]}; upgrade -> downgrade base -> upgrade round trip passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
