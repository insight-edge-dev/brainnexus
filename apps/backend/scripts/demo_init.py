"""Seed the SYNTHETIC demonstration brand into the BN_ENV database (Batch 8 lane F; sandbox, pre-T00).

Idempotent and additive only: INSERT ... ON CONFLICT DO NOTHING plus the existing memory review path. It never
updates, deletes, drops or resets anything, and it does not touch any other brand. The demo brand comes from
``--config`` / ``BN_DEMO_CONFIG`` / ``.local/demo/demo_brand.json`` / the committed example
``apps/backend/config/demo/demo_brand.example.json``; it must be ``synthetic: true`` and ``NOT_APPROVED*``.

Usage (normally via ``./dev.sh demo init``, which targets the persistent sandbox and passes the flag):
  python scripts/demo_init.py [--config PATH] [--allow-persistent-sandbox]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

EXIT_REFUSED = 3


def main(argv: list[str] | None = None, *, settings=None, db=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--allow-persistent-sandbox", action="store_true",
                    help="permit adding the synthetic demo brand to the persistent sandbox database")
    a = ap.parse_args(argv)

    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database
    from brain_nexus.scenarios import demo
    from brain_nexus.scenarios.inprocess import PersistentDatabaseRefused

    cfg = demo.load_config(a.config)
    settings = settings or load_settings()
    own = db is None
    try:
        db = db or Database(settings.app_dsn())
        out = demo.seed_demo(settings, db, cfg, allow_persistent_sandbox=a.allow_persistent_sandbox)
    except PersistentDatabaseRefused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return EXIT_REFUSED
    finally:
        if own and db is not None:
            db.dispose()
    print(json.dumps(out, indent=2))
    print(f"demo brand ready: {cfg.brand_name} ({cfg.brand_id}); synthetic, {cfg.approval_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
