"""Mission 45, W33: the monitoring run reads what is stored for its own brand, says "not known" where nothing is recorded, and
takes no typed observation beside it (throwaway database, everything synthetic)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME
from brain_nexus.tests.test_m45_guardian_db import OP, H, c, no, ok, people, q, two_clients  # noqa: F401
from brain_nexus.tests.wire_rules import wire_errors

A, B = "m45mr", "m45ms"
people(A, B)
U = "/sandbox/v1/monitoring/runs"


@pytest.fixture(scope="module")
def world(c):  # noqa: F811
    return two_clients(c, A, B)


def run(c, who: str, code: int = 202, **body) -> dict:  # noqa: F811
    return ok(c.post(U, headers=H(f"{who}:author"), json={"from_records": True, **body}), code)


def said(out: dict) -> dict[str, str]:
    """What the first step says about each state that is not good; a state that is missing here is good."""
    return dict(x.rsplit(": ", 1) for x in out["steps"][0]["findings"])


def checks_ran(db, failed: float = 0.0) -> None:
    with db.scoped(OP) as conn:
        ME.store(conn, OP, "check_pass", "all", failed, "failed", "critical" if failed else "ok", "the pass itself", clients=2)


def test_the_monitoring_run_reads_the_records_of_its_own_brand(c, world, db, admin_engine):  # noqa: F811
    with admin_engine.begin() as a:  # a pass of an earlier test file would count as a pass of now
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM guardian_measurements WHERE measure='check_pass'"))
    out = run(c, A)
    assert wire_errors(out) == [] and out["from_records"] is True and out["status"] == "AWAITING_APPROVAL" and out["applied"] is False
    s = said(out)
    # no check ran, nothing is connected and no link is registered: none of this is good
    assert {s[k] for k in ("automatic checks", "serious alerts", "other alerts", "lost connections", "broken links")} == {"UNKNOWN"}
    assert "open incidents" not in s and "work stopped" not in s  # these are records themselves: none is none

    checks_ran(db)
    s = said(run(c, A))
    assert not {"automatic checks", "serious alerts", "other alerts"} & set(s) and s["broken links"] == "UNKNOWN"

    with db.scoped(A) as conn:
        AL.raise_alert(conn, A, AL.Finding("sample", "sample.kind", "m45mr:1", "critical", "Something is wrong", "It stands still.",
                                           "Look at it.", "/platform/guardian", "brand", f"{A}-one", f"{A}-one"))
    q(admin_engine, "INSERT INTO guardian_destination_checks (tenant_id, brand_id, url, result, code, stand_in, checked_by)"
      " VALUES (:t, :b, 'https://m45mr.test/', 'unhealthy', 'DNS_FAILED', true, 'm45mr')", t=A, b=f"{A}-one")
    s = said(run(c, A))
    assert (s["serious alerts"], s["broken links"]) == ("RED", "RED")
    other = said(run(c, B))
    assert "serious alerts" not in other and other["broken links"] == "UNKNOWN"  # the other client is not touched by it

    checks_ran(db, 1.0)
    assert said(run(c, B))["serious alerts"] == "UNKNOWN"  # a check that failed may have missed one
    listed = ok(c.get(U, headers=H(f"{A}:author")))["items"]
    assert len(listed) == 3 and all(x["from_records"] for x in listed)


def test_recorded_and_typed_do_not_mix_and_only_the_own_brand_is_read(c, world):  # noqa: F811
    typed = {"metrics": [{"metric_id": "m1", "value": 1.0, "observed_status": "GREEN", "visibility": "public"}]}
    no(c.post(U, headers=H(f"{A}:author"), json={"from_records": True, **typed}), 422, "VALIDATION_FAILED")
    no(c.post(U, headers=H(f"{A}:author"), json={"from_records": True, "viewer": "client"}), 422, "VALIDATION_FAILED")
    out = ok(c.post(U, headers=H(f"{A}:author"), json=typed), 202)
    assert out["from_records"] is False
    no(c.post(U, headers=H(f"{A}:author"), json={"from_records": True, "brand_id": f"{B}-one"}), 403, "SCOPE_DENIED")
    assert c.post(U, headers=H(f"{A}:viewer"), json={"from_records": True}).status_code == 403
    no(c.post(U, headers=H(f"{A}:approver"), json={"from_records": True}), 403, "FORBIDDEN")


def test_the_pieces_of_the_month_are_counted_once_and_decisions_are_named(c, world, db, settings, admin_engine):  # noqa: F811
    from brain_nexus.core import monitoring_records as MR

    before = MR.read(db, settings, A, f"{A}-one")
    assert [r["value"] for r in before["records"]] == [0.0] * 4 and all(m["visibility"] == "private" for m in before["metrics"])
    ids = {d: str(uuid.uuid4()) for d in ("GO", "PENDING")}
    for d, i in ids.items():
        q(admin_engine, "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, author_id, approver_id, approver_human,"
          " risk_class, level, decision, source, synthetic) VALUES (:i, :t, :b, 'm45mr', 'm45mr-author', :p, :h, 'standard', 'L3_human', :d, 'SANDBOX', true)",
          i=i, t=A, b=f"{A}-one", p="m45mr-approver" if d == "GO" else None, h=d == "GO", d=d)
    try:
        now = MR.read(db, settings, A, f"{A}-one")["decision_actions"]
        assert f"approved: {ids['GO']}" in now and not [x for x in now if ids["PENDING"] in x]
        assert not [x for x in MR.read(db, settings, B, f"{B}-one")["decision_actions"] if ids["GO"] in x]
    finally:
        with admin_engine.begin() as a:
            a.execute(text("SET LOCAL session_replication_role = replica"))
            a.execute(text("DELETE FROM approvals WHERE subject_ref='m45mr'"))
