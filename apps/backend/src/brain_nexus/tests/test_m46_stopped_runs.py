"""Mission 46: a piece whose automation run was held, failed or cancelled while its production run still stood open is not "in the
making". It says why it stopped and what a person can do, and the content list, both overviews, the calendar and the approvals count it
the same way. The first part is pure; the second uses a throwaway database, and nothing is sent anywhere."""

from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_b9c import STAGES
from brain_nexus.app import create_app
from brain_nexus.core import content_index
from brain_nexus.core.content_items import Facts, derive, ended_early
from brain_nexus.core.content_lifecycle import phases
from brain_nexus.core.plain_reasons import plain
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m45_content_support as S
from brain_nexus.workflows.automation.store import EXPLAIN


def facts(done: int = 13, **over) -> Facts:
    """A production run that stands open after ``done`` finished steps; its approval was asked for while it was being made."""
    return Facts(**{"has_run": True, "run_status": "RUNNING", "exec_status": "RUNNING", "approval": "PENDING",
                    "stages": tuple((i, k, "PASS" if i <= done else "PENDING", "") for i, k, _ in STAGES), **over})


def where(f: Facts) -> tuple[dict, dict[str, dict]]:
    stages = [{"index": i, "key": k, "name": k, "status": s, "reason": r, "started_at": None, "finished_at": None} for i, k, s, r in f.stages]
    v = phases(f, stages, requested_at=None, requested_by=None)
    return v, {p["key"]: p for p in v["phases"]}


# ---- the rule -------------------------------------------------------------------------------------------------------------
def test_held_because_the_client_was_suspended():
    f = facts(automation_status="held", automation_error="CLIENT_SUSPENDED")
    status, stored, action = derive(f)
    assert status == "held" and stored == f"CLIENT_SUSPENDED: {EXPLAIN['CLIENT_SUSPENDED']}"  # the record keeps its own words
    assert plain(status, stored, action) == ("The client was suspended, so the work on this piece stopped.",
                                             "when the client is active again, a person tries the automation run again or asks for a new version")
    v, p = where(f)
    assert (v["current"], v["stopped"], p["generating"]["state"], p["rendering"]["state"]) == ("rendering", "held", "done", "held")
    # its approval was asked for early: it is no open decision of a piece that nobody finished
    assert p["awaiting_approval"]["state"] == "not_started" and p["awaiting_approval"]["note"] == "not reached: the piece stopped at Rendering"


@pytest.mark.parametrize("done", [0, 1, 4, 9, 13, 14, 15])
@pytest.mark.parametrize("ended", ["held", "failed", "cancelled"])
def test_a_run_that_ended_is_never_in_the_making(done, ended):
    for approval in ("PENDING", None):
        f = facts(done, automation_status=ended, automation_error="EXECUTION_ERROR", approval=approval)
        assert ended_early(f) and derive(f)[0] == ended
        v, p = where(f)
        assert v["stopped"] == ended and p[v["current"]]["state"] == ended and "current" not in {x["state"] for x in p.values()}


@pytest.mark.parametrize("code", [None, "FAILED", "SOME_NEW_CODE", *sorted(EXPLAIN)])
def test_every_reason_is_said_in_words_with_a_step(code):
    for ended in ("held", "failed"):
        status, stored, action = derive(facts(automation_status=ended, automation_error=code))
        said, nxt = plain(status, stored, action)
        assert status == ended and len(said) > 12 and not re.search(r"\b[A-Z]{3,}_[A-Z_]+\b|\bFAILED\b", said), said
        assert nxt and "resolves the hold" not in nxt and "regenerate" not in nxt


@pytest.mark.parametrize("auto", ["running", "queued", "awaiting_approval", "succeeded", None])
def test_a_run_that_goes_on_stays_in_the_making(auto):
    """Also one that was held and is running again: its automation run says ``running``, and nothing remembers the stop."""
    f = facts(automation_status=auto)
    assert not ended_early(f) and derive(f)[0] == "rendering"
    v, p = where(f)
    assert (v["current"], v["stopped"], p["rendering"]["state"], p["awaiting_approval"]["state"]) == ("rendering", None, "current", "not_started")


def test_a_finished_piece_keeps_its_own_state():
    """The run ended after the piece was finished: the piece is what its approval and its own steps say."""
    ready = {"done": 15, "run_status": "AWAITING_APPROVAL"}
    for ended in ("held", "failed"):
        assert derive(facts(**ready, automation_status=ended))[0] == "awaiting_approval"
        assert derive(facts(**ready, automation_status=ended, approval="GO"))[0] == "approved"
        assert derive(facts(**ready, automation_status=ended, approval="REJECTED"))[0] == "revision_required"
    s = facts(6, automation_status="held", exec_status="HELD", run_status="COMPLETED_WITH_HOLDS", approval=None)
    assert not ended_early(s) and derive(s)[0] == "held"
    assert derive(facts(automation_status="held", taken_over="Asha"))[2] == "the person who has the piece hands it back"


# ---- the same everywhere ---------------------------------------------------------------------------------------------------
T, B = "tenant-m46-stopped", "brand-m46-stopped"
WHO = {"owner": (["tenant_admin", "sandbox_approver"], None), "editor": (["brand_editor", "publisher"], B)}
TOK = {k: secrets.token_urlsafe(32) for k in WHO}


def ask(c, who: str, path: str, *, method: str = "GET", body: dict | None = None, code: int = 200, **params) -> dict:
    r = c.request(method, f"/sandbox/v1/{path}", params=params, json=body,
                  headers={"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == code, r.text[:900]
    return r.json()


def put(engine, piece: dict, status: str, error: str | None = None) -> None:
    with engine.begin() as c:
        c.execute(text("UPDATE automation_runs SET status=:s, error_code=:e, finished_at = CASE WHEN :s = 'running' THEN NULL ELSE now() END"
                       " WHERE run_id=:r"), {"s": status, "e": error, "r": piece["auto"]})


@pytest.fixture(scope="module")
def world(db, settings, admin_engine, tmp_path_factory):
    """Five pieces of automations. One waits for its approval; four stood at the rendering when their automation run was held, failed,
    cancelled, or is still running. Each has a pending approval and an entry in the calendar."""
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp("m46s")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Stopped')"), {"t": T})
    inprocess.seed_brand(settings, db, tenant_id=T, brand_id=B, property_id=f"prop-{B}")
    auto, day = uuid.uuid4(), datetime.now(timezone.utc) + timedelta(days=2)
    out = {}
    states = {"ready": ("awaiting_approval", None), "held": ("held", "CLIENT_SUSPENDED"), "failed": ("failed", "EXECUTION_ERROR"),
              "cancelled": ("cancelled", "CANCELLED_BY_USER"), "running": ("running", None)}
    for n, (k, (status, error)) in enumerate(states.items()):
        piece = S.finished(admin_engine, f"Subject {k}", brand=B, tenant=T, prop=None)
        run, entry = uuid.uuid4(), uuid.uuid4()
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            if not n:
                c.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status, created_by) VALUES"
                               " (:a, :t, :b, 'M46 daily', 'whatsapp-daily-tip', 'active', 'm46')"), {"a": auto, "t": T, "b": B})
            c.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger, idempotency_key,"
                           " status, error_code, attempt, detail, created_by) VALUES (:r, :t, :b, :a, 1, 'manual', :k, :s, :e, 1, '{}', 'm46')"),
                      {"r": run, "t": T, "b": B, "a": auto, "k": f"m46-stopped-{run}", "s": status, "e": error})
            c.execute(text("INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, channel_id, platform, planned_date, slot_local, timezone,"
                           " topic, topic_key, category, format, priority, status, source, created_by, approval_id) VALUES (:e, :t, :b, :ch, 'youtube', :d,"
                           " :s, 'UTC', :x, :x, 'general', 'short_video', 3, 'AWAITING_APPROVAL', 'manual', 'm46', :a)"),
                      {"e": entry, "t": T, "b": B, "ch": f"{B}-youtube-1", "d": day.date(), "s": f"{8 + 2 * n:02d}:00", "x": f"Subject {k}",
                       "a": piece["approval"]})
            r = c.execute(text("SELECT result FROM brain_executions WHERE execution_id=:e"), {"e": piece["run"]}).scalar_one()
            r["state"]["entry"] = {"entry_id": str(entry)}
            if k != "ready":
                r["stages"] = [{**s, "status": "PASS" if s["index"] < 14 else "PENDING"} for s in r["stages"]]
                r.update(run_status="RUNNING", waiting_for=None)
            c.execute(text("UPDATE brain_executions SET result=CAST(:r AS jsonb), idempotency_key=:k WHERE execution_id=:e"),
                      {"r": json.dumps(r), "k": f"production-b9c:automation:{run}", "e": piece["run"]})
        put(admin_engine, {"auto": run}, status, error)  # outside replica mode: the trigger notes the change for the index
        out[k] = {**piece, "auto": run, "entry": str(entry), "item": f"ar-{run}"}
    table = {TOK[k]: {"actor_id": f"m46-{k}", "roles": r, "tenant_id": T, "brand_id": b, "property_id": None, "human": True}
             for k, (r, b) in WHO.items()}
    with TestClient(create_app(settings=settings, db=db, authn=S.Accounts(table))) as client:
        yield client, out
    mp.undo()
    S.wipe(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("content_calendar_entries", "automation_runs", "automations", "approvals", "brain_executions", "content_index", "content_index_dirty"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id = :t"), {"t": T})


def same_everywhere(c, p, *, making: set[str], stopped: dict[str, str]) -> None:
    """Every page of the client counts these pieces alike; one more waits for its approval."""
    items = {i["content_id"]: i for i in ask(c, "owner", "content/items", limit=50)["items"]}
    assert {k: items[p[k]["item"]]["status"] for k in p} == {"ready": "awaiting_approval", **dict.fromkeys(making, "rendering"), **stopped}
    over, home = ask(c, "owner", "content/overview"), ask(c, "owner", "command-overview")
    count = {s["status"]: s["count"] for s in over["status_counts"]}
    stuck = sum(1 for s in stopped.values() if s != "cancelled")
    assert over["in_production"] == home["now"]["running"] + home["now"]["silent"] == count["rendering"] == len(making)
    assert home["now"]["stuck"] == count["held"] + count["failed"] == stuck and count["cancelled"] == len(stopped) - stuck
    assert home["now"]["waiting"] == count["awaiting_approval"] == 1
    # the approvals: every request is still open, and the ones of stopped pieces are named
    q = ask(c, "owner", "approvals", decision="PENDING", limit=50)
    label = {i["approval_id"]: i["about"]["status_label"] for i in q["items"]}
    assert {k: label[p[k]["approval"]] for k in p} == {"ready": "Awaiting approval", **dict.fromkeys(making, "Rendering"),
                                                       **{k: s.capitalize() for k, s in stopped.items()}}
    assert (q["counts"]["pending"], q["counts"]["stopped"]) == (5, len(stopped))
    # the calendar: the entry says that its piece stopped, with the words of the content list
    today = datetime.now(timezone.utc).date()
    cal = {e["entry_id"]: e for e in ask(c, "owner", "calendar/entries", brand_id=B, start=today.isoformat(),
                                         end=(today + timedelta(days=6)).isoformat())["items"]}
    for k in p:
        said, it = cal[p[k]["entry"]]["stopped"], items[p[k]["item"]]
        assert said == ({"content_id": it["content_id"], "status": it["status"], "label": it["status_label"], "reason": it["reason_text"],
                         "next_step": it["next_step"]} if k in stopped else None)


STOPPED = {"held": "held", "failed": "failed", "cancelled": "cancelled"}


def test_every_page_counts_a_stopped_piece_the_same_way(world):
    c, p = world
    same_everywhere(c, p, making={"running"}, stopped=STOPPED)


def test_a_stopped_piece_says_what_a_person_can_do_and_cannot_be_approved(world):
    c, p = world
    d = ask(c, "owner", f"content/items/{p['held']['item']}")
    assert d["reason_text"] == "The client was suspended, so the work on this piece stopped." and d["may_decide"] is False
    a = d["actions"]
    assert a["approve"]["allowed"] is False and "nothing to approve" in a["approve"]["reason"]
    assert a["reject"]["allowed"] is True and a["retry_automation"]["allowed"] is True  # what a person can do now
    assert ask(c, "editor", f"content/items/{p['held']['item']}")["actions"]["regenerate"]["allowed"] is True
    body = {"decision": "approve", "asset_hash": p["held"]["asset"], "content_version": 1, "note": None}
    r = ask(c, "owner", f"approvals/{p['held']['approval']}/decision", method="POST", body=body, code=409)
    assert r["error_code"] == "CONTENT_NOT_FINISHED" and "still being made" not in r["message"]


def test_a_run_that_goes_on_again_is_in_the_making_again(world, admin_engine):
    c, p = world
    try:
        put(admin_engine, p["held"], "running")
        same_everywhere(c, p, making={"running", "held"}, stopped={k: v for k, v in STOPPED.items() if k != "held"})
    finally:
        put(admin_engine, p["held"], "held", "CLIENT_SUSPENDED")
    same_everywhere(c, p, making={"running"}, stopped=STOPPED)


def test_reading_the_approvals_counts_from_the_records_and_leaves_the_index_alone(world, admin_engine):
    """A production run looks for its approval in this list. That must not build the index of its client on the way."""
    c, p = world
    ask(c, "owner", "content/overview")  # up to date from here on

    def index() -> list[str]:
        with admin_engine.connect() as x:
            return list(x.execute(text("SELECT to_jsonb(i)::text FROM content_index i WHERE tenant_id=:t UNION ALL"
                                       " SELECT to_jsonb(d)::text FROM content_index_dirty d WHERE tenant_id=:t ORDER BY 1"), {"t": T}).scalars())

    try:
        put(admin_engine, p["running"], "failed", "EXECUTION_ERROR")
        before = index()
        for who in ("owner", "editor"):
            assert ask(c, who, "approvals", limit=50)["counts"]["stopped"] == len(STOPPED) + 1  # at once, before any list of pieces is read
        assert index() == before
    finally:
        put(admin_engine, p["running"], "running")
    assert ask(c, "owner", "approvals", limit=50)["counts"]["stopped"] == len(STOPPED)


def test_a_row_written_before_this_rule_is_put_right_without_a_change_of_its_records(world, admin_engine, monkeypatch):
    """The index keeps what it was told until a record changes. A piece that stopped earlier does not change any more, so the first look
    of a new process compares such rows once."""
    c, p = world
    same_everywhere(c, p, making={"running"}, stopped=STOPPED)
    with admin_engine.begin() as x:
        x.execute(text("UPDATE content_index SET status='rendering', phase='rendering' WHERE tenant_id=:t AND content_id=:c"),
                  {"t": T, "c": p["held"]["item"]})
        before = x.execute(text("SELECT to_jsonb(a)::text FROM automation_runs a WHERE tenant_id=:t ORDER BY run_id"), {"t": T}).scalars().all()
    monkeypatch.setattr(content_index, "_LOOKED", set())
    same_everywhere(c, p, making={"running"}, stopped=STOPPED)
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT to_jsonb(a)::text FROM automation_runs a WHERE tenant_id=:t ORDER BY run_id"), {"t": T}).scalars().all() == before
