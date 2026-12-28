"""Mission 43 lane D: content requests (throwaway DB, mock production runs; nothing real is called)."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.content_items import ContentError
from brain_nexus.sandbox import content_requests_router
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

OP = "platform-operator"
BA, PA, BA2, BB, PB = "brand-m43r-a", "prop-m43r-a", "brand-m43r-a2", "brand-m43r-b", "prop-m43r-b"
_SPECS = {
    # production runs read per-brand memory: whoever starts one holds a brand-scoped membership
    "editor": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "editor2": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "a2": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA2},
    "asker": {"roles": ["sandbox_approver"], "tenant_id": T1},
    "viewer": {"roles": ["client_viewer"], "tenant_id": T1},
    "robot": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "human": False},
    "other": {"roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
    "super": {"roles": ["platform_admin"], "tenant_id": OP},
}
TOK = {k: secrets.token_urlsafe(32) for k in _SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, "actor_id": f"m43r-{k}", **v}
         for k, v in _SPECS.items()}
URL = "/sandbox/v1/content/requests"
BUILT: list = []  # the application's ContentRequests, for the automation starter that the merge injects


def h(who: str, idem: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": idem or f"m43r-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def api(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m43r-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m43r-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m43r-cfg") / "absent.json"))
    for t, b, p in ((T1, BA, PA), (T1, BA2, "prop-m43r-a2"), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    real = content_requests_router.ContentRequests
    mp.setattr(content_requests_router, "ContentRequests", lambda *a: BUILT.append(real(*a)) or BUILT[-1])
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    mp.undo()
    with admin_engine.begin() as conn:  # the 0048 downgrade refuses while requests exist
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("DELETE FROM client_content_requests WHERE tenant_id = ANY(:t)"), {"t": [T1, T2]})


def ask(c, who: str = "asker", brand: str | None = BA, topic: str = "Risk management basics for forex beginners",
        idem: str | None = None, **body) -> object:
    return c.post(URL, headers=h(who, idem), json={**({"brand_id": brand} if brand else {}), "topic": topic,
                                                   "format": "whatsapp", **body})


def ok(r, code: int = 200) -> dict:
    assert r.status_code == code, r.text
    return r.json()


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


def test_asking_is_idempotent_and_scoped(api):
    c, key = api, f"m43r-{uuid.uuid4()}"
    day = (date.today() + timedelta(days=400)).isoformat()
    v = ok(ask(c, idem=key, details="Three short tips, please.", wanted_by=day), 201)
    assert v["state"] == "SUBMITTED" and v["requested_by"] == "m43r-asker" and v["wanted_by"] == day
    assert v["content_id"] is None and v["content_status"] is None  # nothing exists yet, and nothing is claimed
    assert (v["can_cancel"], v["can_accept"]) == (True, False)
    assert ok(ask(c, idem=key, details="Three short tips, please.", wanted_by=day))["request_id"] == v["request_id"]
    assert v["language"] is None and v["automation_run_id"] is None
    assert ok(ask(c, language="hi-Latn"), 201)["language"] == "hi-Latn"
    assert no(ask(c, idem=key, details="Three short tips, please.", wanted_by=day, language="hi")) == (
        409, "IDEMPOTENCY_CONFLICT")
    assert no(ask(c, idem=key, topic="Something else")) == (409, "IDEMPOTENCY_CONFLICT")
    assert no(ask(c, brand=None)) == (422, "BRAND_REQUIRED")
    assert ok(ask(c, "a2", brand=None), 201)["brand_id"] == BA2  # a brand membership asks for its own brand
    assert no(ask(c, "a2", brand=BA)) == (403, "SCOPE_DENIED")
    assert no(ask(c, brand=BB)) == (404, "NOT_FOUND")
    assert no(ask(c, wanted_by="2020-01-01")) == (422, "VALIDATION_FAILED")
    for bad in ({"topic": "  "}, {"format": "podcast"}, {"details": "x" * 4001}, {"language": "Hindi"}, {"surprise": 1}):
        assert ask(c, **bad).status_code == 422, bad


def test_who_may_ask_answer_and_read(api):
    c = api
    rid = ok(ask(c), 201)["request_id"]
    assert no(ask(c, "viewer")) == (403, "FORBIDDEN")
    assert no(ask(c, "robot")) == (403, "HUMAN_REQUIRED")
    assert no(ask(c, "super")) == (403, "SCOPE_DENIED")
    url = f"{URL}/{rid}"
    assert no(c.post(f"{url}/accept", headers=h("asker"))) == (403, "FORBIDDEN")  # an approver starts no production
    assert no(c.post(f"{url}/accept", headers=h("viewer"))) == (403, "FORBIDDEN")
    assert no(c.post(f"{url}/accept", headers=h("super"))) == (403, "SCOPE_DENIED")
    assert no(c.post(f"{url}/cancel", headers=h("editor"))) == (403, "NOT_REQUESTER")
    for who in ("other", "a2"):  # another client, another brand
        assert no(c.post(f"{url}/decline", headers=h(who), json={"reason": "not ours"})) == (404, "NOT_FOUND")
    assert no(c.post(f"{URL}/none/cancel", headers=h("asker"))) == (404, "NOT_FOUND")
    seen = ok(c.get(URL, headers=h("viewer"), params={"limit": 100}))
    mine = next(i for i in seen["items"] if i["request_id"] == rid)
    assert seen["can_submit"] is False and not (mine["can_accept"] or mine["can_decline"] or mine["can_cancel"])
    assert mine["client_name"] is None
    for who, n in (("other", 0), ("a2", 1)):
        assert len([i for i in ok(c.get(URL, headers=h(who), params={"limit": 100}))["items"]]) == n


def test_declined_and_cancelled_requests_are_final(api, admin_engine):
    c = api
    a, b = ok(ask(c), 201)["request_id"], ok(ask(c), 201)["request_id"]
    assert c.post(f"{URL}/{a}/decline", headers=h("editor"), json={"reason": " "}).status_code == 422
    v = ok(c.post(f"{URL}/{a}/decline", headers=h("editor"), json={"reason": "Covered last week."}))
    assert v["state"] == "DECLINED" and v["decision_note"] == "Covered last week." and v["decided_by"] == "m43r-editor"
    assert ok(c.post(f"{URL}/{b}/cancel", headers=h("asker")))["state"] == "CANCELLED"
    assert no(c.post(f"{URL}/{a}/accept", headers=h("editor"))) == (409, "REQUEST_ANSWERED")
    assert no(c.post(f"{URL}/{b}/decline", headers=h("editor"), json={"reason": "too late"})) == (409, "REQUEST_ANSWERED")
    with pytest.raises(DBAPIError, match="REQUEST_FINAL"), admin_engine.begin() as conn:
        conn.execute(text("UPDATE client_content_requests SET decision_note = 'changed' WHERE request_id = :r"), {"r": a})


def test_without_a_worker_the_piece_is_named_while_the_acceptance_still_makes_it(api, monkeypatch):
    """Mission 45: nobody polls for work here, so the request itself makes the piece; whoever looks meanwhile finds it."""
    from brain_nexus.agents.central_brain.production_b9c import ProductionCoordinator

    c, seen, execute = api, {}, ProductionCoordinator._execute
    rid = ok(ask(c, topic="How a trading journal helps"), 201)["request_id"]

    def look(self, *a, **kw):
        for who in ("editor", "asker"):
            seen[who] = next(x for x in ok(c.get(URL, headers=h(who)))["items"] if x["request_id"] == rid)
        seen["life"] = ok(c.get(f"/sandbox/v1/content/lifecycle/rq-{rid}", headers=h("asker")))
        return execute(self, *a, **kw)

    monkeypatch.setattr(ProductionCoordinator, "_execute", look)
    v = ok(c.post(f"{URL}/{rid}/accept", headers=h("editor")))
    for who in ("editor", "asker"):
        during = seen[who]
        assert (during["state"], during["starting"], during["can_accept"]) == ("SUBMITTED", True, False)  # not stored as accepted yet
        assert during["content_id"] == v["content_id"] and during["content_status"] and during["decided_by"] is None
    assert seen["life"]["content_id"] == v["content_id"] and v["state"] == "ACCEPTED"


def test_an_accepted_request_is_one_production_run_and_shows_its_status(api, admin_engine):
    c = api
    rid = ok(ask(c, wanted_by=(date.today() + timedelta(days=410)).isoformat()), 201)["request_id"]
    v = ok(c.post(f"{URL}/{rid}/accept", headers=h("editor")))
    assert v["state"] == "ACCEPTED" and v["content_id"].startswith("pr-")
    item = ok(c.get(f"/sandbox/v1/content/items/{v['content_id']}", headers=h("editor")))
    assert item["topic"] == v["topic"] and item["property_id"] == PA
    assert v["content_status"] == item["status"] == "awaiting_approval", item["status_reason"]
    url = "/sandbox/v1/content/lifecycle"
    life = ok(c.get(f"{url}/rq-{rid}", headers=h("asker")))
    assert life["current"] == "awaiting_approval" and life["content_id"] == v["content_id"]
    asked = next(p for p in life["phases"] if p["key"] == "requested")
    assert asked["started_at"] == v["created_at"] and "m43r-asker" in asked["note"]
    assert ok(c.get(f"{url}/{v['content_id']}", headers=h("viewer")))["request_id"] == rid
    waiting = ok(ask(c), 201)["request_id"]
    w = ok(c.get(f"{url}/rq-{waiting}", headers=h("viewer")))
    assert (w["current"], w["content_id"], w["status"]) == ("requested", None, None)
    for who in ("other", "a2"):
        assert no(c.get(f"{url}/rq-{waiting}", headers=h(who))) == (404, "NOT_FOUND")
        assert no(c.get(f"{url}/rq-{rid}", headers=h(who))) == (404, "NOT_FOUND")
    assert no(c.get(f"{url}/rq-{waiting}", headers=h("super"))) == (422, "CLIENT_REQUIRED")
    assert ok(c.get(f"{url}/rq-{waiting}", headers=h("super"), params={"tenant_id": T1}))["current"] == "requested"
    # again, by anybody: the same request, no second run
    assert ok(c.post(f"{URL}/{rid}/accept", headers=h("editor2")))["content_id"] == v["content_id"]
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM brain_executions WHERE idempotency_key = :k"),
                            {"k": f"production-b9c:content-request:{rid}"}).scalar_one() == 1
    # the person who asked follows it, and approval stays an independent decision
    row = next(i for i in ok(c.get(URL, headers=h("asker"), params={"state": "ACCEPTED"}))["items"]
               if i["request_id"] == rid)
    assert row["content_status"] == "awaiting_approval" and not row["can_cancel"]


def test_a_run_whose_answer_was_lost_is_taken_up_and_not_repeated(api, admin_engine):
    c = api
    rid = ok(ask(c, topic="Position sizing basics for forex beginners"), 201)["request_id"]
    got = ok(c.post("/sandbox/v1/production/runs", headers=h("editor", f"content-request:{rid}"),
                    json={"brand_id": BA, "property_id": PA, "pipeline": "whatsapp",
                          "topic": "Position sizing basics for forex beginners",
                          "planned_date": (date.today() + timedelta(days=420)).isoformat()}), 202)
    assert no(c.post(f"{URL}/{rid}/decline", headers=h("editor"), json={"reason": "not now"})) == (
        409, "REQUEST_IN_PRODUCTION")
    assert no(c.post(f"{URL}/{rid}/cancel", headers=h("asker"))) == (409, "REQUEST_IN_PRODUCTION")
    assert ok(c.post(f"{URL}/{rid}/accept", headers=h("editor2")))["content_id"] == f"pr-{got['run_id']}"


@pytest.fixture()
def automation(api, admin_engine, monkeypatch):
    """An automation of brand A and one of brand A2, and a stand-in for the function the automation lane injects. It
    writes the run row that the real one writes; no workflow starts."""
    ids = {b: str(uuid.uuid4()) for b in (BA, BA2)}
    with admin_engine.begin() as conn:
        for b, a in ids.items():
            conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status,"
                              " created_by) VALUES (:a, :t, :b, 'M43 requests', 'whatsapp-daily-tip', 'active', 'm43r')"),
                         {"a": a, "t": T1, "b": b})
    calls: list[tuple] = []

    def start(p, tenant_id, brand_id, automation_id, topic, language, fmt, key) -> str:
        calls.append((p.actor_id, tenant_id, brand_id, automation_id, topic, language, fmt, key))
        with admin_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                " idempotency_key, status, detail, created_by) VALUES (:r, :t, :b, :a, 1, 'manual', :k, 'queued',"
                " CAST(:d AS jsonb), :p) ON CONFLICT (tenant_id, idempotency_key) DO NOTHING"),
                {"r": uuid.uuid4(), "t": tenant_id, "b": brand_id, "a": automation_id, "k": key, "p": p.actor_id,
                 "d": json.dumps({"plan": {"pipeline": fmt, "topic_hint": topic}})})
            return str(conn.execute(text("SELECT run_id FROM automation_runs WHERE tenant_id = :t AND"
                                         " idempotency_key = :k"), {"t": tenant_id, "k": key}).scalar_one())

    requests = BUILT[-1]
    monkeypatch.setattr(requests, "start_automation", start)
    yield {"ids": ids, "calls": calls, "requests": requests}
    with admin_engine.begin() as conn:
        for table in ("automation_runs", "automations"):
            conn.execute(text(f"DELETE FROM {table} WHERE automation_id = ANY(CAST(:a AS uuid[]))"),
                         {"a": list(ids.values())})


def test_accepting_with_an_automation_is_one_run_of_it(api, automation):
    c, auto = api, automation["ids"][BA]
    assert ok(c.get(URL, headers=h("editor")))["can_accept_with_automation"] is True
    rid = ok(ask(c, language="hi", topic="Lot sizes explained"), 201)["request_id"]
    v = ok(c.post(f"{URL}/{rid}/accept", headers=h("editor"), json={"automation_id": auto}))
    assert v["state"] == "ACCEPTED" and v["content_id"] == f"ar-{v['automation_run_id']}"
    assert v["content_status"] == "planning"  # read from the content item of the queued run
    assert automation["calls"] == [("m43r-editor", T1, BA, auto, "Lot sizes explained", "hi", "whatsapp",
                                    f"content-request:{rid}")]
    # again, in either way: the same run, and no production run beside it
    for body in ({"automation_id": auto}, None):
        assert ok(c.post(f"{URL}/{rid}/accept", headers=h("editor2"), json=body))["content_id"] == v["content_id"]
    assert len(automation["calls"]) == 1


def test_an_automation_must_exist_in_the_brand_and_be_startable(api, automation, monkeypatch):
    c, rid = api, ok(ask(api), 201)["request_id"]
    url = f"{URL}/{rid}/accept"
    for a in (automation["ids"][BA2], str(uuid.uuid4())):
        assert no(c.post(url, headers=h("editor"), json={"automation_id": a})) == (404, "AUTOMATION_NOT_FOUND")
    body = {"automation_id": automation["ids"][BA]}

    def refuse(*_a):
        raise ContentError(409, "AUTOMATION_NOT_ACTIVE", "the automation is paused")

    monkeypatch.setattr(automation["requests"], "start_automation", refuse)
    assert no(c.post(url, headers=h("editor"), json=body)) == (409, "AUTOMATION_NOT_ACTIVE")
    monkeypatch.setattr(automation["requests"], "start_automation", None)
    assert no(c.post(url, headers=h("editor"), json=body)) == (409, "AUTOMATION_START_UNAVAILABLE")
    assert ok(c.get(URL, headers=h("editor")))["can_accept_with_automation"] is False
    # a refused start leaves the request open for the other answers
    assert ok(c.post(f"{URL}/{rid}/decline", headers=h("editor"), json={"reason": "not now"}))["state"] == "DECLINED"


def test_a_request_being_accepted_cannot_be_answered_in_another_way(api, automation, admin_engine):
    c, rid = api, ok(ask(api), 201)["request_id"]

    def mark(minutes: int) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE client_content_requests SET accept_via = 'production', updated_at ="
                              " clock_timestamp() - make_interval(mins => :m) WHERE request_id = :r"),
                         {"m": minutes, "r": rid})

    mark(1)
    row = lambda who: next(x for x in ok(c.get(URL, headers=h(who)))["items"] if x["request_id"] == rid)  # noqa: E731
    assert row("editor")["starting"] and not row("editor")["can_accept"] and not row("asker")["can_cancel"]
    body = {"automation_id": automation["ids"][BA]}
    assert no(c.post(f"{URL}/{rid}/accept", headers=h("editor"), json=body)) == (409, "REQUEST_IN_PRODUCTION")
    assert c.post(f"{URL}/{rid}/cancel", headers=h("asker")).status_code == 409
    assert automation["calls"] == []
    mark(11)  # that acceptance never finished
    assert not row("editor")["starting"] and row("editor")["can_accept"]
    assert ok(c.post(f"{URL}/{rid}/accept", headers=h("editor"), json=body))["automation_run_id"]


def test_the_database_keeps_accepted_and_open_requests_apart(api, admin_engine):
    rid = ok(ask(api), 201)["request_id"]
    for change in ("state = 'ACCEPTED', decided_by = 'x', decided_human = true, decided_at = now()",
                   "automation_run_id = gen_random_uuid()", "production_run_id = gen_random_uuid()"):
        with pytest.raises(DBAPIError, match="accepted_check"), admin_engine.begin() as conn:
            conn.execute(text(f"UPDATE client_content_requests SET {change} WHERE request_id = :r"), {"r": rid})
    with pytest.raises(DBAPIError, match="does not change"), admin_engine.begin() as conn:
        conn.execute(text("UPDATE client_content_requests SET language = 'fr' WHERE request_id = :r"), {"r": rid})


def test_a_platform_administrator_reads_every_clients_requests_audited(api, db):
    c = api
    ok(ask(c, "other", brand=BB), 201)

    def audits() -> int:
        with db.scoped(OP) as conn:
            return conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t AND event::text LIKE"
                                     " '%platform.content_requests.listed%'"), {"t": OP}).scalar_one()

    before = audits()
    got = ok(c.get(URL, headers=h("super"), params={"limit": 100}))
    assert {T1, T2} <= {i["tenant_id"] for i in got["items"]} and got["can_submit"] is False
    assert all(i["client_name"] and not i["can_accept"] and not i["can_decline"] for i in got["items"])
    assert got["total"] == sum(s["count"] for s in got["state_counts"]) and audits() == before + 1
    one = ok(c.get(URL, headers=h("super"), params={"tenant_id": T2}))
    assert {i["tenant_id"] for i in one["items"]} == {T2}
    page = ok(c.get(URL, headers=h("super"), params={"limit": 1, "offset": 1}))
    assert page["items"][0]["request_id"] == got["items"][1]["request_id"]
    assert no(c.get(URL, headers=h("editor"), params={"tenant_id": T2}))[0] in (403, 404)
