"""Mission 43 lane J: a known vulnerability without a current review fails CI (``tools/ci/audit_gate.py``)."""

from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
spec = importlib.util.spec_from_file_location("audit_gate", ROOT / "tools" / "ci" / "audit_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

NPM = {"vulnerabilities": {
    "a": {"via": ["b"]},
    "b": {"via": [{"severity": "high", "name": "b", "title": "bad", "url": "https://github.com/advisories/GHSA-1"},
                  {"severity": "low", "name": "b", "title": "minor", "url": "https://github.com/advisories/GHSA-2"}]}}}
PIP = {"dependencies": [{"name": "x", "version": "1", "vulns": [{"id": "PYSEC-1", "aliases": ["CVE-1", "GHSA-9"]}]},
                        {"name": "y", "version": "2", "vulns": []}]}


def test_only_a_current_review_lets_an_advisory_pass():
    found = gate.npm_advisories(NPM)
    assert found == {"GHSA-1": "b: bad"} and gate.pip_advisories(PIP) == {"GHSA-9": "x 1"}
    day = date(2026, 12, 25)
    assert gate.decide(found, [], day)[0] == ["NOT REVIEWED GHSA-1: b: bad"]
    r = {"id": "GHSA-1", "reason": "not used", "review_by": "2026-12-25"}
    assert gate.decide(found, [r], day)[0] == []
    assert gate.decide(found, [{**r, "review_by": "2026-12-24"}], day)[0][0].startswith("REVIEW EXPIRED")
    assert "remove the entry" in gate.decide({}, [r], day)[1][0]


def test_a_broken_report_is_refused_and_every_review_has_a_reason_and_a_date(tmp_path):
    f = tmp_path / "r.json"
    f.write_text('{"error": "network"}', encoding="utf-8")
    assert gate.main(["npm", str(f)]) == 2 and gate.main(["pip", str(f)]) == 2
    for r in [x for v in json.loads(gate.REVIEWED.read_text(encoding="utf-8")).values() for x in v]:
        assert len(r["reason"]) > 30 and date.fromisoformat(r["review_by"]) and r["id"].startswith("GHSA-")
