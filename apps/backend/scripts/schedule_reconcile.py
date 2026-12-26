#!/usr/bin/env python3
"""Automation schedule drift reconcile (Mission 39 lane J; sandbox, pre-T00; PROPOSED beyond RC4).

    python scripts/schedule_reconcile.py run [--tenant <client> ...] [--no-discover] [--dry-run]
    python scripts/schedule_reconcile.py install --every-minutes 15     # Temporal Schedule on the core queue
    python scripts/schedule_reconcile.py uninstall

``run`` performs one bounded pass now (``workflows.automation.schedule_reconcile.reconcile_pass``) and prints a JSON
report (ids and counts only). ``install`` creates or updates the Temporal Schedule ``bn-schedule-reconcile`` that
starts ``ScheduleReconcileWorkflow`` on the core queue every N minutes (the core worker executes it). Local Temporal
only: this script never deploys anything and makes no provider call.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--tenant", action="append", default=[])
    run.add_argument("--no-discover", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    inst = sub.add_parser("install")
    inst.add_argument("--every-minutes", type=int, default=15)
    sub.add_parser("uninstall")
    a = ap.parse_args(argv)

    from brain_nexus.workflows.automation import schedule_reconcile as R

    if a.cmd == "run":
        from brain_nexus.config.settings import load_settings
        from brain_nexus.infra.db import Database

        s = load_settings()
        rep = R.reconcile_pass(R.db_host(Database(s.app_dsn()), s), sorted(set(a.tenant) | set(R.configured_tenants())),
                               repair=not a.dry_run, discover=not a.no_discover)
        print(json.dumps(rep, indent=2, sort_keys=True, default=str))
        return 1 if rep["errors"] else 0

    async def schedule_op() -> str:
        from temporalio.client import ScheduleAlreadyRunningError, ScheduleUpdate
        from temporalio.service import RPCError, RPCStatusCode

        from brain_nexus.config.settings import load_worker_config
        from brain_nexus.workflows.worker import connect

        c = await connect()
        h = c.get_schedule_handle(R.SCHEDULE_ID)
        if a.cmd == "uninstall":
            try:
                await h.delete()
                return "deleted"
            except RPCError as e:
                if e.status == RPCStatusCode.NOT_FOUND:
                    return "absent"
                raise
        sched = R.build_reconcile_schedule(load_worker_config(for_api=False).core_queue, a.every_minutes)
        try:
            await c.create_schedule(R.SCHEDULE_ID, sched)
            return "created"
        except ScheduleAlreadyRunningError:
            await h.update(lambda _i: ScheduleUpdate(schedule=sched))
            return "updated"

    print(json.dumps({"schedule_id": R.SCHEDULE_ID, "result": asyncio.run(schedule_op())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
