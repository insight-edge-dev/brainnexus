"""Mission 45, CA44-V4C27: a cheaper engine that people judged as good becomes the setting of the brand only when a second person
approves it, only while everything stands as it was measured, and an administrator takes it back. No provider is called."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core import engine_change as EC
from brain_nexus.core.engine_results import ENOUGH
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.tests import m45_content_support as CS
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m43_provider_selection import drop_selections
from brain_nexus.tests.test_m45_guardian_db import H, c, no, ok, people, two_clients  # noqa: F401

A, B = "m45ea", "m45eb"
people(A, B)
RUNS, ENGINES = "/sandbox/v1/monitoring/runs", "/sandbox/v1/work-registry/engines"
SELECT = "/sandbox/v1/platform/provider-selections"
OPEN = {"narration": "elevenlabs", "client_may": {"narration": ["elevenlabs", "openai"], "quality": ["economy", "premium"]}}


def ordered(admin_engine, tenant: str, provider: str, cost: int, approved: int, refused: int = 0, *, practice: bool = False) -> None:
    """Pieces whose voice this engine made, with what people decided about each. Written as records, nothing goes out."""
    for n in range(approved + refused):
        p = CS.finished(admin_engine, f"{provider} {n}", brand=f"{tenant}-one", tenant=tenant, prop=None, real=False)
        with admin_engine.begin() as a:
            a.execute(text("SET LOCAL session_replication_role = replica"))
            a.execute(text("UPDATE approvals SET decision=:d, approver_id='m45e-reader', approver_human=true WHERE approval_id=CAST(:a AS uuid)"),
                      {"d": "GO" if n < approved else "REJECTED", "a": p["approval"]})
            a.execute(text("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, state,"
                           " charge_status, attempts, synthetic, cost_microcredits) VALUES (:t, :b, :p, 'speech', 'm1', :k, :c, 'SUCCEEDED', 'CONFIRMED', 1, :s, :m)"),
                      {"t": tenant, "b": f"{tenant}-one", "p": provider, "k": f"m45e-{uuid.uuid4()}", "c": f"prod-{str(p['run'])[:8]}", "s": practice, "m": cost})


@pytest.fixture(scope="module")
def world(c, db, admin_engine, tmp_path_factory):  # noqa: F811
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PROVIDER_PIPELINES", str(tmp_path_factory.mktemp("m45e") / "absent.json"))
    two_clients(c, A, B)
    ordered(admin_engine, A, "elevenlabs", 900, ENOUGH)
    yield {t: select(c, t, OPEN) for t in (A, B)}
    mp.undo()
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM provider_requests WHERE idempotency_key LIKE 'm45e-%'"))
        a.execute(text("DELETE FROM approvals WHERE approver_id = 'm45e-reader'"))
        a.execute(text("DELETE FROM media_assets WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B})
        a.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%' AND tenant_id IN (:a, :b)"), {"a": A, "b": B})
    drop_m44_rows(admin_engine)
    drop_selections(admin_engine)


def select(c, tenant, selection):  # noqa: F811
    return ok(c.post(SELECT, headers=H("one"), json={"name": f"Voice {tenant}", "selection": selection, "reason": "test choice", "tenant_id": tenant}), 201)


def page(c, tenant=A, who="author"):  # noqa: F811
    return ok(c.get(ENGINES, headers=H(f"{tenant}:{who}"), params={"brand_id": f"{tenant}-one"}))


def ask(c, tenant=A):  # noqa: F811
    return ok(c.post(RUNS, headers=H(f"{tenant}:author"), json={"from_records": True}), 202)


def decide(c, db, out, who="approver", decision="approve", tenant=A):  # noqa: F811
    with db.scoped(tenant) as conn:
        sha = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"), {"a": uuid.UUID(out["approval_id"])}).scalar_one()
    return c.post(f"/sandbox/v1/approvals/{out['approval_id']}/decision", headers=H(f"{tenant}:{who}"), json={"decision": decision, "asset_hash": sha, "note": "looked at the figures"})


def voice(db, tenant=A):
    return pp.resolve_safe(f"{tenant}-one", tenant_id=tenant, db=db)[0].narration


def orders(db, tenant=A):
    with db.scoped(tenant) as conn:
        return conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t"), {"t": tenant}).scalar_one()


def test_too_little_or_worse_is_never_proposed_and_practice_never_counts(c, world, admin_engine, db):  # noqa: F811
    assert page(c)["options"] == [] and ask(c)["engine_change"] is None
    ordered(admin_engine, A, "openai", 300, ENOUGH, practice=True)
    assert page(c)["options"] == []
    ordered(admin_engine, A, "openai", 300, ENOUGH - 2)
    assert page(c)["options"] == []  # two decisions are missing
    ordered(admin_engine, A, "openai", 300, 0, 2)
    x, = page(c)["options"]
    assert (x["state"], x["saving_pct"], x["approved_before_pct"], x["approved_after_pct"]) == ("fewer_approved", 67, 100, 80)
    assert ask(c)["engine_change"] is None and voice(db) == "elevenlabs"
    ordered(admin_engine, A, "elevenlabs", 900, 0, 5)  # the engine in force is not better any more
    assert page(c)["options"][0]["state"] == "ready" and page(c, B)["options"] == []


def test_the_change_needs_a_second_person_and_goes_back(c, world, db):  # noqa: F811
    before, out = orders(db), ask(c)
    assert out["status"] == "AWAITING_APPROVAL" and out["applied"] is False
    assert "from elevenlabs to openai" in out["engine_change"] and out["engine_change"] in out["payload"] and "nothing else is applied" in out["payload"]
    assert voice(db) == "elevenlabs"  # a proposal changes nothing
    assert decide(c, db, out, who="author").status_code == 403 and voice(db) == "elevenlabs"
    refused = ask(c)
    ok(decide(c, db, refused, decision="reject"))
    assert voice(db) == "elevenlabs" and page(c)["changes"][0]["applied"] is False
    ok(decide(c, db, out))
    assert voice(db) == "openai" and voice(db, B) == "elevenlabs"
    done = page(c)["changes"][0]
    assert done["applied"] and done["can_go_back"] and done["execution_id"] == out["execution_id"]
    listed = {x["execution_id"]: x["applied"] for x in ok(c.get(RUNS, headers=H(f"{A}:author")))["items"]}
    assert listed[out["execution_id"]] is True and listed[refused["execution_id"]] is False
    body = {"brand_id": f"{A}-one", "execution_id": out["execution_id"], "reason": "The voice sounds different."}
    no(c.post(f"{ENGINES}/back", headers=H(f"{A}:author"), json=body), 403, "CLIENT_ADMIN_REQUIRED")
    no(c.post(f"{ENGINES}/back", headers=H(f"{B}:admin"), json=body), 403, "SCOPE_DENIED")
    back = ok(c.post(f"{ENGINES}/back", headers=H(f"{A}:admin"), json=body))["changes"][0]
    assert voice(db) == "elevenlabs" and back["taken_back"]["by"] == f"{A}-admin" and back["can_go_back"] is False
    no(c.post(f"{ENGINES}/back", headers=H(f"{A}:admin"), json=body), 409, "NOTHING_TO_TAKE_BACK")
    assert orders(db) == before  # no provider was asked for anything


def test_an_approval_counts_only_for_what_was_measured(c, world, db, admin_engine):  # noqa: F811
    first, second, third = ask(c), ask(c), ask(c)
    rule = world[A]
    url = f"{SELECT}/{rule['rule_id']}"
    closed = {"narration": "elevenlabs", "client_may": {"quality": ["economy", "premium"]}}
    ok(c.patch(url, headers=H("one"), json={"expected_version": 1, "reason": "not for this client", "selection": closed}))
    assert page(c)["options"][0]["state"] == "not_open"
    ok(decide(c, db, first))
    assert voice(db) == "elevenlabs" and "no longer open" in page(c)["changes"][0]["why"]
    ok(c.patch(url, headers=H("one"), json={"expected_version": 2, "reason": "open again", "selection": OPEN}))
    ordered(admin_engine, A, "openai", 300, 0, 9)  # people did not like it
    ok(decide(c, db, second))
    assert voice(db) == "elevenlabs" and "figures no longer" in page(c)["changes"][0]["why"]
    ok(c.put("/sandbox/v1/provider-options", headers=H(f"{A}:admin"), params={"brand_id": f"{A}-one"},
             json={"choice": {"narration": "openai", "quality": "economy"}, "expected_version": page_version(c)}))
    ok(decide(c, db, third))
    assert "openai is in use" in page(c)["changes"][0]["why"] and pp.resolve_safe(f"{A}-one", tenant_id=A, db=db)[0].quality == "economy"


def page_version(c) -> int:  # noqa: F811
    return ok(c.get("/sandbox/v1/provider-options", headers=H(f"{A}:admin"), params={"brand_id": f"{A}-one"}))["version"]


def test_typed_figures_never_change_a_setting(c, world, db):  # noqa: F811
    typed = {"candidates": [{"candidate_id": "engine:narration:elevenlabs>openai", "baseline_units": 9.0, "candidate_units": 1.0,
                             "independent_regression": "PASS", "regression_run_by": "somebody", "proposed_by": "me"}]}
    out = ok(c.post(RUNS, headers=H(f"{B}:author"), json=typed), 202)
    assert out["engine_change"] is None
    ok(decide(c, db, out, tenant=B))
    assert voice(db, B) == "elevenlabs" and page(c, B)["changes"] == []


def test_a_name_that_is_no_setting_is_no_change():
    row = {"decision": "PROMOTION_PROPOSED", "estimated_saving_ratio": 0.5}
    say = lambda cid: EC.proposed({"from_records": True}, [{"capability_id": "V4C27", "rows": [{**row, "candidate_id": cid}]}])  # noqa: E731
    assert say("engine:budget:a>b") is None and say("cache-1") is None and say("engine:narration:a>") is None
    assert say("engine:narration:a>b")["saving_pct"] == 50
