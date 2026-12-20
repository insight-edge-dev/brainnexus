"""Run the Batch 7 lane H end-to-end product scenarios and write reports + sandbox artifacts (sandbox, pre-T00).

Usage:
  # in-process app on a DISPOSABLE database (BN_ENV config); seeds one synthetic scenario brand
  python scripts/run_scenarios.py --out <dir> [--scenario whatsapp|shorts|longform|static|all] [--tenant-id T]

  # against a running backend (dev tokens read from the named environment variables; values never printed)
  python scripts/run_scenarios.py --out <dir> --base-url http://127.0.0.1:8000 --brand-id B --property-id P \
      --allow-persistent-sandbox [--requester-token-env N] [--approver-token-env N] [--operator-token-env N]

Refuses the persistent sandbox database (``bn_sandbox_dev``) unless ``--allow-persistent-sandbox`` is passed; a
remote backend cannot be proven disposable, so it always needs the flag. Writes synthetic data only. Never
publishes, spends, or calls a real provider: it only drives the sandbox API, whose gates stay unchanged.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.scenarios.runner import SCENARIOS  # noqa: E402

EXIT_REFUSED = 3


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path, help="artifact/report directory (created)")
    ap.add_argument("--scenario", default="all", choices=[*SCENARIOS, "all"])
    ap.add_argument("--base-url", default=None, help="running backend; omit for the in-process app")
    ap.add_argument("--allow-persistent-sandbox", action="store_true",
                    help="permit writing synthetic scenario data to the persistent sandbox (or a remote backend)")
    ap.add_argument("--tenant-id", default="tenant-synthetic-1")
    ap.add_argument("--brand-id", default=None, help="default: a per-run synthetic scenario brand (in-process)")
    ap.add_argument("--property-id", default=None)
    ap.add_argument("--topic", default=None, help="calendar topic (unique per channel among active entries)")
    ap.add_argument("--planned-date", default=None, help="YYYY-MM-DD (default: 150 days ahead)")
    ap.add_argument("--requester-token-env", default="BN_SCENARIO_REQUESTER_TOKEN")
    ap.add_argument("--approver-token-env", default="BN_SCENARIO_APPROVER_TOKEN")
    ap.add_argument("--operator-token-env", default="BN_SCENARIO_OPERATOR_TOKEN")
    return ap.parse_args(argv)


def _keys(a: argparse.Namespace) -> list[str]:
    return list(SCENARIOS) if a.scenario == "all" else [a.scenario]


def _opts(a: argparse.Namespace) -> dict:
    from datetime import date

    return {"topic": a.topic, "planned_date": date.fromisoformat(a.planned_date) if a.planned_date else None}


def run_remote(a: argparse.Namespace):
    import httpx

    from brain_nexus.scenarios.api import Api, Identity
    from brain_nexus.scenarios.runner import ScenarioRunner

    if not a.allow_persistent_sandbox:
        print("REFUSED: a remote backend cannot be proven disposable; pass --allow-persistent-sandbox "
              "(synthetic scenario data only)", file=sys.stderr)
        return None
    if not a.brand_id:
        print("REFUSED: --brand-id is required with --base-url", file=sys.stderr)
        return None
    toks = {n: os.environ.get(v) for n, v in (("requester", a.requester_token_env),
                                              ("approver", a.approver_token_env), ("operator", a.operator_token_env))}
    if not toks["requester"] or not toks["approver"]:
        print(f"REFUSED: set {a.requester_token_env} and {a.approver_token_env} (dev tokens; never printed)",
              file=sys.stderr)
        return None
    with httpx.Client(base_url=a.base_url, timeout=180.0) as http:
        r = ScenarioRunner(Api(http), author=Identity("requester", toks["requester"]),
                           approver=Identity("approver", toks["approver"]),
                           operator=Identity("operator", toks["operator"]) if toks["operator"] else None,
                           brand_id=a.brand_id, property_id=a.property_id, out_dir=a.out, **_opts(a))
        return r.run_all(_keys(a))


def run_in_process(a: argparse.Namespace, settings=None, db=None):
    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database
    from brain_nexus.scenarios import inprocess
    from brain_nexus.scenarios.api import Api
    from brain_nexus.scenarios.runner import ScenarioRunner

    settings = settings or load_settings()
    try:
        inprocess.assert_target_allowed(settings, allow_persistent_sandbox=a.allow_persistent_sandbox)
    except inprocess.PersistentDatabaseRefused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return None
    own = db is None
    db = db or Database(settings.app_dsn())
    tag = uuid.uuid4().hex[:6]
    brand = a.brand_id or f"brand-b7h-{tag}"
    prop = a.property_id or f"prop-b7h-{tag}"
    try:
        inprocess.seed_brand(settings, db, tenant_id=a.tenant_id, brand_id=brand, property_id=prop,
                             allow_persistent_sandbox=a.allow_persistent_sandbox)
        pr = inprocess.principals(a.tenant_id, brand, prop, tag)
        with inprocess.build_client(settings, db, pr.table) as client:
            r = ScenarioRunner(Api(client), author=pr.author, approver=pr.approver, operator=pr.operator,
                               brand_id=brand, property_id=prop, out_dir=a.out, run_tag=tag, **_opts(a))
            return r.run_all(_keys(a))
    finally:
        if own:
            db.dispose()


def main(argv: list[str] | None = None, *, settings=None, db=None) -> int:
    a = parse_args(argv)
    reports = run_remote(a) if a.base_url else run_in_process(a, settings, db)
    if reports is None:
        return EXIT_REFUSED
    for rep in reports:
        print(f"{rep.scenario:9s} {rep.workflow_id} {rep.outcome:22s} "
              + " ".join(f"{s.index}:{s.status.value}" for s in rep.stages))
    print(f"reports: {a.out / 'index.md'}")
    return 0 if all(r.outcome != "FAILED" for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
