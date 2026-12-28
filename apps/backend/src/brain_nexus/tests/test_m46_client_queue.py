"""Mission 46: a platform administrator reads the approvals of a named client and decides nothing there; and the counts of one client
are the same on every page (approvals, content, both overviews, calendar). Throwaway database; nothing is sent anywhere."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.clients import operator_tenant
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m45_content_support as S

T, U = "tenant-m46-queue", "tenant-m46-queue-two"
Q1, Q2, X1 = "brand-m46-queue-one", "brand-m46-queue-two", "brand-m46-queue-other"
WHO = {"padmin": (["platform_admin"], operator_tenant(), None),
       "staff": (["sandbox_approver", "brand_editor", "tenant_admin"], operator_tenant(), None),  # of the platform, but no administrator of it
       "robot": (["platform_admin"], operator_tenant(), None),
       "both": (["platform_admin", "sandbox_approver"], operator_tenant(), None),
       "owner": (["tenant_admin", "sandbox_approver"], T, None), "approver": (["sandbox_approver"], T, Q1), "viewer": (["client_viewer"], T, Q1),
       "stranger": (["tenant_admin", "sandbox_approver"], U, None)}
TOK = {k: secrets.token_urlsafe(32) for k in WHO}
PATH = "/sandbox/v1/approvals"


def ask(c, who: str, path: str, *, method: str = "GET", body: dict | None = None, **params):
    return c.request(method, f"/sandbox/v1/{path}", params=params, json=body,
                     headers={"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": uuid.uuid4().hex})


def good(r) -> dict:
    assert r.status_code == 200, r.text[:900]
    return r.json()


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


def change(c, piece: dict, stages: dict[int, str], state: dict, *, run: str = "AWAITING_APPROVAL") -> None:
    r = c.execute(text("SELECT result FROM brain_executions WHERE execution_id=:e"), {"e": piece["run"]}).scalar_one()
    r["stages"] = [{**s, "status": stages.get(s["index"], s["status"])} for s in r["stages"]]
    r["state"], r["run_status"] = {**r["state"], **state}, run
    c.execute(text("UPDATE brain_executions SET result = CAST(:r AS jsonb) WHERE execution_id=:e"), {"r": json.dumps(r), "e": piece["run"]})


def entry(c, status: str, topic: str, at: datetime) -> uuid.UUID:
    eid = uuid.uuid4()
    c.execute(text("INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, channel_id, platform, planned_date, slot_local, timezone, topic,"
                   " topic_key, category, format, priority, status, source, created_by) VALUES (:e, :t, :b, :ch, 'youtube', :d, :s, 'UTC', :x, :x, 'general',"
                   " 'shorts', 3, :st, 'manual', 'm46')"),
              {"e": eid, "t": T, "b": Q1, "ch": f"{Q1}-youtube-1", "d": at.date(), "s": at.strftime("%H:%M"), "x": topic, "st": status})
    return eid


@pytest.fixture(scope="module")
def world(db, settings, admin_engine, tmp_path_factory):
    """One client with two brands: three pieces wait, one is still being made, one is planned, one approved, one refused; a draft and a
    working step wait too. Another client has one waiting piece."""
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp("m46q")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Queue one'), (:u, 'Queue two')"), {"t": T, "u": U})
    for t, b in ((T, Q1), (T, Q2), (U, X1)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"prop-{b}")
    piece = lambda title, b=Q1, t=T: S.finished(admin_engine, title, brand=b, tenant=t, prop=None)  # noqa: E731
    p = {k: piece(f"Subject {k}") for k in ("first", "second", "making", "planned", "approved", "refused")}
    p["third"], p["theirs"] = piece("Subject third", Q2), piece("Subject of the other client", X1, U)
    at = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    intent = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for k, decision in (("planned", "GO"), ("approved", "GO"), ("refused", "REJECTED")):
            c.execute(text("UPDATE approvals SET decision=:d, approver_id='m46-approver', approver_role='sandbox_approver', approver_human=true,"
                           " approver_kind='SANDBOX_SYNTHETIC' WHERE approval_id=:a"), {"d": decision, "a": p[k]["approval"]})
        change(c, p["making"], {12: "RUNNING"}, {}, run="RUNNING")
        change(c, p["planned"], {16: "PASS", 17: "PASS"}, {"schedule": {"intent_id": str(intent)}})
        e = entry(c, "SCHEDULE_PREPARED", "planned", at)
        entry(c, "AWAITING_APPROVAL", "first", at + timedelta(hours=1))
        entry(c, "CANCELLED", "gone", at + timedelta(hours=2))
        c.execute(text("INSERT INTO schedule_intents (intent_id, tenant_id, brand_id, entry_id, channel_id, platform, approval_id, asset_sha256, scheduled_at,"
                       " timezone, local_time, idempotency_key, state, retry_plan, preflight, created_by) VALUES (:i, :t, :b, :e, :ch, 'youtube', :a, :h, :at,"
                       " 'UTC', :l, :k, 'PREPARED', '{}', '{}', 'm46')"),
                  {"i": intent, "t": T, "b": Q1, "e": e, "ch": f"{Q1}-youtube-1", "a": p["planned"]["approval"], "h": p["planned"]["asset"], "at": at,
                   "l": at.strftime("%H:%M"), "k": f"m46-{intent}"})
        for wf in ("W12", "W02"):  # a text that is no content item, and a step of the work before a person
            run, aid = uuid.uuid4(), uuid.uuid4()
            c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class, level, decision, source,"
                           " synthetic) VALUES (:a, :t, :b, :s, :h, 'agent:A15', 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"),
                      {"a": aid, "t": T, "b": Q1, "s": f"brain:{run}:{wf} result", "h": "2" * 64})
            c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                           " temporal_workflow_id, spec_workflow_id, status, objective, plan, result, approval_id) VALUES (:e, :t, :b, 'agent:run', 'c', :k, :h, :k,"
                           " :w, 'AWAITING_APPROVAL', '{}', CAST(:p AS jsonb), '{\"payload\": \"Words.\"}', :a)"),
                      {"e": run, "t": T, "b": Q1, "k": f"m46-{run}", "h": "0" * 64, "w": wf, "p": json.dumps({"workflow_id": wf, "workflow_name": "Work"}), "a": aid})
    with admin_engine.begin() as c:  # the rows above went in without triggers; an ordinary write notes each piece for the index, as every write
        c.execute(text("UPDATE brain_executions SET updated_at = updated_at WHERE tenant_id = ANY(:t)"), {"t": [T, U]})  # of the program does
    table = {TOK[k]: {"actor_id": f"m46-{k}", "roles": r, "tenant_id": t, "brand_id": b, "property_id": None, "human": k != "robot"}
             for k, (r, t, b) in WHO.items()}
    with TestClient(create_app(settings=settings, db=db, authn=S.Accounts(table))) as client:
        yield client, p
    mp.undo()
    S.wipe(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("schedule_intents", "content_calendar_entries", "approvals"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)"), {"t": [T, U]})


def looks(db) -> list[dict]:
    with db.scoped(operator_tenant()) as conn:
        return [e for e in (json.loads(x) for x in conn.execute(text(
            "SELECT event::text FROM audit_log WHERE tenant_id = :t AND event::text LIKE '%platform.client_page.read%' ORDER BY created_at"),
            {"t": operator_tenant()}).scalars()) if PATH in json.dumps(e)]


def decided(engine) -> list[tuple]:
    with engine.connect() as c:
        return [tuple(r) for r in c.execute(text(
            "SELECT to_jsonb(a)::text FROM approvals a WHERE tenant_id = ANY(:t) UNION ALL SELECT to_jsonb(s)::text FROM approval_signoffs s"
            " WHERE tenant_id = ANY(:t) ORDER BY 1"), {"t": [T, U]})]


# ---- who may read ---------------------------------------------------------------------------------------------------------
def test_the_administrator_reads_what_the_client_reads_and_every_look_is_recorded(world, db):
    c, p = world
    before = len(looks(db))
    mine, theirs = good(ask(c, "padmin", "approvals", tenant_id=T, limit=100)), good(ask(c, "owner", "approvals", limit=100))
    ids = [i["approval_id"] for i in mine["items"]]
    assert ids == [i["approval_id"] for i in theirs["items"]] and mine["counts"] == theirs["counts"]
    assert {p[k]["approval"] for k in ("first", "third")} <= set(ids) and p["theirs"]["approval"] not in ids  # both brands, no other client
    got = looks(db)
    assert len(got) == before + 1 and T in json.dumps(got[-1]) and "m46-padmin" in json.dumps(got[-1])
    # they may decide none of it, and the answer says so for every open one
    assert mine["deciding"]["may_decide"] is False
    assert {i["why_not"] for i in mine["items"] if i["decision"] == "PENDING"} == {"ROLE"}
    one = good(ask(c, "padmin", "approvals", tenant_id=T, brand_id=Q2))
    assert [i["approval_id"] for i in one["items"]] == [p["third"]["approval"]]
    own = ask(c, "padmin", "approvals", limit=100)  # without a named client: the own organization, as before
    assert own.status_code == 200 and not any(p[k]["approval"] in own.text for k in p)
    assert len(looks(db)) == before + 2


@pytest.mark.parametrize("who", ["staff", "robot", "stranger"])
def test_nobody_else_reads_the_queue_of_a_client_that_is_not_theirs(world, db, who):
    c, p = world
    before = len(looks(db))
    r = ask(c, who, "approvals", tenant_id=T)
    assert no(r) == (403, "SCOPE_DENIED") and p["first"]["approval"] not in r.text
    assert no(ask(c, who, "approvals", tenant_id=T, brand_id=Q1)) == (403, "SCOPE_DENIED")
    assert p["first"]["approval"] not in ask(c, who, "approvals").text and len(looks(db)) == before


def test_people_of_the_client_name_no_other_client_and_an_unknown_one_is_not_found(world):
    c, p = world
    for who in ("owner", "approver"):
        assert no(ask(c, who, "approvals", tenant_id=U)) == (403, "SCOPE_DENIED")
    assert ask(c, "viewer", "approvals", tenant_id=U).status_code == 403
    assert good(ask(c, "approver", "approvals", tenant_id=T, brand_id=Q2))["items"] != []  # their own client: their own brand, whatever is named
    assert p["third"]["approval"] not in ask(c, "approver", "approvals", tenant_id=T, brand_id=Q2, limit=100).text
    assert no(ask(c, "padmin", "approvals", tenant_id="nobody-m46")) == (404, "NOT_FOUND")
    assert no(ask(c, "padmin", "approvals", tenant_id=T, brand_id=X1)) == (404, "NOT_FOUND")


# ---- nothing is decided here ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("who,named,other", [("padmin", "CLIENT_READ_ONLY", "FORBIDDEN"), ("both", "CLIENT_READ_ONLY", "NOT_FOUND"),
                                             ("staff", "SCOPE_DENIED", "NOT_FOUND"), ("stranger", "SCOPE_DENIED", "NOT_FOUND")])
def test_no_decision_goes_through_this_view(world, admin_engine, who, named, other):
    c, p = world
    before = decided(admin_engine)
    path = f"approvals/{p['first']['approval']}/decision"
    for decision in ("approve", "reject"):
        body = {"decision": decision, "asset_hash": p["first"]["asset"], "content_version": 1, "note": None}
        assert no(ask(c, who, path, method="POST", body=body, tenant_id=T)) == (403, named)
        assert no(ask(c, who, path, method="POST", body=body, tenant_id=T, brand_id=Q1)) == (403, named)
        assert no(ask(c, who, path, method="POST", body=body))[1] == other  # nor without naming the client
    assert decided(admin_engine) == before


# ---- the same count on every page ----------------------------------------------------------------------------------------
def test_the_counts_of_one_client_agree_on_every_page(world):
    c, p = world
    per: dict[str, tuple] = {}
    for who, named in (("padmin", {"tenant_id": T}), ("owner", {})):
        over, home = good(ask(c, who, "content/overview", **named)), good(ask(c, who, "command-overview", **named))
        count = {s["status"]: s["count"] for s in over["status_counts"]}
        q = good(ask(c, who, "approvals", hide_working_steps=True, limit=100, **named))
        steps = good(ask(c, who, "approvals", limit=1, decision="PENDING", **named))["counts"]
        listed = lambda s: good(ask(c, who, "content/items", status=s, **named))["total"]  # noqa: E731,B023
        # waiting: the pieces of the queue that are ready, the content list and both overviews
        pieces = [i for i in q["items"] if i["decision"] == "PENDING" and i["group"] == "content"]
        ready = {i["approval_id"] for i in pieces if i["about"]["status_label"] == "Awaiting approval"}
        assert ready == {p[k]["approval"] for k in ("first", "second", "third")}
        assert len(ready) == count["awaiting_approval"] == home["now"]["waiting"] == listed("awaiting_approval") == 3
        # what else is pending is named: a piece still being made, a draft, and the working steps
        assert [i["approval_id"] for i in pieces if i["approval_id"] not in ready] == [p["making"]["approval"]] and home["now"]["running"] == 1
        assert q["counts"]["pending"] == len(pieces) + q["counts"]["drafts"] == 5 and q["counts"]["drafts"] == 1
        assert over["pending_approvals"] == steps["pending"] == q["counts"]["pending"] + 1 and steps["working_steps"] == 1
        # planned: the calendar, the content list and both overviews
        today = datetime.now(timezone.utc).date()
        cal = good(ask(c, who, "calendar/entries", brand_id=Q1, start=today.isoformat(), end=(today + timedelta(days=6)).isoformat(), **named))["items"]
        planned = [e for e in cal if e["status"] == "SCHEDULE_PREPARED"]
        assert len(planned) == count["scheduled"] == over["scheduled_next_7_days"] == home["now"]["scheduled"] == listed("scheduled") == 1
        assert {e["topic"] for e in cal if e["status"] not in ("CANCELLED", "DISCARDED")} == {"planned", "first"}
        # finished: everything that is neither being made nor withdrawn
        assert home["health"]["ended"] == over["items"] - over["in_production"] - count["cancelled"] == 6
        assert (count["approved"], count["revision_required"], q["counts"]["approved"], q["counts"]["rejected"]) == (1, 1, 2, 1)
        assert over["published_verified"] == count["published"] == 0
        per[who] = (count, home["now"], q["counts"])
        if who == "padmin":
            row = next(x for x in over["clients"] if x["tenant_id"] == T)
            assert (row["awaiting_approval"], row["scheduled"], row["items"], row["pending_approvals"]) == (3, 1, 7, over["pending_approvals"])
    assert per["padmin"] == per["owner"]  # the platform and the client read the same figures


def test_a_decision_is_in_the_overview_with_the_next_read(world):
    """What a person decides is noted for the index in the same transaction: there is no moment in which the overview is behind."""
    c, p = world
    count = lambda: {s["status"]: s["count"] for s in good(ask(c, "owner", "content/overview"))["status_counts"]}  # noqa: E731
    before = count()
    body = {"decision": "reject", "asset_hash": p["second"]["asset"], "content_version": 1, "note": "shorter"}
    good(ask(c, "owner", f"approvals/{p['second']['approval']}/decision", method="POST", body=body))
    after = count()
    assert (after["awaiting_approval"], after["revision_required"]) == (before["awaiting_approval"] - 1, before["revision_required"] + 1)
    assert good(ask(c, "owner", "command-overview"))["now"]["waiting"] == after["awaiting_approval"]
