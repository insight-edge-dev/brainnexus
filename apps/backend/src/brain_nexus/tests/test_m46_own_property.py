"""Mission 46: somebody whose access is limited to one property changes only what belongs to it. A publication or an entry of the calendar
that belongs to no property is for people of the whole brand, and so is what is set for the brand as a whole. API over a throwaway DB;
everything is synthetic."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess

A = "m46pw"
ONE = f"{A}-one"
MAIN, S = f"{ONE}-main", "/sandbox/v1"
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "whole", "page")}
TABLE = {
    TOK["padmin"]: {"actor_id": "m46pw-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
    TOK["admin"]: {"actor_id": "m46pw-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["whole"]: {"actor_id": "m46pw-whole", "roles": ["publisher", "brand_editor"], "tenant_id": A, "brand_id": ONE, "human": True},
    TOK["page"]: {"actor_id": "m46pw-page", "roles": ["publisher", "brand_editor"], "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True}}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46pw-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def said(r) -> tuple[int, str | None]:
    return r.status_code, r.json().get("error_code")


NOT_THEIRS = (403, "SCOPE_DENIED")
WHOLE = "This belongs to the whole brand; somebody with access to the whole brand changes it."


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        cr = ok(client.post(f"{S}/platform/clients", headers=H("padmin"), json={
            "tenant_id": A, "display_name": f"{A} (synthetic)", "max_brands": 4, "max_accounts": 200, "max_automations": 200, "brands": [{"brand_id": ONE, "name": ONE}]}), 201)
        ok(client.post(f"{S}/platform/clients/{A}/status", headers=H("padmin"),
                       json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        yield client


@pytest.fixture(scope="module")
def second(c):
    return ok(c.post(f"{S}/clients/{A}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Second page", "kind": "branded"}), 201)["property_id"]


def account(c, prop: str | None, platform="youtube") -> str:
    return ok(c.post(f"{S}/accounts", headers=H("admin"), json={"brand_id": ONE, "platform": platform, "handle": f"@{uuid.uuid4().hex[:8]}",
                                                               "display_name": "A channel", "property_id": prop}), 201)["account_id"]


# ---- publications ------------------------------------------------------------------------------------------------
@pytest.fixture
def job(c, admin_engine):
    made = []

    def make(prop: str | None, state="PENDING") -> str:
        j = uuid.uuid4()
        sha = hashlib.sha256(j.bytes).hexdigest()
        with admin_engine.begin() as x:
            x.execute(text("INSERT INTO publication_jobs (job_id, tenant_id, brand_id, property_id, platform, account_id, idempotency_key, billable_key,"
                           " request_sha256, asset_sha256, content_version, format, content, state, automated, created_by) VALUES (:j, :t, :b, :p,"
                           " 'youtube', :a, :k, :s, :s, :s, 1, 'short_video', '{}', :st, false, 'test')"),
                      {"j": j, "t": A, "b": ONE, "p": prop, "a": account(c, prop), "k": f"m46pw-{j}", "s": sha, "st": state})
        made.append(str(j))
        return str(j)

    yield make
    with admin_engine.begin() as x:  # nothing of it waits for a worker
        x.execute(text("UPDATE publication_jobs SET state='CANCELLED' WHERE job_id::text = ANY(:j) AND state NOT IN ('CANCELLED')"), {"j": made})


def steps(c, j: str, who: str) -> dict[str, tuple[int, str | None]]:
    at, why = f"{S}/publishing/jobs/{j}", {"reason": "synthetic test"}
    later = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    calls = {"history": lambda: c.get(f"{at}/history", headers=H(who)), "read": lambda: c.get(at, headers=H(who)),
             "move": lambda: c.post(f"{at}/reschedule", headers=H(who), json={"not_before": later}),
             "unknown": lambda: c.post(f"{at}/hold", headers=H(who), json=why),
             "settle": lambda: c.post(f"{at}/resolve", headers=H(who), json={"published": False, **why}),
             "check": lambda: c.post(f"{at}/reconcile", headers=H(who)),
             "start": lambda: c.post(f"{at}/start", headers=H(who)), "send": lambda: c.post(f"{at}/execute", headers=H(who)),
             "cancel": lambda: c.post(f"{at}/cancel", headers=H(who), json=why)}
    return {k: said(f()) for k, f in calls.items()}


def test_no_step_on_a_publication_of_another_property_or_of_none(c, second, job, admin_engine):
    for prop in (second, None):
        j = job(prop)
        assert set(steps(c, j, "page").values()) == {NOT_THEIRS}, prop
        with admin_engine.connect() as x:
            assert x.execute(text("SELECT state, not_before FROM publication_jobs WHERE job_id=CAST(:j AS uuid)"), {"j": j}).one() == ("PENDING", None)
        assert ok(c.post(f"{S}/publishing/jobs/{j}/cancel", headers=H("whole"), json={"reason": "synthetic test"}))["state"] == "CANCELLED"
    j = job(MAIN)
    assert NOT_THEIRS not in steps(c, j, "page").values()


def test_the_list_of_publications_shows_those_of_the_own_property(c, second, job):
    mine, theirs, nobodys = job(MAIN), job(second), job(None)

    def seen(who: str) -> set[str]:
        return {x["job_id"] for x in ok(c.get(f"{S}/publishing/jobs", headers=H(who), params={"limit": 500}))["items"]} & {mine, theirs, nobodys}

    assert seen("page") == {mine}
    assert seen("whole") == {mine, theirs, nobodys}


def test_nothing_is_planned_through_an_account_of_another_property_or_of_none(c, second):
    def plan(prop: str | None) -> tuple[int, str | None]:
        return said(c.post(f"{S}/publishing/jobs", headers=H("page"), json={"account_id": account(c, prop), "asset_sha256": "a" * 64, "format": "short_video",
                                                                           "content": {"title": "A synthetic title"}}))

    assert plan(second) == NOT_THEIRS and plan(None) == NOT_THEIRS
    assert plan(MAIN) != NOT_THEIRS


# ---- the calendar --------------------------------------------------------------------------------------------------
WA = f"{ONE}-whatsapp-1"
SLOTS = (f"{h:02d}:{m:02d}" for h in range(6, 22) for m in (0, 30))


def entry(c, who: str, **kw):
    return c.post(f"{S}/calendar/entries", headers=H(who), json={
        "brand_id": ONE, "channel_id": WA, "planned_date": (datetime.now(timezone.utc) + timedelta(days=9)).date().isoformat(), "slot_local": next(SLOTS),
        "topic": f"How a synthetic notebook helps {uuid.uuid4().hex[:8]}", "category": "education", **kw})


def of_entry(c, admin_engine, e: dict, who: str) -> dict[str, tuple[int, str | None]]:
    """Every step a person can take with an entry and its prepared schedule."""
    at, why, i = f"{S}/calendar/entries/{e['entry_id']}", {"reason": "synthetic test"}, uuid.uuid4()
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO schedule_intents (intent_id, tenant_id, brand_id, entry_id, channel_id, platform, approval_id, asset_sha256, scheduled_at,"
                       " timezone, local_time, idempotency_key, state, retry_plan, preflight, created_by) VALUES (:i, :t, :b, :e, :c, 'whatsapp', :i, :h,"
                       " now() + make_interval(secs => :n), 'UTC', '10:00', :k, 'PREPARED', '{}', '{}', 'test')"),
                  {"i": i, "t": A, "b": ONE, "e": uuid.UUID(e["entry_id"]), "c": WA, "h": "b" * 64, "n": 86400 + secrets.randbelow(10**7), "k": str(i)})
    return {"stop the schedule": said(c.post(f"{S}/calendar/schedules/{i}/cancel", headers=H(who), json=why)),
            "schedule": said(c.post(f"{at}/schedule", headers=H(who))),
            "move": said(c.post(f"{at}/reschedule", headers=H(who), json={"planned_date": e["planned_date"], "slot_local": next(SLOTS), "timezone": e["timezone"],
                                                                          "expected_version": e["version"]})),
            "write": said(c.post(f"{at}/generate", headers=H(who))), "cancel": said(c.post(f"{at}/cancel", headers=H(who), json=why))}


def test_no_step_on_an_entry_of_another_property_or_of_none(c, second, admin_engine):
    for prop in (second, None):
        e = ok(entry(c, "whole", property_id=prop), 201)
        assert set(of_entry(c, admin_engine, e, "page").values()) == {NOT_THEIRS}, prop
        now = ok(c.get(f"{S}/calendar/entries/{e['entry_id']}", headers=H("whole")))["entry"]
        assert (now["status"], now["version"]) == (e["status"], e["version"])
    assert NOT_THEIRS not in of_entry(c, admin_engine, ok(entry(c, "page", property_id=MAIN), 201), "page").values()


def test_a_new_entry_belongs_to_the_own_property(c, second):
    assert said(entry(c, "page", property_id=second)) == NOT_THEIRS
    assert ok(entry(c, "page"), 201)["property_id"] == MAIN  # it can only be this one
    assert ok(entry(c, "whole"), 201)["property_id"] is None  # nothing is chosen for somebody of the whole brand


def test_a_plan_is_made_for_the_own_property(c, second, admin_engine):
    def plan(**kw):
        return c.post(f"{S}/calendar/plan", headers=H("page"), json={"brand_id": ONE, "start_date": (datetime.now(timezone.utc) + timedelta(days=20)).date().isoformat(), **kw})

    assert said(plan(property_id=second)) == NOT_THEIRS
    made = ok(plan(), 202)
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT property_id FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"), {"e": made["execution_id"]}).scalar() == MAIN


def test_the_posting_times_of_a_channel_belong_to_the_whole_brand(c):
    def times(who: str):
        return c.put(f"{S}/calendar/config/{WA}", headers=H(who), params={"brand_id": ONE}, json={"timezone": "Asia/Kolkata", "posts_per_week": 5, "slots": ["09:00"]})

    r = times("page")
    assert said(r) == NOT_THEIRS and r.json()["message"] == WHOLE
    assert ok(c.get(f"{S}/calendar/config", headers=H("page")))["items"]  # they keep reading them
    assert ok(times("whole"))["posts_per_week"] == 5


# ---- the settings of a planning channel -------------------------------------------------------------------------------
def test_a_planning_channel_is_set_up_and_used_only_for_the_own_property(c, second):
    def setup(ch: str, who: str, prop: str | None, version: int):
        return c.put(f"{S}/platforms/channels/{ch}/config", headers=H(who), json={"brand_id": ONE, "expected_version": version, "display_name": "A channel",
                                                                                  "timezone": "UTC", "property_id": prop})

    def used(ch: str) -> set[tuple[int, str | None]]:
        text_ = {"text": "A synthetic update", "media_type": "none"}
        return {said(c.post(f"{S}/platforms/channels/{ch}/oauth/start", headers=H("page"), json={"brand_id": ONE})),
                said(c.post(f"{S}/platforms/work-orders", headers=H("page"), json={"brand_id": ONE, "channel_id": ch, "asset_sha256": "c" * 64, "content": text_}))}

    theirs, nobodys, mine = (f"{ONE}-youtube-{n}" for n in (1, 2, 3))
    ok(setup(theirs, "whole", second, 0))
    ok(setup(nobodys, "whole", None, 0))
    ok(setup(mine, "whole", MAIN, 0))
    for ch in (theirs, nobodys):
        assert said(setup(ch, "page", MAIN, 1)) == NOT_THEIRS and used(ch) == {NOT_THEIRS}
    assert said(setup(mine, "page", second, 1)) == NOT_THEIRS and said(setup(mine, "page", None, 1)) == NOT_THEIRS
    assert ok(setup(mine, "page", MAIN, 1))["version"] == 2 and NOT_THEIRS not in used(mine)


# ---- broadcasts --------------------------------------------------------------------------------------------------------
def test_a_broadcast_belongs_to_the_whole_brand(c):
    at = f"{S}/content/posts/broadcasts"
    words = {"brand_id": ONE, "title": "Ask us about notebooks", "purpose": "Answer the questions of the month.",
             "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(), "place": "Studio, first floor", "language": "en", "moderator": "Ravi",
             "rules": "Answer questions about the topic. Remove advertising and insults.", "notice": None, "replacement": None,
             "segments": [{"title": "Welcome", "minutes": 5, "speaker": "Asha", "card": "Say hello and what this is about.", "source": None}]}
    r = c.post(at, headers=H("page"), json=words)
    assert r.status_code == 403 and r.json()["message"] == WHOLE
    made = ok(c.post(at, headers=H("whole"), json=words))["plans"][0]
    mine = ok(c.get(at, headers=H("page"), params={"brand_id": ONE}))
    assert (mine["can_change"], mine["can_check"], mine["why_not"]) == (False, False, WHOLE) and len(mine["plans"]) == 1
    p = f"{at}/{made['plan_id']}"
    for r in (c.post(p, headers=H("page"), json={**words, "title": "Another title", "revision": made["revision"]}),
              c.post(f"{p}/check", headers=H("page"), json={"brand_id": ONE, "revision": made["revision"], "key": "moderation", "done": True, "note": "Looked at it."}),
              c.post(f"{p}/withdraw", headers=H("page"), json={"brand_id": ONE, "revision": made["revision"], "note": "Not needed any more."})):
        assert r.status_code == 403 and r.json()["message"] == WHOLE, r.text[:300]


# ---- automations --------------------------------------------------------------------------------------------------------
def automation(c, who: str, *accounts: str):
    return c.post(f"{S}/automations", headers=H(who), json={"brand_id": ONE, "name": "Daily education", "template_id": "whatsapp_educational",
                                                           "settings": {"account_ids": list(accounts)}})


def of_automation(c, a: dict, who: str) -> dict[str, tuple[int, str | None]]:
    at, when = f"{S}/automations/{a['automation_id']}", {"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "UTC"}
    sid = ok(c.post(f"{at}/schedules", headers=H("whole"), json=when), 201)["schedule_id"]
    defn = ok(c.get(at, headers=H("whole")))["latest_definition"]
    return {"check": said(c.post(f"{at}/versions/1/validate", headers=H(who))), "run": said(c.post(f"{at}/runs", headers=H(who), json={"trigger": "test"})),
            "schedule": said(c.post(f"{at}/schedules", headers=H(who), json=when)),
            "other times": said(c.patch(f"{S}/automations/schedules/{sid}", headers=H(who), json={"expected_version": 1, "spec": {"times": ["10:00"]}})),
            "stop the schedule": said(c.post(f"{S}/automations/schedules/{sid}/status", headers=H(who), json={"status": "paused", "expected_version": 1})),
            "copy": said(c.post(f"{at}/clone", headers=H(who), json={"name": "A copy"})),
            "change": said(c.post(f"{at}/versions", headers=H(who), json={"expected_latest_version": 1, "definition": defn})),
            "archive": said(c.post(f"{at}/status", headers=H(who), json={"status": "archived", "expected_version": 0}))}


def test_an_automation_only_when_every_account_it_names_is_of_the_own_property(c, second):
    mine, theirs, nobodys = (account(c, p, "whatsapp") for p in (MAIN, second, None))
    for named in ((theirs,), (nobodys,), (mine, theirs), ()):
        assert said(automation(c, "page", *named)) == NOT_THEIRS, named
        a = ok(automation(c, "whole", *named), 201)
        done = of_automation(c, a, "page")
        assert set(done.values()) == {NOT_THEIRS}, (named, done)
        seen = {w: ok(c.get(f"{S}/automations/{a['automation_id']}", headers=H(w))) for w in ("page", "whole")}
        said_first = {w: x["not_yours"] for w, x in seen.items()}
        assert seen["page"]["names_accounts"] is bool(named) and all(x["not_yours"] for x in seen["page"]["schedules"])
        assert (said_first["page"] == WHOLE) is (not named) and said_first["page"] and said_first["whole"] is None
    done = of_automation(c, ok(automation(c, "page", mine), 201), "page")
    assert NOT_THEIRS not in done.values(), done


def test_an_automation_of_the_own_property_is_not_taken_to_another_account(c, second):
    a = ok(automation(c, "page", account(c, MAIN, "whatsapp")), 201)
    at = f"{S}/automations/{a['automation_id']}"
    r = c.post(f"{at}/schedules", headers=H("page"), json={"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "UTC", "account_id": account(c, second, "whatsapp")})
    assert said(r) == NOT_THEIRS


def test_the_schedule_of_an_automation_of_the_brand_for_an_own_account(c):
    """The automation names no account, its schedule does: that schedule is theirs, the automation stays with the whole brand."""
    a = ok(automation(c, "whole"), 201)
    at = f"{S}/automations/{a['automation_id']}"
    s = ok(c.post(f"{at}/schedules", headers=H("page"), json={"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "UTC", "account_id": account(c, MAIN, "whatsapp")}), 201)
    theirs = ok(c.post(f"{at}/schedules", headers=H("whole"), json={"kind": "daily", "spec": {"times": ["11:00"]}, "timezone": "UTC"}), 201)
    seen = ok(c.get(at, headers=H("page")))
    assert {x["schedule_id"]: x["not_yours"] for x in seen["schedules"]} == {s["schedule_id"]: None, theirs["schedule_id"]: WHOLE}
    assert not seen["names_accounts"] and seen["not_yours"] == WHOLE
    assert ok(c.post(f"{S}/automations/schedules/{s['schedule_id']}/status", headers=H("page"), json={"status": "paused", "expected_version": s["version"]}))["status"] == "paused"


def test_a_run_says_whose_it_is_and_only_an_own_one_is_taken_over(c, admin_engine):
    a = ok(automation(c, "whole"), 201)["automation_id"]
    ids = {}
    with admin_engine.begin() as conn:
        for key, acc in (("own", account(c, MAIN, "whatsapp")), ("brand", None)):
            ids[key] = str(uuid.uuid4())
            conn.execute(text("INSERT INTO automation_runs (run_id, automation_id, automation_version, tenant_id, brand_id, account_id, trigger, status,"
                              " idempotency_key, created_by) VALUES (:r, :a, 1, :t, :b, :acc, 'manual', 'queued', :k, 'fixture')"),
                         {"r": ids[key], "a": a, "t": A, "b": ONE, "acc": acc, "k": f"m46-{ids[key]}"})
    listed = {r["run_id"]: r["not_yours"] for r in ok(c.get(f"{S}/automations/runs", headers=H("page"), params={"automation_id": a}))["items"]}
    assert listed == {ids["own"]: None, ids["brand"]: WHOLE}
    assert ok(c.get(f"{S}/automations/runs/{ids['brand']}", headers=H("page")))["run"]["not_yours"] == WHOLE
    take = {k: c.post(f"{S}/automations/runs/{i}/take-over", headers=H("page"), json={"reason": "I write this one"}) for k, i in ids.items()}
    assert said(take["brand"]) == NOT_THEIRS and ok(take["own"])["status"] == "held"


# ---- pieces, work and requests --------------------------------------------------------------------------------------
def on_a_piece(c, cid: str, who: str) -> dict[str, tuple[int, str | None]]:
    """Everything that changes one piece, and handing it to a person."""
    p, i, why = f"{S}/work/pieces/{cid}", f"{S}/content/items/{cid}", "a synthetic reason"
    calls = {"take": (f"{p}/take", {"expected_version": 1, "reason": why}),
             "edit": (f"{p}/edit", {"fence": 1, "expected_version": 1, "title": "A calmer title", "text": "Write the plan down first.", "call_to_action": "", "note": None}),
             "evidence": (f"{p}/evidence", {"fence": 1, "source": "A yearly report", "url": None, "note": None}),
             "pass on": (f"{p}/reassign", {"fence": 1, "to": "m46pw-whole", "reason": why}),
             "hand back": (f"{p}/hand-back", {"fence": 1, "outcome": "go_on", "note": why}),
             "archive": (f"{i}/archive", {"expected_version": 1}), "restore": (f"{i}/restore", {"expected_version": 1}),
             "a new version": (f"{i}/regenerate", {"expected_version": 1}), "a new version for money": (f"{i}/regenerate/offer", {"expected_version": 1}),
             "give the work": (f"{S}/work/assignments", {"kind": "hold", "ref": cid, "assignee": "m46pw-whole", "replaces": None})}
    return {k: said(c.post(path, headers=H(who), json=body)) for k, (path, body) in calls.items()}


def test_a_piece_without_a_run_yet_belongs_to_the_property_of_its_account(c, second, admin_engine):
    a, ids = ok(automation(c, "whole"), 201)["automation_id"], {}
    with admin_engine.begin() as conn:
        for key, acc in (("own", account(c, MAIN, "whatsapp")), ("second", account(c, second, "whatsapp")), ("brand", None)):
            ids[key] = str(uuid.uuid4())
            conn.execute(text("INSERT INTO automation_runs (run_id, automation_id, automation_version, tenant_id, brand_id, account_id, trigger, status,"
                              " idempotency_key, created_by) VALUES (:r, :a, 1, :t, :b, :acc, 'manual', 'queued', :k, 'fixture')"),
                         {"r": ids[key], "a": a, "t": A, "b": ONE, "acc": acc, "k": f"m46-{ids[key]}"})

    def recorded(kind: str) -> int:
        with admin_engine.connect() as x:
            return x.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' = :k"), {"t": A, "k": f"access.{kind}_refused"}).scalar()

    for key, why, kind in (("second", "This belongs to another property. You work for one property and change only what belongs to it.", "other_property"),
                           ("brand", WHOLE, "whole_brand")):
        cid, before = f"ar-{ids[key]}", recorded(kind)
        seen = ok(c.get(f"{S}/work/pieces/{cid}", headers=H("page")))  # reading stays, and the page says why it is closed
        assert {x["reason"] for x in seen["actions"].values()} == {why} and not any(x["allowed"] for x in seen["actions"].values())
        acts = ok(c.get(f"{S}/content/items/{cid}", headers=H("page")))["actions"]
        assert {acts[k]["reason"] for k in ("archive", "restore", "regenerate", "retry_automation")} == {why}
        assert ok(c.get(f"{S}/work/assignments", headers=H("page"), params={"kind": "hold", "ref": cid}))["not_yours"] == why
        done = on_a_piece(c, cid, "page")
        assert set(done.values()) == {NOT_THEIRS}, (key, done)
        assert recorded(kind) == before + len(done)
        assert ok(c.get(f"{S}/work/pieces/{cid}", headers=H("page")))["active"] is False
        assert NOT_THEIRS not in on_a_piece(c, cid, "whole").values()
    cid = f"ar-{ids['own']}"
    assert ok(c.get(f"{S}/work/assignments", headers=H("page"), params={"kind": "hold", "ref": cid}))["not_yours"] is None
    done = on_a_piece(c, cid, "page")
    assert done["take"] == (200, None) and NOT_THEIRS not in done.values(), done


def test_the_launch_of_another_property_is_not_given_away(c, second):
    def give(prop: str, who: str) -> tuple[int, str | None]:
        return said(c.post(f"{S}/work/assignments", headers=H(who), json={"kind": "task", "ref": f"launch:{prop}", "assignee": "m46pw-whole", "replaces": None}))

    assert give(second, "page") == NOT_THEIRS
    assert NOT_THEIRS not in (give(MAIN, "page"), give(second, "whole"))


def test_a_request_is_accepted_only_with_an_automation_of_the_own_property(c, second):
    mine, theirs = account(c, MAIN, "whatsapp"), account(c, second, "whatsapp")
    rid = ok(c.post(f"{S}/content/requests", headers=H("whole"), json={"brand_id": ONE, "topic": "How a synthetic notebook helps", "format": "whatsapp"}), 201)["request_id"]
    with_ = {k: ok(automation(c, "whole", *acc), 201)["automation_id"] for k, acc in (("brand", ()), ("theirs", (theirs,)), ("both", (mine, theirs)), ("own", (mine,)))}

    def accept(key: str, who: str) -> tuple[int, str | None]:
        return said(c.post(f"{S}/content/requests/{rid}/accept", headers=H(who), json={"automation_id": with_[key]}))

    for key in ("brand", "theirs", "both"):
        assert accept(key, "page") == NOT_THEIRS, key
        assert accept(key, "whole") != NOT_THEIRS, key  # it is not switched on, which is another reason
    assert accept("own", "page") not in (NOT_THEIRS, (404, "AUTOMATION_NOT_FOUND"))
    choice = {x["automation_id"]: bool(x.get("not_yours")) for x in ok(c.get(f"{S}/automations", headers=H("page"), params={"brand_id": ONE, "limit": 200}))["items"]}
    assert {k: choice[i] for k, i in with_.items()} == {"brand": True, "theirs": True, "both": True, "own": False}
