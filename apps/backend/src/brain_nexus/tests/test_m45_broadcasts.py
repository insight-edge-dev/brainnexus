"""Mission 45 (C053): the preparation of a live broadcast. The application starts none; "prepared" is what another person says about a
complete record, and it stops to hold when something is missing later."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.core.broadcasts import CHECKS
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1

URL = "content/posts/broadcasts"
START = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def empty(c, admin_engine):
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM broadcast_plans"))
        x.execute(text("DELETE FROM content_corrections WHERE brand_id = :b"), {"b": S.A})
        x.execute(text("UPDATE properties SET risk_class = 'STANDARD' WHERE brand_id = :b AND risk_class = 'REGULATED'"), {"b": S.A})
        x.execute(text("UPDATE brands SET settings = settings - 'words' WHERE brand_id = :b"), {"b": S.A})


@pytest.fixture
def video(c, admin_engine):
    """An approved video of the brand."""
    return recording(c, admin_engine)


def recording(c, engine, title="Risk in three steps", **kw):
    p = S.finished(engine, title, pipeline="longform", **kw)
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE approvals SET decision = 'GO', approver_id = 'm45c-approver', approver_kind = 'human', approver_human = true WHERE approval_id = CAST(:a AS uuid)"),
                  {"a": p["approval"]})
    return p


def part(title="Welcome", card="Say hello and what this is about.", **kw):
    return {"title": title, "minutes": 5, "speaker": "Asha", "card": card, "source": None, **kw}


def body(**kw):
    return {"brand_id": S.A, "title": "Ask us about risk", "purpose": "Answer the questions of the month.", "starts_at": START.isoformat(), "place": "Studio, first floor",
            "language": "en", "moderator": "Ravi", "rules": "Answer questions about the topic. Remove advertising and insults.", "notice": None, "replacement": None,
            "segments": [part(), part("The habit", "Write the limit down before you begin.", minutes=10)], **kw}


def make(c, who="maker", code=200, error=None, **kw):
    r = S.call(c, who, URL, body(**kw), code=code, error=error)
    return r["plans"][0] if code == 200 else r


def look(c, plan, key, who="maker", done=True, note="Looked at it today, all fine.", code=200, error=None):
    r = S.call(c, who, f"{URL}/{plan['plan_id']}/check", {"brand_id": S.A, "revision": plan["revision"], "key": key, "done": done, "note": note}, code=code, error=error)
    return r["plans"][0] if code == 200 else r


def all_checks(c, plan):
    for k in CHECKS:
        plan = look(c, plan, k)
    return plan


def decide(c, plan, who="approver", prepared=True, note="Read all cards and the checks.", code=200, error=None, **kw):
    r = S.call(c, who, f"{URL}/{plan['plan_id']}/decision", {"brand_id": S.A, "revision": plan["revision"], "sha256": plan["sha256"], "prepared": prepared, "note": note, **kw},
               code=code, error=error)
    return r["plans"][0] if code == 200 else r


def change(c, plan, who="maker", code=200, error=None, **kw):
    r = S.call(c, who, f"{URL}/{plan['plan_id']}", {**body(**kw), "revision": plan["revision"]}, code=code, error=error)
    return r["plans"][0] if code == 200 else r


def seen(c, who="maker", **params):
    return S.call(c, who, URL, brand_id=S.A, **params)


def test_a_broadcast_is_prepared_by_two_people_and_nothing_starts(c, admin_engine, video):
    plan = make(c, replacement=video["id"])
    assert (plan["state"], plan["minutes"], [x["from_minute"] for x in plan["segments"]]) == ("draft", 15, [0, 5])
    assert plan["replacement"] == {"content_id": video["id"], "title": "Risk in three steps"} and plan["problems"] == []
    assert not any(x["done"] for x in plan["checks"]) and len(plan["checks"]) == len(CHECKS)
    assert decide(c, plan, code=409, error="NOT_PREPARED")["message"] == f"{len(CHECKS)} check(s) before the start are not done."
    look(c, plan, "sound", note="ok", code=422, error="NOTE_REQUIRED")
    plan = all_checks(c, plan)
    for at in (plan["starts_at"], plan["changed_at"], plan["checks"][0]["at"]):  # the page shows no answer with a time in another form
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", at), at
    assert plan["checks"][0]["by"] == "m45c-maker" and plan["checks"][0]["note"].startswith("Looked")
    decide(c, plan, who="maker", code=403, error="FORBIDDEN")
    done = decide(c, plan)
    assert (done["state"], done["holds"], done["note"]) == ("prepared", True, "Read all cards and the checks.")
    decide(c, done, code=409, error="NOTHING_CHANGED")
    assert seen(c)["plans"][0] == {**done, "can_decide": False, "why_not_prepared": None}  # it is still there after a reload
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT count(*) FROM publication_jobs WHERE brand_id = :b"), {"b": S.A}).scalar() == 0
        assert x.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type' = 'content.broadcast_prepared' AND"
                              " event->'envelope'->>'task_id' = :p"), {"t": T1, "p": plan["plan_id"]}).scalar() == 1


def test_who_wrote_a_part_of_it_does_not_call_it_prepared(c, video):
    plan = all_checks(c, make(c, who="boss", replacement=video["id"]))  # an administrator who may also approve
    mine = next(p for p in seen(c, "boss")["plans"])
    assert mine["can_decide"] is False and mine["why_not_prepared"].startswith("You wrote a part of it.")
    decide(c, plan, who="boss", code=403, error="SEPARATION_OF_DUTIES")
    plan = change(c, plan, who="maker", replacement=video["id"], title="Ask us about limits")
    plan = look(c, plan, "words")
    decide(c, plan, who="boss", code=403, error="SEPARATION_OF_DUTIES")  # also after somebody else wrote on
    assert decide(c, plan, who="approver")["holds"]


def test_a_change_opens_the_checks_of_what_changed(c, video):
    plan = decide(c, all_checks(c, make(c, replacement=video["id"])))
    change(c, plan, replacement=video["id"], code=409, error="NOTHING_CHANGED")
    plan = change(c, plan, replacement=video["id"], starts_at=(START + timedelta(days=1)).isoformat())
    assert plan["state"] == "draft" and {x["key"] for x in plan["checks"] if x["done"]} == {"account", "replacement", "words"}
    plan = change(c, plan, starts_at=(START + timedelta(days=1)).isoformat())
    assert {x["key"] for x in plan["checks"] if x["done"]} == {"account", "words"}
    look(c, plan, "replacement", code=409, error="NO_RECORDING")
    plan = look(c, plan, "words", done=False, note=None)
    look(c, plan, "words", done=False, note=None, code=409, error="NOTHING_CHANGED")
    look(c, plan, "weather", code=422, error="VALIDATION_FAILED")


def test_a_check_taken_back_ends_prepared_and_it_can_be_given_back(c, video):
    plan = decide(c, all_checks(c, make(c, replacement=video["id"])))
    assert look(c, plan, "network", done=False, note=None)["state"] == "draft"
    plan = all_checks(c, make(c, replacement=video["id"]))
    back = decide(c, plan, prepared=False, note="Part two is too long.")
    assert (back["state"], back["last_step"], back["note"]) == ("draft", "back", "Part two is too long.")


def test_what_is_missing_is_named_and_can_be_saved(c, admin_engine):
    plan = make(c, moderator="asha", segments=[part(card="The spread was 3 points."), part("Promise", "This brings guaranteed profits."), part("You", "Tell us your salary.")])
    said = " ".join(plan["problems"])
    for x in ("Choose a recording", "The moderator also speaks", "Part 1 has a figure without a source", "The rules refuse this", "something personal"):
        assert x in said
    decide(c, all_but_replacement(c, plan), code=409, error="NOT_PREPARED")
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE brands SET settings = coalesce(settings, '{}') || '{\"words\": [{\"word\": \"salary\", \"use\": \"never\"}]}' WHERE brand_id = :b"), {"b": S.A})
    assert "“salary” is a word this brand never uses." in seen(c)["plans"][0]["problems"]
    assert any("not in Hindi" in x for x in make(c, language="hi")["problems"])
    fixed = make(c, segments=[part(card="The spread was 3 points.", source="Report of the desk, December")])
    assert not any("figure without a source" in x for x in fixed["problems"])


def all_but_replacement(c, plan):
    for k in CHECKS:
        if k != "replacement":
            plan = look(c, plan, k)
    return plan


def test_only_an_approved_and_cleared_video_can_replace_it(c, admin_engine, video):
    waiting = S.finished(admin_engine, "Not approved", pipeline="longform")
    picture = recording(c, admin_engine, "No rights", uses=("whatsapp",))
    foreign = recording(c, admin_engine, "Of the neighbour", brand=S.B2, prop="prop-m45c-n")
    make(c, replacement=waiting["id"], code=409, error="NO_RECORDING")
    make(c, replacement=foreign["id"], code=409, error="NO_RECORDING")
    make(c, replacement=picture["id"], code=409, error="RECORDING_BLOCKED")
    offered = {x["content_id"]: x["blocked"] for x in seen(c)["recordings"]}
    assert offered[video["id"]] is None and offered[picture["id"]] == "Its rights are not cleared for YouTube."
    assert waiting["id"] not in offered and foreign["id"] not in offered


def test_prepared_does_not_hold_when_the_recording_is_corrected_or_the_time_is_over(c, admin_engine, video):
    plan = decide(c, all_checks(c, make(c, replacement=video["id"])))
    S.call(c, "maker", f"content/items/{video['id']}/corrections", {"kind": "wrong_fact", "remedy": "correct", "what_is_wrong": "The second step is wrong.", "what_is_right": "It is the third."})
    now = seen(c)["plans"][0]
    assert (now["state"], now["holds"]) == ("prepared", False) and "replacement recording" in now["problems"][0]
    make(c, starts_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), code=422, error="TIME_NOT_POSSIBLE")
    make(c, starts_at=(datetime.now(timezone.utc) + timedelta(days=500)).isoformat(), code=422, error="TIME_NOT_POSSIBLE")
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE broadcast_plans SET body = body || jsonb_build_object('starts_at', '2026-01-01T10:00:00.000Z') WHERE plan_id = CAST(:p AS uuid)"), {"p": plan["plan_id"]})
    assert "The planned time is over. Set a new one." in seen(c)["plans"][0]["problems"]


def test_a_recording_that_is_held_replaces_nothing(c, db, admin_engine, video):
    """A withdrawn source, face or voice holds the piece: it is not shown to anybody, also not when a broadcast fails."""
    from brain_nexus.memory import revocation

    plan = decide(c, all_checks(c, make(c, replacement=video["id"])))
    assert plan["holds"]
    try:
        with db.scoped(T1, S.A) as x:
            t = revocation.record(x, tenant_id=T1, brand_id=S.A, kind="presenter_consent", subject_id="look-m46", content_sha256=None,
                                  source_event="a test", reason="the person took it back", actor_id="m45c-boss")
            x.execute(text("INSERT INTO derived_artifact_holds (hold_id, tenant_id, brand_id, artifact_kind, artifact_id, tombstone_id, matched_ref, via)"
                           " VALUES (:h, :t, :b, 'approval', :a, CAST(:s AS uuid), 'look-m46', 'propagated')"),
                      {"h": uuid.uuid4(), "t": T1, "b": S.A, "a": video["approval"], "s": t["tombstone_id"]})
        now = seen(c)
        assert next(x["blocked"] for x in now["recordings"] if x["content_id"] == video["id"]).startswith("It is held")
        assert (now["plans"][0]["state"], now["plans"][0]["holds"]) == ("prepared", False) and "cannot be used" in now["plans"][0]["problems"][0]
        make(c, replacement=video["id"], code=409, error="RECORDING_BLOCKED")
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            for table in ("derived_artifact_holds", "revocation_tombstones"):
                x.execute(text(f"DELETE FROM {table} WHERE brand_id = :b"), {"b": S.A})


def test_a_regulated_brand_needs_the_notice_and_the_financial_reviewer(c, admin_engine, video):
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE properties SET risk_class = 'REGULATED' WHERE property_id = :p"), {"p": S.PROP})
    plan = make(c, replacement=video["id"])
    assert any(FINANCE_DISCLAIMER in x for x in plan["problems"])
    plan = all_checks(c, change(c, plan, replacement=video["id"], notice=FINANCE_DISCLAIMER))
    assert plan["problems"] == []
    assert "financial reviewer" in decide(c, plan, who="approver", code=403, error="FORBIDDEN")["message"]
    assert decide(c, plan, who="finance")["holds"]


def test_who_may_not_and_whose_it_is(c, video):
    plan = make(c, replacement=video["id"])
    for who in ("viewer", "bot", "padmin", "approver", "finance"):
        make(c, who=who, code=403, error="FORBIDDEN")
    for who in ("viewer", "bot"):
        look(c, plan, "sound", who=who, code=403, error="FORBIDDEN")
        decide(c, plan, who=who, code=403, error="FORBIDDEN")
    look(c, plan, "sound", who="approver")  # somebody of the team who does not write may do a check
    got = seen(c, "viewer")
    assert got["plans"] and not got["can_change"] and not got["can_check"] and got["why_not"]
    for who, brand in (("neighbour", S.B2), ("stranger", S.OTHER)):
        assert S.call(c, who, URL, brand_id=brand)["plans"] == []
        S.call(c, who, URL, brand_id=S.A, code=404)
        S.call(c, who, f"{URL}/{plan['plan_id']}/withdraw", {"brand_id": brand, "revision": 2, "note": "not mine"}, code=404, error="NOT_FOUND")
        S.call(c, who, f"{URL}/{plan['plan_id']}/check", {"brand_id": brand, "revision": 2, "key": "sound", "done": True, "note": "not mine"}, code=404, error="NOT_FOUND")


def test_an_old_page_changes_nothing_and_a_withdrawn_record_ends(c):
    plan = make(c)
    look(c, plan, "sound")
    look(c, plan, "picture", code=409, error="VERSION_CHANGED")
    now = seen(c)["plans"][0]
    gone = S.call(c, "maker", f"{URL}/{plan['plan_id']}/withdraw", {"brand_id": S.A, "revision": now["revision"], "note": "Moved to the spring."})["plans"][0]
    assert (gone["state"], gone["problems"], gone["can_decide"]) == ("withdrawn", [], False)
    change(c, gone, title="Again", code=409, error="VERSION_CHANGED")
    S.call(c, "maker", f"{URL}/not-an-id/withdraw", {"brand_id": S.A, "revision": 1, "note": "nothing there"}, code=404, error="NOT_FOUND")


def test_the_table_itself_keeps_the_order_and_the_second_person(c, db, video):
    plan = all_checks(c, make(c, replacement=video["id"]))
    row = ("INSERT INTO broadcast_plans (plan_id, revision, tenant_id, brand_id, step, body, body_sha256, checks, note, created_by, created_key) SELECT plan_id,"
           " revision + :n, tenant_id, brand_id, :s, body || CAST(:more AS jsonb), body_sha256, checks, 'made up here', 'x', :k FROM broadcast_plans WHERE plan_id = :p"
           " ORDER BY revision DESC LIMIT 1")
    with db.scoped(T1, S.A) as x:
        writer = x.execute(text("SELECT created_key FROM broadcast_plans WHERE plan_id = CAST(:p AS uuid) AND revision = 1"), {"p": plan["plan_id"]}).scalar()
    for n, step, key, more in ((1, "prepared", writer, "{}"), (2, "prepared", "user:other", "{}"), (1, "prepared", "user:other", '{"title": "Other"}'), (0, "check", "user:other", "{}")):
        with pytest.raises(DBAPIError), db.scoped(T1, S.A) as x:
            x.execute(text(row), {"n": n, "s": step, "k": key, "more": more, "p": uuid.UUID(plan["plan_id"])})
    for sql in ("UPDATE broadcast_plans SET note = 'changed'", "DELETE FROM broadcast_plans"):
        with pytest.raises(DBAPIError), db.scoped(T1, S.A) as x:
            x.execute(text(sql))
    with db.scoped(T1, S.B2) as x:
        assert x.execute(text("SELECT count(*) FROM broadcast_plans")).scalar() == 0
    assert decide(c, plan)["holds"]
