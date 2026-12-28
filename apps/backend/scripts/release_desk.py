"""The desk between the program on the server and the application (Mission 47, PROPOSED ADR-0082). One JSON object in, one JSON object out.

  bn exec -T backend python scripts/release_desk.py offer|next|still|told     (reads standard input)
  bn exec -T backend python scripts/release_desk.py kinds                     (no database: what kind of change is this)

Only the program of the operator starts it, inside the container; there is no address for it. Every rule is in ``core.release_center``. It ends with 0 when it
has an answer, with 3 when the application refuses, with 1 when something is broken (then the server does nothing).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.core import release_kinds  # noqa: E402
from brain_nexus.core.clients import ClientError  # noqa: E402


def answer(center: Any, what: str, d: dict[str, Any]) -> dict[str, Any]:
    if what == "kinds":
        return {"kinds": release_kinds.classify(d["changed"], d["sources"])}
    if what == "offer":
        return center.offer(package=d["package"], bundle=d["bundle"], base=d["base"], changed=d["changed"], sources=d["sources"], makers=d["makers"], files=d.get("files"))
    if what == "next":
        return center.next_release(installed=d["installed"])
    if what == "still":
        return center.still(run_id=d["run_id"])
    if what == "told":
        return center.told(run_id=d["run_id"], events=[{**e, "at": datetime.fromisoformat(e["at"])} for e in d["events"]])
    raise KeyError(what)


def main(argv: list[str]) -> int:
    try:
        given = json.load(sys.stdin)
        center = None
        if argv[1] != "kinds":
            from brain_nexus.config.settings import load_settings
            from brain_nexus.core.release_center import ReleaseCenter
            from brain_nexus.infra.db import Database

            s = load_settings()
            center = ReleaseCenter(Database(s.app_dsn()), s)
        print(json.dumps(answer(center, argv[1], given)))
        return 0
    except ClientError as e:
        print(json.dumps({"refused": e.code, "why": e.message, "details": e.details}))
        return 3
    except Exception as e:  # noqa: BLE001 - the server needs one line, never a page of internals
        print(json.dumps({"broken": type(e).__name__}))
        print(f"{type(e).__name__}: {str(e)[:500]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
