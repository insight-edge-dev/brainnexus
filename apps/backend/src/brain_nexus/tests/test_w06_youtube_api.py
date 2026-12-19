"""W06 on YouTube over the sandbox API and Temporal (Batch 4 lane D), DB-backed.

A YouTube ``short_video`` calendar entry runs W06: work plan, editorial strategy, W09 short script, fact-check, then
HOLDS at the creative step (``CREATIVE_PROFILE_PENDING``: no owner-approved YouTube creative profile). No approval
is created, nothing is scheduled or published, the entry returns to PLANNED with the reason. The same
Idempotency-Key never re-runs. A cancelled YouTube W06 execution stays CANCELLED: no later step or finalize resumes
it. Uses brand-a2 YouTube channel 2 on a date no other module uses.
"""

from __future__ import annotations

import asyncio
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.agents.central_brain.contracts import FailureClass, ObjectiveRequest, StandardPipelineParams
from brain_nexus.agents.central_brain.engine import StepFailure
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B2, P_B2, T1, TOKEN_TABLE, principal

PUB = secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE, PUB: {"actor_id": "actor-w06yt-pub", "roles": ["publisher"], "tenant_id": T1,
                              "brand_id": B2, "property_id": P_B2}}
H = {"Authorization": f"Bearer {PUB}"}
YT2 = f"{B2}-youtube-2"
BASE = "/sandbox/v1/pipeline"
DAY = date.today() + timedelta(days=73)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-w06yt-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.connect() as c:
        have = c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'"),
                         {"b": B2}).scalar_one()
    if not have:
        mem = BrandMemory(db)
        ed = principal(actor="editor-a2", roles=("brand_editor",), brand=B2, prop=None, human=True)
        for kind, title, content, tags in seed.ITEMS:
            mem.add_knowledge(ed, B2, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _entry(client, slot: str, topic: str, fmt: str = "short_video") -> str:
    r = client.post("/sandbox/v1/calendar/entries", headers={**H, **_idem()},
                    json={"brand_id": B2, "property_id": P_B2, "channel_id": YT2, "planned_date": DAY.isoformat(),
                          "slot_local": slot, "topic": topic, "category": "education", "format": fmt})
    assert r.status_code == 201, r.text
    return r.json()["entry_id"]


@pytest.fixture(scope="module")
def run(client):
    eid = _entry(client, "06:40", "Forex risk management basics for a YouTube Short")
    h = {**H, **_idem()}
    r = client.post(f"{BASE}/runs", headers=h, json={"brand_id": B2, "entry_id": eid})
    assert r.status_code == 202, r.text
    body = r.json()
    replay = client.post(f"{BASE}/runs", headers=h, json={"brand_id": B2, "entry_id": eid})
    assert replay.status_code == 202 and replay.json() == body  # same key: stored response, never a re-run
    return eid, body


def test_youtube_w06_holds_at_creative_profile(client, run, admin_engine):
    eid, body = run
    final = body["final"]
    assert final["spec_workflow_id"] == "W06" and final["status"] == "HELD", final
    assert final["held_at_step"] == "s5", final["returned_claims"]
    assert final["failure_message"].startswith("CREATIVE_PROFILE_PENDING")
    st = {s["index"]: s for s in final["steps"]}
    assert [(st[i]["role_id"], st[i]["capability_id"]) for i in range(1, 8)] == [
        ("A03", "O03"), ("A14", "C018"), ("A15", "C021"), ("A16", "C038"), ("A18", "C023"), ("A28", "C027"),
        ("A41", "O41")]
    assert [st[i]["status"] for i in range(1, 6)] == ["COMPLETED", "COMPLETED", "DRAFT", "COMPLETED", "HELD"]
    assert st[6]["status"] == st[7]["status"] == "NOT_RUN" and st[8]["status"] == "BLOCKED_BY_POLICY"
    assert final["fact_check_decision"] == "PASS_TO_NEXT_OWNER" and final["approval_id"] is None
    assert body["published"] is False and body["entry_status"] == "PLANNED"
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM approvals WHERE subject_ref LIKE :s"),
                         {"s": f"brain:{final['execution_id']}:%"}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM schedule_intents WHERE entry_id=:e"),
                         {"e": uuid.UUID(eid)}).scalar_one() == 0
        last = c.execute(text("SELECT status, last_error FROM content_calendar_entries WHERE entry_id=:e"),
                         {"e": uuid.UUID(eid)}).mappings().one()
    assert last["status"] == "PLANNED" and "CREATIVE_PROFILE_PENDING" in (last["last_error"] or "")


def test_cancelled_youtube_w06_is_never_resumed(client, run):
    """A cancel during the run finalizes CANCELLED; a late step or finalize never resumes or retries it."""
    from brain_nexus.workflows.central_brain import BrainRunInput, CentralBrainWorkflow, build_brain_worker
    from brain_nexus.workflows.worker import connect

    brain = client.app.state.sandbox.brain  # the same Central Brain the API runs W06 with
    eid = _entry(client, "06:50", "Forex risk management basics for a cancelled YouTube Short")
    ent = brain.calendar.get_entry(T1, B2, eid)  # as run_for_entry does: this run owns the entry while DRAFTING
    brain.calendar.transition(T1, B2, eid, "DRAFTING", actor="actor-w06yt-pub", reason="W06 cancellation test",
                              expected_version=ent["version"], correlation_id="corr-w06yt-cancel")
    req = ObjectiveRequest(objective=("Topic: Forex risk management basics for a cancelled YouTube Short\n\n"
                                      "Run the standard content pipeline for youtube: Forex risk management basics."),
                           brand_id=B2, property_id=P_B2, platform="youtube", channel_id=YT2, format="short_video",
                           standard_pipeline=StandardPipelineParams(entry_id=eid))
    row, _ = brain.store.create(tenant_id=T1, brand_id=B2, property_id=P_B2, actor_id="actor-w06yt-pub",
                                correlation_id="corr-w06yt-cancel", idempotency_key=f"idem-{uuid.uuid4()}",
                                request_sha256="2" * 64, objective=req.model_dump(mode="json"))
    xid = str(row["execution_id"])

    async def go():
        tc = await connect()
        queue = f"proto-cb-test-{uuid.uuid4()}"
        with ThreadPoolExecutor(max_workers=4) as ex:
            async with build_brain_worker(tc, queue, brain, ex):
                h = await tc.start_workflow(CentralBrainWorkflow.run, BrainRunInput(
                    xid, T1, B2, "corr-w06yt-cancel", {"s2": {"sleep_s": 4}}), id=f"central-brain-{xid}",
                    task_queue=queue)
                for _ in range(100):
                    done = {s["step_id"]: s["status"] for s in brain.store.get(T1, B2, xid)["steps"]}
                    if "s1" in done:
                        assert done["s1"] == "COMPLETED", done  # the cancel must land in s2, not after a hold
                        break
                    await asyncio.sleep(0.1)
                await h.cancel()
                return await h.result(rpc_timeout=None)

    res = asyncio.run(go())
    cur = brain.store.get(T1, B2, xid)
    assert res.status == "CANCELLED" and cur["status"] == "CANCELLED" and cur["spec_workflow_id"] == "W06"
    with pytest.raises(StepFailure) as e:  # a late/retried step activity is refused, never resumed
        brain.execute_step(xid, T1, B2, "s3", cur["plan"]["plan_sha256"], {}, 2)
    assert e.value.failure.failure_class is FailureClass.POLICY_BLOCKED and "CANCELLED" in e.value.failure.message
    again = brain.finalize(xid, T1, B2, "AWAITING_APPROVAL", None, {})
    assert again == {"status": "CANCELLED", "approval_id": None}  # a terminal state never changes
    assert not any(s["step_id"] in ("s3", "s4", "s5") for s in brain.store.get(T1, B2, xid)["steps"])
