"""One launch run on a named state, kept as one bundle of evidence (Mission 45, TR20-03). Started through ``./dev.sh launch-run``.

  ./dev.sh launch-run --state <commit> --green-run <GitHub run or folder> --before <commit> --tenant T --brand B --out <folder>
           [--open-work <list.csv>] [--facts <facts.json>] [--check]

``--check`` reads everything and says what is missing; it starts nothing and writes nothing. Without it the launch run (W25)
is made once on this state, in this process and with the application's own database, and the bundle is written into a new
folder outside the repository. The run calls no provider, publishes nothing, records no GO and always ends HELD. The exit is
0 only for a complete bundle. ``--facts`` names what only a person knows: rights, order of activation, first publication.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/backend/src"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", required=True)
    ap.add_argument("--green-run", required=True)
    ap.add_argument("--before")
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--brand", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--open-work", type=Path)
    ap.add_argument("--facts", type=Path)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--allow-persistent-sandbox", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    from brain_nexus.core import launch_bundle as L

    out = a.out.resolve()
    if ROOT.resolve() in (out, *out.parents) or out.exists():
        print("refused: the bundle needs a new folder outside the repository")
        return 2
    try:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(a.green_run)
            if not folder.is_dir():
                if not a.green_run.isdigit():
                    raise ValueError("--green-run is the number of a GitHub run or the folder that keeps its record")
                folder = Path(tmp)
                L.fetch_run(a.green_run, folder, ROOT)
            state, bad = L.state(ROOT, a.state)
            tests, names, more = L.tests(folder, ROOT, state["tree"])
        backups = Path(os.environ["BN_BACKUP_DIR"]) if os.environ.get("BN_BACKUP_DIR") else None
        back, back_bad = L.way_back(ROOT, a.before, state["commit"], backups if backups and backups.is_dir() else None)
        facts = json.loads(a.facts.read_text(encoding="utf-8-sig")) if a.facts else None
        return _run(a, out, L, state, tests, names, back, facts, bad + more + back_bad)
    except (OSError, ValueError, KeyError) as e:
        print(f"refused: {type(e).__name__}: {e}")
        return 2


def _run(a, out, L, state, tests, names, back, facts, problems) -> int:  # noqa: ANN001, N803
    import secrets

    from sqlalchemy import text

    from brain_nexus.agents.central_brain.service import default_registry
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core import release_manifest as rm
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.core.guardian import measure as ME
    from brain_nexus.infra.db import Database
    from brain_nexus.scenarios import inprocess

    registry = default_registry()
    abilities, more = L.open_abilities(registry, a.open_work)
    problems = problems + more
    if a.check:
        for p in problems:
            print(f"missing: {p}")
        print(f"{tests['named']} tests by name, {len(abilities['cannot_run'])} uses of abilities cannot run, way back {str(back['before'])[:12]}. "
              "Nothing was started or written.")
        return 1 if problems else 0
    settings = load_settings()
    inprocess.assert_target_allowed(settings, allow_persistent_sandbox=a.allow_persistent_sandbox)
    db = Database(settings.app_dsn())
    try:
        op = operator_tenant()
        with db.scoped(op) as conn:
            metrics = L.metrics(ME.latest(conn, op, None, fresh_s=900))
        with db.scoped(a.tenant, a.brand) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": a.brand, "t": a.tenant}).first() is None:
                raise ValueError("this client has no such brand")
        goes_to = None if not back["before"] else f"program {back['before'][:12]}, backup {back['backup']}"
        body = L.question(a.brand, sorted(registry.workflows), names, tests, sorted(settings.platforms.in_planning_scope), metrics, goes_to, facts)
        tok = secrets.token_urlsafe(32)
        table = {tok: {"actor_id": "launch-run", "roles": ["publisher"], "tenant_id": a.tenant, "brand_id": a.brand, "property_id": None}}
        h = {"Authorization": f"Bearer {tok}"}
        with inprocess.build_client(settings, db, table) as c:
            r = c.post("/sandbox/v1/launch-readiness/runs", headers={**h, "Idempotency-Key": f"launch-run-{uuid.uuid4()}"}, json=body)
            if r.status_code != 202:
                raise ValueError(f"the launch run was refused: {r.json().get('message')}")
            view = c.get(f"/sandbox/v1/brain/executions/{r.json()['execution_id']}", headers=h).json()
    finally:
        db.dispose()
    problems += L.judged(view)
    manifest, sbom = rm.build(ROOT, tests=[{"name": "tests.tsv", "sha256": L.sha(L.names_file(names))}])
    b = L.bundle(state=state, tests=tests, abilities=abilities, back=back, run={**view, "question": body}, problems=problems)
    digest = L.write(out, b, names, manifest, sbom)
    print(L.summary(b))
    print(f"written: {out}\ndigest of the bundle: {digest}")
    return 0 if b["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
