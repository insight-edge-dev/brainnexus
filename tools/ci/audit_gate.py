"""Fail CI on a known vulnerability nobody has reviewed (Mission 43, lane J). Standard library only.

    python tools/ci/audit_gate.py npm npm-audit.json      (output of ``npm audit --json``)
    python tools/ci/audit_gate.py pip pip-audit.json      (output of ``pip-audit -f json``)

``reviewed_advisories.json`` names each accepted advisory with the reason it does not apply here and a date to look
again. An advisory that is not listed fails, a listed one fails after its date, and a listed one that no longer occurs
is reported so the entry can go. npm: high and critical count. pip: every advisory counts (no severity is given).
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

REVIEWED = Path(__file__).with_name("reviewed_advisories.json")


def npm_advisories(report: dict[str, Any]) -> dict[str, str]:
    out = {}
    for name, v in (report.get("vulnerabilities") or {}).items():
        for via in v.get("via") or []:
            if isinstance(via, dict) and via.get("severity") in ("high", "critical"):
                out[str(via.get("url") or "").rsplit("/", 1)[-1]] = f"{via.get('name') or name}: {via.get('title')}"
    return out


def pip_advisories(report: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for d in report.get("dependencies") or []:
        for v in d.get("vulns") or []:
            ids = [v["id"], *(v.get("aliases") or [])]
            ghsa = next((i for i in ids if i.startswith("GHSA-")), v["id"])
            out[ghsa] = f"{d['name']} {d['version']}"
    return out


def decide(found: dict[str, str], reviewed: list[dict[str, str]], today: date) -> tuple[list[str], list[str]]:
    """(problems, notes)."""
    by_id = {r["id"]: r for r in reviewed}
    problems, notes = [], []
    for i, what in sorted(found.items()):
        r = by_id.get(i)
        if r is None:
            problems.append(f"NOT REVIEWED {i}: {what}")
        elif date.fromisoformat(r["review_by"]) < today:
            problems.append(f"REVIEW EXPIRED {i} ({r['review_by']}): {what}")
        else:
            notes.append(f"reviewed {i} until {r['review_by']}: {what} - {r['reason']}")
    notes += [f"no longer found, remove the entry: {i}" for i in sorted(set(by_id) - set(found))]
    return problems, notes


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("npm", "pip"):
        print(__doc__)
        return 2
    report = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    if argv[0] == "npm" and "vulnerabilities" not in report or argv[0] == "pip" and "dependencies" not in report:
        print("the audit report is incomplete (the audit itself failed): refused")
        return 2
    found = npm_advisories(report) if argv[0] == "npm" else pip_advisories(report)
    problems, notes = decide(found, json.loads(REVIEWED.read_text(encoding="utf-8"))[argv[0]], date.today())
    for line in (*notes, *problems):
        print(line)
    print(f"{len(problems)} open, {len(found)} found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
