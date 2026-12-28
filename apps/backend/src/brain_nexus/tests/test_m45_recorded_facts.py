"""Mission 45: facts that arise in the system are kept, and used: how sure a brand entry is and until when it counts, which
worker holds a step, how long data read with an access may be kept, the account an order was placed with."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import MetricObservationIn, ObjectiveRequest
from brain_nexus.agents.central_brain.service import CentralBrain
from brain_nexus.agents.central_brain.skills_research import traffic_stream
from brain_nexus.core import rc4_projection as rp
from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.memory.brand_memory import BrandMemory, Facts
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

K = "/sandbox/v1/knowledge"


# ---- pure ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,days,stream", [
    ("scheduled_release", 5, "predictive"), ("community_question", 5, "underserved_questions"), ("news_event", 20, "breaking_trends"),
    ("topic_trend", 1, "breaking_trends"), ("topic_trend", 7, "weekly_trends"), ("topic_trend", 30, "monthly_trends"),
    ("topic_trend", 120, "seasonal")])
def test_the_stream_follows_from_what_was_observed(kind, days, stream):
    assert traffic_stream(kind, "2026-12-01T00:00:00.000Z",
                          (datetime(2026, 12, 1) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z"))[0] == stream


def _obs(**kw):
    return MetricObservationIn.model_validate({
        "observation_id": "obs-m45-1", "platform": "youtube", "channel_id": "ch-1", "metric": "ctr", "value": 5.0, "unit": "percent",
        "window_start_at": "2026-12-01T00:00:00.000Z", "window_end_at": "2026-12-02T00:00:00.000Z", "observed_at": "2026-12-02T01:00:00.000Z",
        "source": "synthetic", "evidence_ref": "synthetic:m45", "synthetic": True, **kw})


def _refused(match: str, **kw) -> None:
    with pytest.raises(ValidationError, match=match):
        _obs(**kw)


def test_the_parts_of_a_rate_must_give_the_rate_and_only_an_estimate_is_unsure():
    _refused("both parts or none", numerator=5)
    _refused("do not give the stated rate", numerator=5, denominator=50)
    _refused("belong together", confidence="low")
    _refused("only an estimate", confidence="low", confidence_reason="few viewers")
    assert _obs(numerator=5, denominator=100).denominator == 100
    assert _obs(measure_class="estimated", confidence="low", confidence_reason="few viewers").confidence == "low"


# ---- brand entries ---------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def w():
    return S.world("m45rf", 2)


@pytest.fixture(scope="module")
def c(db, settings, w):
    with inprocess.build_client(settings, db, w.table) as client:
        S.onboard(client, w)
        yield client


def _add(c, w, brand, code=201, **kw):
    r = c.post(f"{K}/items", headers=w.h(f"{brand}:editor"), json={
        "brand_id": brand, "kind": "knowledge", "title": "Opening hours", "content": "The studio opens at nine.",
        "source_ref": "synthetic:m45:hours", **kw})
    assert r.status_code == code, r.text
    return r.json()


def _used(db, w, cid, brand) -> set[str]:
    return {str(k["item_id"]) for k in BrandMemory(db).knowledge(w.p(f"{brand}:editor"), brand, ("knowledge",), limit=100)}


def _listed(c, w, brand) -> dict[str, dict]:
    return {i["item_id"]: i for i in c.get(K, headers=w.h(f"{brand}:editor"), params={"brand_id": brand}).json()["items"]}


def test_an_entry_says_how_sure_it_is_and_stops_counting_at_its_end(c, db, w):
    cid = w.clients[0]
    b = f"{cid}-one"
    end = datetime.now(timezone.utc) + timedelta(seconds=4)
    short = _add(c, w, b, confidence="medium", confidence_reason="told by the owner", expires_at=end.isoformat())["item_id"]
    lasting = _add(c, w, b, title="Lasting", content="The studio is in the old town.")["item_id"]
    assert {short, lasting} <= _used(db, w, cid, b)
    with db.scoped(cid, b) as conn:
        rec = {r["record_ref"].split(":")[-1]: r for r in rp.records(conn, cid, b, "K03")}
    facts = next(v for k, v in rec.items() if short in v["record_ref"])["fields"]
    assert "medium" in str(facts) and "told by the owner" in str(facts) and "until_end_date" in str(facts)
    other = next(v for v in rec.values() if lasting in v["record_ref"])
    assert "until_replaced" in str(other["fields"]) and "confidence" in str(other)
    time.sleep(max(0.0, (end - datetime.now(timezone.utc)).total_seconds()) + 0.5)
    assert short not in _used(db, w, cid, b) and lasting in _used(db, w, cid, b)
    seen = _listed(c, w, b)
    assert (seen[short]["state"], seen[lasting]["state"]) == ("expired", "in_use")


def test_half_a_fact_is_refused(c, w):
    b = f"{w.clients[0]}-one"
    for bad in ({"confidence": "high"}, {"confidence_reason": "because of the notes"}, {"expires_at": "2020-01-01T00:00:00Z"},
                {"expires_at": "2030-01-01T00:00:00"}):
        assert _add(c, w, b, code=422, **bad)["error_code"]
    with pytest.raises(ValueError, match="low, medium or high"):
        Facts("certain", "I just know").checked()


def test_a_withdrawn_or_replaced_entry_is_out_of_use_at_once_and_stays_in_the_history(c, db, w):
    cid = w.clients[0]
    b, other = f"{cid}-one", w.clients[1]
    iid = _add(c, w, b, title="Price", content="A lesson costs ten coins.")["item_id"]
    new = _add(c, w, b, title="Price", content="A lesson costs twelve coins.", replaces=iid)["item_id"]
    assert new in _used(db, w, cid, b) and iid not in _used(db, w, cid, b)
    body = {"brand_id": b, "reason": "the price list was withdrawn"}
    assert c.post(f"{K}/items/{new}/withdraw", headers=w.h(f"{b}:viewer"), json=body).status_code == 403
    assert c.post(f"{K}/items/{new}/withdraw", headers=w.h(f"{other}-one:editor"), json=body).status_code == 403
    assert c.post(f"{K}/items/{new}/withdraw", headers=w.h(f"{other}-one:editor"),
                  json={**body, "brand_id": f"{other}-one"}).status_code == 404
    assert new in _used(db, w, cid, b)
    r = c.post(f"{K}/items/{new}/withdraw", headers=w.h(f"{b}:editor"), json=body)
    assert r.status_code == 200, r.text
    assert not {iid, new} & _used(db, w, cid, b)  # and the older version does not come back
    seen = _listed(c, w, b)
    assert seen[iid]["state"] == "replaced" and seen[new]["state"] != "in_use"
    assert c.post(f"{K}/items/{new}/withdraw", headers=w.h(f"{b}:editor"), json=body).status_code == 404
    assert not _listed(c, w, f"{other}-one")


# ---- a step held by a worker -----------------------------------------------------------------------------------------
def test_a_taken_step_names_its_worker_and_the_same_take_up_is_written_once(c, db, settings, w):
    cid = w.clients[0]
    b = f"{cid}-one"
    brain = CentralBrain(db, settings)
    _, view = brain.submit(w.p(f"{b}:editor"), ObjectiveRequest(
        objective="Create a short text about our opening hours", brand_id=b, platform="whatsapp",
        channel_id=f"{b}-whatsapp-1"), f"idem-{uuid.uuid4()}", "corr-m45")
    eid = view["execution_id"]
    for _ in range(2):
        brain.lease_step(eid, cid, b, "s1", 99)
    with db.scoped(cid, b) as conn:
        rows = conn.execute(text("SELECT payload FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid) AND"
                                 " kind = 'step_leased' AND payload->>'attempt' = '99'"), {"e": eid}).scalars().all()
        k06 = [r for r in rp.records(conn, cid, b, "K06") if eid in r["record_ref"]]
    assert len(rows) == 1 and rows[0]["worker_id"] == brain.worker_id
    assert not k06 or any(r["fields"]["worker_id"] for r in k06)


def test_a_worker_that_loses_a_step_is_recorded_when_the_next_one_takes_it(c, db, settings, w):
    cid = w.clients[0]
    b = f"{cid}-one"
    one, two = CentralBrain(db, settings), CentralBrain(db, settings)
    one.worker_id, two.worker_id = "worker-one", "worker-two"
    _, view = one.submit(w.p(f"{b}:editor"), ObjectiveRequest(
        objective="Create a short text about our opening days", brand_id=b, platform="whatsapp",
        channel_id=f"{b}-whatsapp-1"), f"idem-{uuid.uuid4()}", "corr-m45")
    eid = view["execution_id"]

    def leases():
        with db.scoped(cid, b) as conn:
            return conn.execute(text("SELECT payload FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid) AND"
                                     " kind = 'step_leased' AND step_id = 's9' ORDER BY seq"), {"e": eid}).scalars().all()

    one.lease_step(eid, cid, b, "s9", 1)
    two.lease_step(eid, cid, b, "s9", 1)  # no slot was free for the first: nobody lost anything
    assert ["lost" in x for x in leases()] == [False, False]
    one.lease_step(eid, cid, b, "s9", 2)  # the second attempt of Temporal: the first never ended
    last = leases()[-1]
    assert last["worker_id"] == "worker-one" and last["lost"] | {"taken_at": 0, "noticed_at": 0} == {
        "attempt": 1, "worker_id": "worker-two", "began": False, "taken_at": 0, "noticed_at": 0}
    one.store.record(cid, b, eid, "step", {"attempt": 2, "status": "COMPLETED"}, step_id="s9")
    two.lease_step(eid, cid, b, "s9", 1)
    assert "lost" not in leases()[-1]  # it ended with a result


def test_the_leased_state_is_before_running():
    run, step = {"status": "RUNNING"}, {"depends_on": [], "disposition": "EXECUTE"}
    assert rp._state(run, None, False, step, True) == "leased"
    assert rp._state(run, None, True, step, True) == "running"


# ---- the migration ---------------------------------------------------------------------------------------------------
def _columns(engine) -> set[str]:
    with engine.connect() as conn:
        return set(conn.execute(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_name IN ('memory_items',"
            " 'usage_records') AND column_name IN ('confidence', 'confidence_reason', 'expires_at', 'retention_rule',"
            " 'provider_account_ref')")).scalars())


def test_the_migration_goes_down_and_up(settings, admin_engine):
    from brain_nexus.tests.m44_support import drop_m44_rows

    full = _columns(admin_engine)
    assert len(full) == 5
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", "0066_recorded_facts-1")
        assert _columns(admin_engine) == set()
        _alembic("upgrade", "0066_recorded_facts")
        assert _columns(admin_engine) == full
    finally:
        bootstrap.migrate(settings)
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == SCHEMA_REVISION
