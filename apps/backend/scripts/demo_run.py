"""Run the client demonstration for the SYNTHETIC demo brand (Batch 8 lane F; sandbox, pre-T00).

In-process app on the BN_ENV database (like ``run_scenarios.py``) with random in-memory dev tokens: a requester and
a DIFFERENT synthetic sandbox approver. Stages: 1 login, 2 brand/channel selection, 3 research + knowledge
retrieval, 4 Central Brain plan, 5 content, 6 financial claims, 7 compliance, 8 creative specs, 9 local media
rendering, 10 independent approval (self-approval refused), 11 scheduling preparation, 12 synthetic receipt,
13 recorded synthetic analytics, 14 optimization proposal (or the documented hold).

Writes ``index.md``, ``summary.json``, ``demo_manifest.json`` and per-scenario reports + artifacts to ``--out``
(default ``$BN_DEMO_RUNS_DIR`` or ``.local/demo/runs``, then ``/<UTC timestamp>``; git-ignored). Never publishes,
spends or calls a real provider; never resets data. Run ``demo_init.py`` first.

Usage: python scripts/demo_run.py [--scenario whatsapp|shorts|longform|static|carousel|all] [--out DIR]
                                  [--config PATH] [--allow-persistent-sandbox]
Exit codes: 0 no failure (holds allowed), 1 a stage/negative check failed or a scenario could not run, 3 refused.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.scenarios.runner import SCENARIOS  # noqa: E402

EXIT_REFUSED = 3
DEMO_ORDER = ("whatsapp", "shorts", "longform", "static", "carousel")


def main(argv: list[str] | None = None, *, settings=None, db=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scenario", default="all", choices=[*SCENARIOS, "all"])
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--allow-persistent-sandbox", action="store_true",
                    help="permit writing synthetic demo records to the persistent sandbox database")
    a = ap.parse_args(argv)

    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database
    from brain_nexus.scenarios import demo, inprocess
    from brain_nexus.scenarios.api import Api

    cfg = demo.load_config(a.config)
    settings = settings or load_settings()
    try:
        inprocess.assert_target_allowed(settings, allow_persistent_sandbox=a.allow_persistent_sandbox)
    except inprocess.PersistentDatabaseRefused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return EXIT_REFUSED
    if not demo.brand_seeded(settings, cfg):
        print(f"REFUSED: demo brand {cfg.brand_id} is not seeded in {settings.db.name}: run ./dev.sh demo init",
              file=sys.stderr)
        return EXIT_REFUSED
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tag = uuid.uuid4().hex[:6]
    out = a.out or (demo.runs_dir() / f"{ts}-{tag}")
    keys = [k for k in DEMO_ORDER if k in SCENARIOS] if a.scenario == "all" else [a.scenario]
    own = db is None
    db = db or Database(settings.app_dsn())
    try:
        pr = demo.demo_principals(cfg, tag)
        with inprocess.build_client(settings, db, pr.table) as client:
            r = demo.DemoRunner(Api(client, correlation_prefix="b8f-demo"), cfg=cfg, author=pr.author,
                                approver=pr.approver, operator=pr.operator, out_dir=out, run_tag=tag,
                                run_id=out.name)
            reports = r.run_all(keys)
    finally:
        if own:
            db.dispose()
    for rep in reports:
        print(f"{rep.scenario:9s} {rep.workflow_id} {rep.outcome:22s} "
              + " ".join(f"{s.index}:{s.status.value}" for s in rep.stages))
    print(f"report: {out / 'index.md'}")
    print(f"manifest: {out / 'demo_manifest.json'}")
    return 0 if all(r.outcome != "FAILED" and r.negatives for r in reports) else 1  # unrun = failure


if __name__ == "__main__":
    raise SystemExit(main())
