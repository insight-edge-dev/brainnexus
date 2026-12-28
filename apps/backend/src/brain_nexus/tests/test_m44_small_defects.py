"""Mission 44 lane E: small defects closed (draft-test limit under a lock, asset roles of worker outputs, the brand
error code, Hindi descriptions, the brain monitor's response time and the environment it used to switch)."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import execution_audit, wording
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.agents.central_brain.runtime_paths import entry_points
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S

W = S.world("m44sd", 2)
ONE, TWO = W.clients


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        yield client


# ---- draft-test limit -------------------------------------------------------------------------------------------------
def _insert(conn, tenant: str, brand: str, objective: dict) -> None:
    e = uuid.uuid4()
    conn.execute(text(
        "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key,"
        " request_sha256, temporal_workflow_id, status, objective) VALUES (:e, :t, :b, 'x', 'c', :k, 'h', :w,"
        " 'RECEIVED', CAST(:o AS jsonb))"), {"e": e, "t": tenant, "b": brand, "k": str(e), "w": str(e),
                                             "o": json.dumps(objective)})


def test_two_tests_that_start_together_cannot_both_take_the_last_place(c, db):
    test = {"test": {"trigger": "test", "max_active": 1}}
    out: list[str] = []
    gate = threading.Barrier(2)

    def go(brand: str) -> None:
        try:
            with db.scoped(ONE, brand) as conn:
                gate.wait(10)
                _insert(conn, ONE, brand, test)
                time.sleep(0.4)  # the row is stored but not committed: without the lock the other one would not see it
            out.append("ok")
        except DBAPIError as e:
            out.append("limit" if "TEST_LIMIT" in str(e.orig) else str(e))

    ts = [threading.Thread(target=go, args=(b,)) for b in (f"{ONE}-one", f"{ONE}-two")]  # the limit is the client's
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert sorted(out) == ["limit", "ok"]
    with db.scoped(ONE, f"{ONE}-one") as conn:
        _insert(conn, ONE, f"{ONE}-one", {"kind": "anything"})  # any other work is not counted
    with db.scoped(TWO, f"{TWO}-one") as conn:
        _insert(conn, TWO, f"{TWO}-one", test)  # another client has its own places


# ---- media worker outputs ----------------------------------------------------------------------------------------------
def test_a_worker_registers_its_outputs_with_their_roles(monkeypatch):
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.workflows.media_job import FinalizeInput, MediaJobCore

    got: dict = {}
    fin = SimpleNamespace(**{f: None for f in FinalizeInput.__dataclass_fields__})
    fin.tenant_id, fin.brand_id, fin.state, fin.outputs = "t", "b", "SUCCEEDED", ["a" * 64]
    fin.output = {"result": {"assets": [{"asset_sha256": "a" * 64, "role": "video"}]}, "reused": False}
    monkeypatch.setattr(mj, "MediaJobStore", lambda db: SimpleNamespace(finalize=lambda *a, **k: {"created_by": "me", "correlation_id": "run-1"}))
    monkeypatch.setattr(mj, "job_store", lambda **k: SimpleNamespace(
        head=lambda *a: SimpleNamespace(provenance=SimpleNamespace(synthetic=True))))
    monkeypatch.setattr(mj, "register_outputs", lambda *a, **k: got.update(k) or 1)
    MediaJobCore(None).core_media_job_finalize(fin)
    assert got["roles"] == {"a" * 64: "video"} and got["run"] == "run-1"


# ---- error code ----------------------------------------------------------------------------------------------------------
def test_research_names_the_missing_brand(c):
    r = c.get("/sandbox/v1/research/runs", headers=W.h(f"{ONE}:admin1"))
    assert (r.status_code, r.json().get("error_code")) == (422, "BRAND_REQUIRED"), r.text


# ---- Hindi description ---------------------------------------------------------------------------------------------------
def test_a_hindi_description_has_no_english_sentence_of_its_own():
    from brain_nexus.agents.central_brain import skills_b7d_description as DE
    from brain_nexus.agents.central_brain.skills_video import ScriptBeat

    beats = [ScriptBeat(beat_id="b1", kind="point", text="रोटी का आटा बीस मिनट ढककर रखें।", support=("k1",), est_seconds=3)]
    en = DE.describe("Roti", beats, (), False, {}, True).description
    assert "A learning video on Roti." in en and "References:" in en and "not recorded" in en
    tok = wording.LANGUAGE.set("hi")
    try:
        hi = DE.describe("रोटी का आटा", beats, (), False, {"k1": "doc:1"}, True).description
    finally:
        wording.LANGUAGE.reset(tok)
    own = [x for x in hi.splitlines() if x and x != DE.DISCLOSURE and not x.startswith("[")]
    assert own and all(wording.matches(x, "hi") for x in own), own
    assert DE.DISCLOSURE in hi  # the synthetic notice is never dropped


# ---- brain monitor ---------------------------------------------------------------------------------------------------------
def test_the_audit_is_kept_and_never_touches_the_environment(monkeypatch):
    reg = default_registry()
    seen: list[str] = []
    monkeypatch.setenv("BN_ENV", "development")
    monkeypatch.setattr(os.environ.__class__, "__setitem__", lambda self, k, v: seen.append(k))
    assert any(entry_points(reg).values())
    monkeypatch.undo()
    assert seen == []
    first = execution_audit.audit(reg)
    t = time.perf_counter()
    assert execution_audit.audit(reg) is first and time.perf_counter() - t < 0.05
    assert first == execution_audit._audit(reg)
    monkeypatch.setenv("BN_ROUTING_PROPOSALS", "RP-W08-W09-DESCRIPTION-REFERENCES")
    monkeypatch.setenv("BN_ENV", "development")
    execution_audit.audit(reg)  # another set of proposals: computed again, not the old answer
    assert reg._audit_kept[0][0] == execution_audit.enabled_proposals()


def test_the_monitor_lists_the_newest_work_of_every_client(c, db):
    for i, (t, b) in enumerate(((ONE, "one"), (TWO, "one"), (ONE, "two"))):
        with db.scoped(t, f"{t}-{b}") as conn:
            _insert(conn, t, f"{t}-{b}", {"topic": f"newest {i}"})
    r = c.get("/sandbox/v1/brain-monitor/executions", headers=W.h("padmin1"), params={"limit": 3})
    assert [x["topic"] for x in r.json()["items"]] == ["newest 2", "newest 1", "newest 0"] and r.json()["more"] is True
    r = c.get("/sandbox/v1/brain-monitor/executions", headers=W.h(f"{ONE}-one:editor"), params={"limit": 50})
    assert {x["brand_id"] for x in r.json()["items"]} == {f"{ONE}-one"}
    t0 = time.perf_counter()
    assert c.get("/sandbox/v1/brain-monitor/overview", headers=W.h("padmin1")).status_code == 200
    assert c.get("/sandbox/v1/brain-monitor/overview", headers=W.h("padmin1")).status_code == 200
    print("overview twice", round(time.perf_counter() - t0, 2))
