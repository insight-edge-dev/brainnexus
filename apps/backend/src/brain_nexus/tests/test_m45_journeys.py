"""Mission 45: two whole journeys over the API (throwaway DB, mock providers). A running piece is stopped, taken over by a named
person, changed, handed back and goes on. Trouble becomes an incident, is found again on the map, repaired by one person,
checked by another and only then let go on, and everything stands in the list of what happened. With what must not work."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.core.clients import ClientStore
from brain_nexus.core.work_map import fits
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

OP = "platform-operator"
BA, PA, BB, PB = "brand-m45j-a", "prop-m45j-a", "brand-m45j-b", "prop-m45j-b"
SPECS = {
    "padmin": {"actor_id": "m45j-padmin", "roles": ["platform_admin"], "tenant_id": OP},
    "padmin2": {"actor_id": "m45j-padmin2", "roles": ["platform_admin"], "tenant_id": OP},
    "padmin3": {"actor_id": "m45j-padmin3", "roles": ["platform_admin"], "tenant_id": OP},
    "author": {"actor_id": "m45j-author", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "editor": {"actor_id": "m45j-editor", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    "approver": {"actor_id": "m45j-approver", "roles": ["sandbox_approver"], "tenant_id": T1},
    "viewer": {"actor_id": "m45j-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    "other": {"actor_id": "m45j-other", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in SPECS.items()}
W, G, S = "/sandbox/v1/work", "/sandbox/v1/guardian/incidents", "/sandbox/v1"


def H(who):
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45j-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp(k.lower())))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m45j-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    for t, b, p in ((T1, BA, PA), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    ClientStore(db, settings).ensure_operator()
    with admin_engine.begin() as conn:
        for t, k, name in ((T1, "author", "Asha"), (T1, "editor", "Ravi")):
            conn.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by,"
                              " updated_by) VALUES (:t, :a, :n, :r, :b, 'm45j', 'm45j')"),
                         {"t": t, "a": SPECS[k]["actor_id"], "n": name, "r": SPECS[k]["roles"], "b": SPECS[k].get("brand_id")})
        for k in ("padmin", "padmin2"):  # the people who run the platform have an account, no entry in a client's team list
            conn.execute(text("WITH u AS (INSERT INTO users (issuer, subject) VALUES ('https://m45j.example', :a) RETURNING user_id)"
                              " INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, human, created_by)"
                              " SELECT user_id, :t, :a, :r, 'internal', true, 'm45j' FROM u"),
                         {"t": OP, "a": SPECS[k]["actor_id"], "r": SPECS[k]["roles"]})
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def refused(r, status, code):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]


def post(c, who, path, body, code=200):
    return ok(c.post(path, headers=H(who), json=body), code)


def start(c, days, topic):
    return post(c, "author", f"{S}/production/runs", {"brand_id": BA, "property_id": PA, "pipeline": "whatsapp", "topic": topic,
                                                      "planned_date": (date.today() + timedelta(days=days)).isoformat()}, 202)


def timeline(c, who, **q):
    return ok(c.get(f"{W}/timeline", headers=H(who), params=q))["items"]


def test_a_running_piece_is_stopped_taken_over_changed_handed_back_and_goes_on(c, monkeypatch):
    real, held = pb._run_stage, {}

    def stage(ctx, s, st, reuse):
        out = real(ctx, s, st, reuse)
        if s.key == "creative_direction" and not held:
            held["pid"] = post(c, "padmin", f"{W}/stops", {"level": "brand", "tenant_id": T1, "brand_id": BA, "confirm": BA,
                                                           "reason": "the opening words are wrong"}, 201)["pause_id"]
        return out

    monkeypatch.setattr(pb, "_run_stage", stage)
    run = start(c, 451, "Position sizing is written down first")
    cid, rid = f"pr-{run['run_id']}", run["run_id"]
    at = {"brand_id": BA, "content_id": cid}
    assert run["waiting_for"]["code"] == "WORK_PAUSED" and ok(c.get(f"{W}/map", headers=H("author"), params=at))["state"] == "stopped"
    # taken over while everything is stopped: the end of the stop does not let the piece run past the person who has it
    got = post(c, "editor", f"{W}/pieces/{cid}/take", {"expected_version": 1, "reason": "I write the opening again"})
    refused(c.post(f"{W}/pieces/{cid}/take", headers=H("author"), json={"expected_version": 1, "reason": "I want it as well"}), 409,
            "ALREADY_TAKEN_OVER")
    post(c, "padmin", f"{W}/stops/{held['pid']}/end", {"reason": "the editor has the piece now"})
    again = post(c, "author", f"{S}/production/runs/{rid}/advance", {})
    assert again["waiting_for"]["code"] == "PIECE_TAKEN_OVER" and again["run_status"] != "AWAITING_APPROVAL", again["waiting_for"]
    post(c, "editor", f"{W}/pieces/{cid}/hand-back", {"fence": got["fence"], "outcome": "go_on", "note": "it can be finished now"})
    done = post(c, "author", f"{S}/production/runs/{rid}/advance", {})
    assert done["run_status"] == "AWAITING_APPROVAL", [(x["key"], x["status"], x.get("reason")) for x in done["stages"] if x["status"] != "PASS"]
    # the finished piece is changed by the person and decided about by somebody else
    got = post(c, "editor", f"{W}/pieces/{cid}/take", {"expected_version": 1, "reason": "the first line is too long"})
    v2 = post(c, "editor", f"{W}/pieces/{cid}/edit", {"fence": got["fence"], "expected_version": 1, "title": "Write the stop down first",
                                                      "text": "Decide where you leave before you enter.", "call_to_action": "Save this note.",
                                                      "note": "shorter opening"})
    assert v2["version"] == 2
    post(c, "editor", f"{W}/pieces/{cid}/hand-back", {"fence": got["fence"], "outcome": "go_on", "note": "please read the new opening"})
    it = ok(c.get(f"{S}/content/items/{cid}", headers=H("approver")))
    body = {"asset_hash": it["approval"]["asset_hash"], "content_version": it["approval"]["content_version"], "expected_version": 2}
    refused(c.post(f"{S}/content/items/{cid}/approve", headers=H("editor"), json=body), 409, "SELF_APPROVAL")  # their own words
    assert c.post(f"{S}/content/items/{cid}/approve", headers=H("author"), json=body).status_code == 403
    assert post(c, "approver", f"{S}/content/items/{cid}/approve", body)["item"]["status"] == "approved"
    assert ok(c.get(f"{W}/map", headers=H("author"), params=at))["state"] in ("ok", "working")
    events = [(x["part"], x["event"]) for x in reversed(timeline(c, "author")) if x["part"] in ("stop", "piece")]
    assert events == [("stop", "stopped"), ("piece", "taken"), ("stop", "resumed"), ("piece", "handed_back"), ("piece", "taken"),
                      ("piece", "edited"), ("piece", "handed_back")]


def test_trouble_is_found_repaired_checked_by_another_person_and_only_then_goes_on(c, db):
    with db.scoped(T1) as conn:
        alert = str(conn.execute(text("INSERT INTO guardian_alerts (tenant_id, brand_id, source, kind, fingerprint, severity, title)"
                                      " VALUES (:t, :b, 'test', 'test.posts', 'm45j-twice', 'critical', 'Two posts of one piece') RETURNING"
                                      " alert_id"), {"t": T1, "b": BA}).scalar_one())
        conn.execute(text("INSERT INTO guardian_alert_events (tenant_id, alert_id, event, actor) VALUES (:t, :a, 'opened',"
                          " 'guardian:test')"), {"t": T1, "a": alert})
    # a person has it; the alert stays open
    given = post(c, "padmin", f"{W}/assignments?tenant_id={T1}", {"kind": "alert", "ref": alert, "assignee": "m45j-padmin2"})
    assert given["current"]["assignee_name"] == "m45j-padmin2"
    assert [x["ref"] for x in ok(c.get(f"{W}/assignments/mine", headers=H("padmin2")))["items"]] == [alert]
    refused(c.post(f"{W}/assignments", headers=H("author"), json={"kind": "alert", "ref": alert, "assignee": "m45j-padmin2",
                                                                  "replaces": given["current"]["assignment_id"]}), 409, "PERSON_NOT_AVAILABLE")
    i = post(c, "padmin", G, {"title": "Two posts of one piece", "what_happened": "The same text was seen twice.", "severity": "critical",
                              "scope_level": "brand", "scope_key": BA, "tenant_id": T1, "alert_id": alert}, 201)["incident_id"]
    act = {"tenant_id": T1, "reason": "until it is clear what sent it"}
    post(c, "padmin", f"{G}/{i}/freeze", act)
    top = ok(c.get(f"{W}/map", headers=H("padmin")))
    assert next(x for x in top["children"] if x["id"] == T1)["state"] == "stopped"
    refused(c.post(f"{S}/production/runs", headers=H("author"), json={"brand_id": BA, "property_id": PA, "pipeline": "whatsapp",
            "topic": "Nothing starts now", "planned_date": (date.today() + timedelta(days=460)).isoformat()}), 409, "WORK_PAUSED")
    shown = post(c, "padmin", f"{W}/assignments?tenant_id={T1}", {"kind": "incident", "ref": i, "assignee": "m45j-padmin2",
                                                                  "note": "please find the cause"})["current"]
    post(c, "padmin2", f"{W}/assignments/answer?tenant_id={T1}", {"kind": "incident", "ref": i, "assignment_id": shown["assignment_id"],
                                                                 "answer": "accept"})
    refused(c.post(f"{G}/{i}/close", headers=H("padmin2"), json=act), 409, "WRONG_STATE")  # accepted is not repaired
    fix = {"tenant_id": T1, "cause": "software", "repair": "The piece is locked before it is sent.", "proof": "one test order, one post"}
    assert c.post(f"{G}/{i}/repair", headers=H("padmin2"), json={k: v for k, v in fix.items() if k != "cause"}).status_code == 422
    post(c, "padmin2", f"{G}/{i}/repair", fix)
    assert post(c, "padmin3", f"{G}/{i}/refuse-repair", {**act, "reason": "a second post came again"})["state"] == "open"
    post(c, "padmin2", f"{G}/{i}/repair", fix)
    for who in ("padmin", "padmin2"):  # who opened it, who repaired it
        refused(c.post(f"{G}/{i}/close", headers=H(who), json=act), 403, "SECOND_PERSON_REQUIRED")
    assert c.post(f"{G}/{i}/close", headers=H("author"), json=act).status_code == 403
    d = ok(c.get(f"{G}/{i}", headers=H("padmin"), params={"tenant_id": T1}))
    row = next(x for x in ok(c.get(G, headers=H("padmin")))["items"] if x["incident_id"] == i)
    assert d["scope_name"] and row["scope_name"] == d["scope_name"]  # a person reads the name, not the key
    assert (d["state"], d["work_stopped"], d["cause"]) == ("repaired", True, "software")
    stop = next(x for x in ok(c.get(f"{W}/stops", headers=H("padmin")))["active"] if x["key"] == BA)
    refused(c.post(f"{W}/stops/{stop['pause_id']}/end", headers=H("padmin"), json={"reason": "I just want it to run"}), 409,
            "INCIDENT_HOLDS_THE_STOP")
    closed = post(c, "padmin3", f"{G}/{i}/close", {**act, "reason": "I sent one and one arrived"})
    assert (closed["state"], closed["work_stopped"]) == ("closed", True)  # closing starts nothing
    assert next(x for x in ok(c.get(f"{W}/map", headers=H("padmin")))["children"] if x["id"] == T1)["state"] == "stopped"
    refused(c.post(f"{G}/{i}/freeze", headers=H("padmin"), json=act), 409, "INCIDENT_CLOSED")
    post(c, "padmin", f"{G}/{i}/release", {**act, "reason": "one test order made one post"})
    assert next(x for x in ok(c.get(f"{W}/map", headers=H("padmin")))["children"] if x["id"] == T1)["state"] != "stopped"
    seen = [(x["part"], x["event"]) for x in reversed(timeline(c, "padmin", tenant_id=T1)) if x["ref"] in (i, alert, f"incident:{i}")]
    assert seen[0] == ("alert", "opened") and [e for p, e in seen if p == "incident"] == [
        "opened", "work_stopped", "repaired", "repair_refused", "repaired", "closed", "work_released"], seen


def test_what_happened_is_read_by_the_right_people_only(c):
    assert c.get(f"{W}/timeline", headers=H("viewer")).status_code == 403
    assert c.get(f"{W}/timeline").status_code == 401
    assert c.get(f"{W}/timeline", headers=H("other"), params={"tenant_id": T1}).status_code == 404
    assert c.get(f"{W}/timeline", headers=H("padmin"), params={"tenant_id": "nobody"}).status_code == 404
    assert c.get(f"{W}/timeline", headers=H("padmin"), params={"days": 400}).status_code == 422
    assert T1 not in json.dumps(timeline(c, "other")) and BA not in json.dumps(timeline(c, "other"))
    own, every = timeline(c, "author"), timeline(c, "padmin", days=30)
    assert {x["tenant_id"] for x in own} == {T1} and T1 in {x["tenant_id"] for x in every}
    assert all(x["note"] == "" for x in own if x["part"] == "stop") and any(x["note"] for x in every if x["part"] == "stop")
    assert [x["at"] for x in every] == sorted((x["at"] for x in every), reverse=True)


def test_one_platform_over_all_clients(c):
    top = ok(c.get(f"{W}/map", headers=H("padmin"), params={"platform": "whatsapp"}))
    assert [x["level"] for x in top["path"]] == ["agency", "platform"] and top["below"] == "client"
    assert T1 in {x["id"] for x in top["children"]}
    assert T1 not in {x["id"] for x in ok(c.get(f"{W}/map", headers=H("padmin"), params={"platform": "linkedin"}))["children"]}


def test_steps_that_cannot_have_happened_like_this_count_as_not_known(c, monkeypatch):
    def s(key, status, a=None, b=None):
        return {"key": key, "name": key, "status": status, "started_at": a, "finished_at": b}

    good = [s("research", "PASS", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z"), s("script", "RUNNING", "2026-01-01T10:01:00Z")]
    assert fits(good) is None and fits([]) is None
    assert "before it began" in fits([s("research", "PASS", "2026-01-01T10:05:00Z", "2026-01-01T10:01:00Z")])
    assert fits([s("research", "PENDING"), s("script", "PASS")]) and fits([s("research", "FAILED"), s("approval", "PASS")])
    assert fits([s("research", "PASS"), s("approval", "PASS"), s("scheduling", "PENDING"), s("publication", "PASS")]) is None
    # and on the page of a stored piece: the same record with one step put back
    run = start(c, 470, "Position sizing in a quiet week")
    cid = f"pr-{run['run_id']}"
    assert run["run_status"] == "AWAITING_APPROVAL", [(x["key"], x["status"], x.get("reason")) for x in run["stages"] if x["status"] != "PASS"]
    see = {"headers": H("author"), "params": {"content_id": cid}}
    assert ok(c.get(f"{W}/map", **see))["piece"]["broken"] is None
    from brain_nexus.core.content_items import ContentCenter

    real = ContentCenter.get

    def mixed(self, *a, **k):
        it = real(self, *a, **k)
        first = next(x for x in it["timeline"] if x["status"] == "PASS")
        return {**it, "timeline": [{**x, "status": "PENDING"} if x is first else x for x in it["timeline"]]}

    monkeypatch.setattr(ContentCenter, "get", mixed)
    n = ok(c.get(f"{W}/map", **see))
    # an incident of the brand that is still open is worse than "not known"
    assert n["piece"]["broken"] and n["state"] == ("wrong" if n["alerts"]["serious"] else "unknown") and not n["advice"]["may_go_on"]
