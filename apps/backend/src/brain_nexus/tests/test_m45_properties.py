"""Mission 45 (T16): the properties of a brand, from draft to activation, and work that really stops. API over a throwaway DB.

Here new properties start as in the product: a draft with every switch off (``as_in_production``). Everything is synthetic."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.core import access_grants, onboarding_records, property_gate as G
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.scenarios import inprocess
from brain_nexus.workflows.automation.store import AutomationStore

OP, A, B = "platform-operator", "m45p", "m45q"
ONE = f"{A}-one"
MAIN = f"{ONE}-main"
TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45p-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"]}, "boss": {"roles": ["tenant_admin"]},
                      "author": {"roles": ["brand_editor", "publisher"], "brand_id": f"{_cid}-one"},
                      "approver": {"roles": ["sandbox_approver"], "brand_id": f"{_cid}-one"},
                      "viewer": {"roles": ["client_viewer"], "brand_id": f"{_cid}-one"}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, "human": True, **_spec}
CL = f"/sandbox/v1/clients/{A}"
P = f"{CL}/properties"
DUE = (datetime.now(timezone.utc) + timedelta(days=40)).date().isoformat()
FILLED = {"identity": {"description": "Plain budgeting help", "audience": "People with a first job", "tone": "calm"},
          "languages": ["en", "hi"], "regions": ["IN"], "goals": [{"metric": "approved posts", "target": 5, "unit": "posts", "days": 30, "owner": f"{A}-approver", "due_on": DUE}],
          "rights": {"basis": "owned", "holder": "The client"}, "approvers": [f"{A}-approver"], "presence": "website"}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:700]
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def no_neighbouring_page_left(admin_engine):
    """The guard of 0104 asks before those of the older migrations; what this file made does not stand in the way of their own tests."""
    yield
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE properties SET kind = 'generic' WHERE kind = 'adjacent'"))


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, as_in_production):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45p-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c):
    for cid in (A, B):
        cr = ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 4, "max_automations": 9,
            "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                  json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        ok(c.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={
            "actor_id": f"{cid}-approver", "display_name": "Approver", "roles": ["sandbox_approver"], "brand_id": f"{cid}-one"}), 201)
    acc = ok(c.post("/sandbox/v1/accounts", headers=H("admin"), json={
        "brand_id": ONE, "platform": "whatsapp", "handle": "m45p-wa", "display_name": "One channel", "timezone": "UTC",
        "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{A}/wa"}), 201)
    a = ok(c.post("/sandbox/v1/automations", headers=H("author"), json={
        "brand_id": ONE, "name": "M45P", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [acc["account_id"]], "topic_rotation": ["One topic", "Two topic"]}}), 201)
    aid = a["automation_id"]
    ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H("author")))
    ap = ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H("approver"), json={"note": "independent synthetic review"}))
    ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=H("author"), json={"status": "active", "expected_version": ap["version"]}))
    return {"account": acc, "automation": aid}


def prop(c, pid: str = MAIN, who: str = "admin") -> dict:
    return ok(c.get(f"{P}/{pid}", headers=H(who)))


def patch(c, pid: str, who: str = "admin", **body) -> dict:
    return ok(c.patch(f"{P}/{pid}", headers=H(who), json={"expected_version": prop(c, pid)["version"], **body}))


def switch(c, pid: str, who: str = "admin", **on: bool):
    return c.put(f"{P}/{pid}/switches", headers=H(who), json={"expected_version": prop(c, pid)["version"], "switches": on, "reason": "agreed"})


def confirm(c, pid: str, who: str = "boss", decision: str = "confirm", **kw):
    return c.post(f"{P}/{pid}/switches/decision", headers=H(who), json={
        "expected_version": prop(c, pid)["version"], "decision": decision, "reason": "checked again", **kw})


def on_again(c, pid: str, **on: bool) -> dict:
    """In an active property one administrator asks and another one confirms."""
    asked = ok(switch(c, pid, **on))
    assert not any(asked["switches"][f] for f in on) and asked["switch_request"]["functions"] == sorted(on)
    return ok(confirm(c, pid))


def step(c, pid: str, what: str, who: str = "admin"):
    return c.post(f"{P}/{pid}/status", headers=H(who), json={"expected_version": prop(c, pid)["version"], "step": what, "reason": "agreed"})


def run(c, world, trigger="manual"):
    return c.post(f"/sandbox/v1/automations/{world['automation']}/runs", headers=H("author"), json={"trigger": trigger})


# ---- draft, dry run, two people, and work that waits for them (one story, in order) ----------------------------------------
def test_a_new_property_is_a_draft_with_everything_off_and_no_work_starts(c, world):
    p = prop(c)
    assert (p["status"], p["carried_over"], any(p["switches"].values()), p["created_by"]) == ("draft", False, False, "m45p-padmin")
    assert "not active" in no(run(c, world), 409, "PROPERTY_NOT_ACTIVE")["message"]
    assert ok(c.get(f"{CL}/launch", headers=H("viewer")))["properties"][0]["missing"][:1] == ["identity"]


def test_the_dry_run_names_what_is_missing_and_changes_nothing(c, world):
    before = prop(c)
    d = ok(c.get(f"{P}/{MAIN}/dry-run", headers=H("viewer")))
    assert d["ready"] is False and d["changed_anything"] is False and all(not f["would_run"] for f in d["functions"])
    assert {x["key"] for x in d["checks"] if not x["ok"]} == {"identity", "languages", "goals", "approvers", "rights", "functions"}
    assert prop(c) == before
    e = no(step(c, MAIN, "request"), 409, "NOT_READY")
    assert e["details"]["checks"]


def test_two_people_editing_at_once_and_wrong_values(c, world):
    v = prop(c)["version"]
    ok(c.patch(f"{P}/{MAIN}", headers=H("admin"), json={"expected_version": v, **FILLED}))
    no(c.patch(f"{P}/{MAIN}", headers=H("boss"), json={"expected_version": v, "name": "Other"}), 409, "VERSION_CONFLICT")
    v += 1
    for bad in ({"languages": ["English"]}, {"regions": ["India"]}, {"goals": [{"metric": "x", "target": -1, "unit": "y", "days": 30}]},
                {"kind": "secret"}, {"status": "active"}, {"switches": {"content": True}}):
        assert c.patch(f"{P}/{MAIN}", headers=H("admin"), json={"expected_version": v, **bad}).status_code == 422, bad
    no(c.patch(f"{P}/{MAIN}", headers=H("admin"), json={"expected_version": v, "approvers": ["m45q-approver"]}), 422, "APPROVER_UNKNOWN")
    assert prop(c)["name"] == "One" and prop(c)["languages"] == ["en", "hi"]


def test_a_goal_has_one_person_who_answers_for_it_and_a_date(c, world, db):
    def points(pid: str = MAIN) -> str:
        return next(x["detail"] for x in ok(c.get(f"{P}/{pid}/dry-run", headers=H("admin")))["checks"] if x["key"] == "goals")

    def send(**over):
        return c.patch(f"{P}/{MAIN}", headers=H("admin"), json={"expected_version": prop(c)["version"], "goals": [{**GOAL, **over}]})

    GOAL = {k: v for k, v in FILLED["goals"][0].items() if k not in ("owner", "due_on")}
    assert points() == "Ready."
    ok(send())
    assert points() == 'Goal "approved posts" has nobody who answers for it and no date.'
    assert "goals" in {x["key"] for x in no(step(c, MAIN, "request"), 409, "NOT_READY")["details"]["checks"]}  # nothing goes live that way
    for who in (f"{B}-approver", f"{A}-viewer", "nobody"):  # another client, only looks, does not exist
        assert no(send(owner=who), 422, "GOAL_OWNER_UNKNOWN")["details"]["unknown"] == [who]
    no(send(due_on="2020-01-01"), 422, "GOAL_DATE_OVER")
    assert send(due_on="2027-02-31").status_code == 422 and send(owner=[f"{A}-approver", f"{A}-admin"]).status_code == 422
    assert points() == 'Goal "approved posts" has nobody who answers for it and no date.'  # nothing of that was kept
    ok(send(owner=f"{A}-approver"))
    assert points() == 'Goal "approved posts" has no date.'
    ok(send(owner=f"{A}-approver", due_on=DUE))
    g = prop(c)["goals"][0]
    assert (g["owner"], g["due_on"], points()) == (f"{A}-approver", DUE, "Ready.")
    # a copy takes the goal, never the person or the date
    copy = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Copied goals", "kind": "branded", "copy_from": MAIN}), 201)
    assert (copy["goals"][0]["metric"], copy["goals"][0]["owner"], copy["goals"][0]["due_on"]) == ("approved posts", None, None)
    assert points(copy["property_id"]) == 'Goal "approved posts" has nobody who answers for it and no date.'
    ok(step(c, copy["property_id"], "archive"))
    # the person leaves, the day passes: both are said, and what was agreed stays readable
    with db.scoped(A) as conn:
        conn.execute(text("UPDATE properties SET goals=jsonb_set(jsonb_set(goals, '{0,due_on}', '\"2026-01-31\"'), '{0,owner}', '\"m45p-left\"')"
                          " WHERE property_id=:p"), {"p": MAIN})
    assert points() == ('Goal "approved posts": m45p-left no longer works for this brand.'
                        ' Goal "approved posts": its date, 2026-01-31, is over.')
    ok(send(owner=f"{A}-approver", due_on="2026-01-31"))  # an old date that was already there does not stop another change
    ok(send(owner=f"{A}-approver", due_on=DUE))


def test_only_a_second_administrator_activates(c, world, db):
    ok(switch(c, MAIN, content=True, research=True))
    assert ok(c.get(f"{P}/{MAIN}/dry-run", headers=H("admin")))["ready"] is True
    for who in ("author", "approver", "viewer", f"{B}:admin"):
        r = c.post(f"{P}/{MAIN}/status", headers=H(who), json={"expected_version": 9, "step": "request", "reason": "agreed"})
        assert r.status_code == 403, (who, r.text)
    ok(step(c, MAIN, "request"))
    no(run(c, world), 409, "PROPERTY_NOT_ACTIVE")
    no(step(c, MAIN, "activate"), 403, "SELF_APPROVAL")
    with pytest.raises(DBAPIError), db.scoped(A) as conn:  # the database refuses it too
        conn.execute(text("UPDATE properties SET status='active', activated_by=requested_by WHERE property_id=:p"), {"p": MAIN})
    # what was asked for changes: it starts again as a draft
    assert patch(c, MAIN, name="One main")["status"] == "draft"
    ok(step(c, MAIN, "request"))
    p = ok(step(c, MAIN, "activate", "boss"))
    assert (p["status"], p["requested_by"], p["activated_by"]) == ("active", f"{A}-admin", f"{A}-boss")
    assert [h["event"] for h in p["history"]][:2] == ["activated", "activation_requested"]
    assert run(c, world).status_code == 202


def test_a_switch_turned_off_stops_what_starts_and_what_waits(c, world):
    svc = c.app.state.sandbox
    store = AutomationStore(svc.db, svc.settings)
    author = Principal(actor_id=f"{A}-author", roles=frozenset({"brand_editor", "publisher"}), human=True,
                       scope=Scope(tenant_id=A, brand_id=ONE, property_id=None))
    queued, _ = store.start_run(author, A, world["automation"], {"trigger": "manual"}, f"m45-{uuid.uuid4()}", None)
    assert queued["status"] == "queued"
    ok(switch(c, MAIN, "boss", content=False))
    no(run(c, world), 409, "PROPERTY_SWITCH_OFF")

    def never(*a, **k):
        raise AssertionError("the work must not start")

    out = store.execute(author, A, queued["run_id"], never)
    assert (out["status"], out["error_code"]) == ("cancelled", "PROPERTY_SWITCH_OFF")
    on_again(c, MAIN, content=True)
    ok(step(c, MAIN, "pause"))
    no(run(c, world), 409, "PROPERTY_NOT_ACTIVE")
    ok(step(c, MAIN, "request"))
    ok(step(c, MAIN, "activate", "padmin"))


def test_a_function_goes_on_again_only_after_a_new_review(c, world, admin_engine):
    ok(switch(c, MAIN, content=False, research=False))
    asked = ok(switch(c, MAIN, content=True))
    assert asked["switches"]["content"] is False and asked["switch_request"]["asked_by"] == f"{A}-admin"
    assert (asked["may"]["confirm_switches"], prop(c, who="boss")["may"]["confirm_switches"], prop(c, who="viewer")["may"]["confirm_switches"]) \
        == (False, True, False)
    no(run(c, world), 409, "PROPERTY_SWITCH_OFF")  # asking starts nothing
    no(confirm(c, MAIN, "admin"), 403, "SELF_APPROVAL")
    no(confirm(c, MAIN, "author"), 403, "CLIENT_ADMIN_REQUIRED")
    no(confirm(c, MAIN, expected_version=asked["version"] - 1), 409, "VERSION_CONFLICT")
    # the property changes after the request: that review was about another version
    patch(c, MAIN, name="One main again")
    assert prop(c)["switch_request"] is None
    no(confirm(c, MAIN), 409, "NOTHING_ASKED")
    # sent back: it stays off, and the same request is gone
    ok(switch(c, MAIN, content=True))
    assert ok(confirm(c, MAIN, decision="return"))["switches"]["content"] is False
    no(confirm(c, MAIN), 409, "NOTHING_ASKED")
    # the rights are looked at again at the moment of the review
    ok(switch(c, MAIN, content=True))
    v, held = prop(c)["version"], prop(c)["rights"]
    with admin_engine.begin() as a:
        a.execute(text("UPDATE properties SET rights = '{\"basis\": \"unknown\"}' WHERE property_id=:p"), {"p": MAIN})
    e = no(confirm(c, MAIN, expected_version=v), 409, "NOT_READY")
    assert e["details"]["checks"][0]["key"] == "rights" and prop(c)["switches"]["content"] is False
    patch(c, MAIN, rights={k: x for k, x in held.items() if x is not None})
    done = on_again(c, MAIN, content=True, research=True)
    assert done["switches"]["content"] and done["switch_request"] is None
    h = done["history"][0]
    assert (h["event"], h["actor_id"], h["detail"]["asked_by"], h["detail"]["asked_version"]) == ("switch_confirmed", f"{A}-boss", f"{A}-admin", done["version"] - 1)
    assert run(c, world).status_code == 202
    # on and off in one step: off counts at once, on waits
    both = ok(switch(c, MAIN, research=False, seo=True))
    assert (both["switches"]["research"], both["switches"]["seo"], both["switch_request"]["functions"]) == (False, False, ["seo"])
    ok(confirm(c, MAIN, decision="return"))
    on_again(c, MAIN, research=True)


def test_the_person_who_started_waiting_work_loses_the_brand(c, world):
    svc = c.app.state.sandbox
    store = AutomationStore(svc.db, svc.settings)
    ok(c.post(f"{CL}/team", headers=H("admin"), json={"actor_id": f"{A}-author", "display_name": "Author",
                                                      "roles": ["brand_editor", "publisher"], "choose_access": True}), 201)
    acc = ok(c.get(f"{CL}/team/{A}-author/access", headers=H("admin")))
    ok(c.put(f"{CL}/team/{A}-author/access", headers=H("admin"), json={"expected_version": acc["version"], "reason": "one brand",
                                                                      "grants": [{"brand_id": ONE, "role": "full"}]}))
    author = Principal(actor_id=f"{A}-author", roles=frozenset({"brand_editor", "publisher"}), human=True,
                       scope=Scope(tenant_id=A, brand_id=ONE, property_id=None))
    queued, _ = store.start_run(author, A, world["automation"], {"trigger": "manual"}, f"m45-{uuid.uuid4()}", None)
    acc = ok(c.get(f"{CL}/team/{A}-author/access", headers=H("admin")))
    ok(c.put(f"{CL}/team/{A}-author/access", headers=H("admin"), json={"expected_version": acc["version"], "reason": "left", "grants": []}))
    out = store.execute(author, A, queued["run_id"], lambda *a, **k: pytest.fail("the work must not start"))
    assert (out["status"], out["error_code"]) == ("cancelled", "ACCESS_WITHDRAWN")


def test_the_central_brain_asks_the_same_question(c, world):
    ok(switch(c, MAIN, research=False))
    body = {"objective": "Plan the next week of posts", "brand_id": ONE, "platform": "whatsapp", "channel_id": f"{ONE}-whatsapp-1"}
    ok(switch(c, MAIN, content=False))
    r = c.post("/sandbox/v1/brain/executions", headers=H("author"), json=body)
    assert r.status_code != 404, r.text
    no(r, 409, "PROPERTY_SWITCH_OFF")
    on_again(c, MAIN, content=True, research=True)


def test_work_under_way_when_a_function_is_switched_off(c, world):
    """What waits does not start. A real run that has begun is not thrown away: what was ordered is still collected, and its next
    new step is held with the reason, not reported as a defect."""
    from types import SimpleNamespace

    from brain_nexus.agents.central_brain import production_b9c as PB
    from brain_nexus.agents.central_brain.production_b9c_handover import _stopped

    svc = c.app.state.sandbox
    row = {"tenant_id": A, "brand_id": ONE, "property_id": MAIN, "actor_id": f"{A}-boss", "objective": {}}
    assert _stopped(svc, {**row, "status": "PLANNED"}, True) is None
    ok(switch(c, MAIN, content=False))
    for generation in (True, False):
        assert _stopped(svc, {**row, "status": "PLANNED"}, generation)[0] == "PROPERTY_SWITCH_OFF"
    assert _stopped(svc, {**row, "status": "RUNNING"}, True) is None
    assert _stopped(svc, {**row, "status": "RUNNING"}, False)[0] == "PROPERTY_SWITCH_OFF"

    def step_now(status: int, body: dict):
        from brain_nexus.scenarios.api import Api

        def s_research(rec):
            Api(None).ok(status, body, 202)

        s = PB._Stage(1, "research", "Research")
        PB._run_stage(SimpleNamespace(s_research=s_research, req={}), s, {}, None)  # type: ignore[arg-type]
        return s.status, s.reason

    r = c.post("/sandbox/v1/brain/executions", headers=H("author"), json={
        "objective": "Plan the next week of posts", "brand_id": ONE, "platform": "whatsapp", "channel_id": f"{ONE}-whatsapp-1"})
    status, reason = step_now(r.status_code, no(r, 409, "PROPERTY_SWITCH_OFF"))
    assert status == "HELD" and reason.startswith("PROPERTY_SWITCH_OFF: Content production is switched off")
    assert step_now(500, {"error_code": "INTERNAL", "message": "broken"})[0] == "FAILED"
    on_again(c, MAIN, content=True)
    assert _stopped(svc, {**row, "status": "PLANNED"}, True) is None


def test_analysis_and_briefs_are_research_work(c, world):
    asks = (("/sandbox/v1/intelligence/briefs/generate", {"brief_type": "daily", "title": "Today"}),
            ("/sandbox/v1/intelligence/analysis/run", {"window_days": 7}))
    ok(switch(c, MAIN, research=False))
    for path, body in asks:
        no(c.post(f"{path}?brand_id={ONE}", headers=H("author"), json=body), 409, "PROPERTY_SWITCH_OFF")
    on_again(c, MAIN, research=True)
    for path, body in asks:
        assert c.post(f"{path}?brand_id={ONE}", headers=H("author"), json=body).status_code in (200, 201), path


# ---- addresses and ways out ------------------------------------------------------------------------------------------
def test_an_address_counts_only_after_another_person_approved_it(c, world, db):
    from brain_nexus.publishing import destinations as D

    url = f"{P}/{MAIN}/destinations"
    for bad in ("http://example.com/a", "https://user:pw@example.com/", "javascript:alert(1)", "https://example.com:8443/x"):
        assert c.post(url, headers=H("author"), json={"url": bad, "label": "Bad", "purpose": "other"}).status_code == 422, bad
    p = ok(c.post(url, headers=H("author"), json={"url": "https://example.com/shop", "label": "Shop", "purpose": "shop"}), 201)
    d = p["destinations"][0]
    with db.scoped(A) as conn:
        named = conn.execute(text("SELECT display_name FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"),
                             {"t": A, "a": d["proposed_by"]}).scalar()
    assert named and {x["actor_id"]: x["name"] for x in p["people"]}[d["proposed_by"]] == named  # the page writes the name, not the id
    rest = json.dumps({k: v for k, v in p.items() if k != "people"})
    assert all(json.dumps(x["actor_id"]) in rest for x in p["people"])  # nobody else of the team is named
    no(c.post(url, headers=H("admin"), json={"url": "https://example.com/shop", "label": "Shop", "purpose": "shop"}), 409, "DESTINATION_EXISTS")
    no(c.post(url, headers=H("admin"), json={"url": "https://Example.com/shop/?utm_source=x", "label": "Shop", "purpose": "shop"}), 409, "DESTINATION_EXISTS")
    assert d["covers"].startswith("This page only.")

    def refusal(u: str, tenant=A):
        with db.scoped(tenant) as conn:
            return G.destination_refusal(conn, tenant, MAIN, u)

    def left(*urls: str, prop: str | None = MAIN):
        """What the publishing gate still refuses: the same approval counts there, nobody records the page a second time."""
        with db.scoped(A) as conn:
            return D.unregistered(conn, A, ONE, urls, prop)

    assert left("https://example.com/shop") == left("https://example.com/shop", prop=None) == ["https://example.com/shop"]
    assert refusal("https://example.com/shop") == "DESTINATION_NOT_APPROVED"
    say = f"{url}/{d['destination_id']}/decision"
    no(c.post(say, headers=H("author"), json={"expected_version": 0, "decision": "approve"}), 403, "FORBIDDEN")
    ok(c.post(say, headers=H("approver"), json={"expected_version": 0, "decision": "approve"}))
    assert refusal("https://example.com/shop") is None and refusal("https://EXAMPLE.com/shop/?utm_source=x") is None
    for other in ("https://example.com/shopping", "https://example.com/", "https://example.com/shop/book", "https://example.com/shop?a=1", "https://example.com.evil.test/shop", "https://example.com/shop/../x",
                  "http://example.com/shop", "https://example.com/shop/%2e%2e/x"):
        assert refusal(other) is not None, other
    assert refusal("https://example.com/shop", B) == "DESTINATION_NOT_APPROVED"  # not visible to another client
    assert left("https://example.com/shop", "example.com/shop?utm_source=x", "https://example.com/other") == ["https://example.com/other"]
    assert left("https://example.com/shop", prop=None) == []
    with db.scoped(B) as conn:
        assert D.unregistered(conn, B, f"{B}-one", ["https://example.com/shop"]) == ["https://example.com/shop"]
    no(c.post(say, headers=H("approver"), json={"expected_version": 0, "decision": "withdraw"}), 409, "VERSION_CONFLICT")
    ok(c.post(say, headers=H("author"), json={"expected_version": 1, "decision": "withdraw"}))
    assert refusal("https://example.com/shop") == "DESTINATION_NOT_APPROVED"
    assert left("https://example.com/shop") == left("https://example.com/shop", prop=None) == ["https://example.com/shop"]
    # somebody who proposes and may decide still needs another person
    p = ok(c.post(url, headers=H("admin"), json={"url": "https://example.com/book", "label": "Book", "purpose": "booking"}), 201)
    mine = next(x for x in p["destinations"] if x["label"] == "Book")
    no(c.post(f"{url}/{mine['destination_id']}/decision", headers=H("admin"), json={"expected_version": 0, "decision": "approve"}), 403,
       "SELF_APPROVAL")


def test_link_and_search_work_ask_their_own_switch(c, world):
    """Links and calls to action wait for "cta", search checks for "seo". "cta" also depends on an approved address."""
    from brain_nexus.tests.test_cb_b6f_pipeline import DATA

    def ask(path: str, wf: str):
        return c.post(f"/sandbox/v1/{path}/runs", headers=H("author"), json={**DATA[wf], "brand_id": ONE})

    for path, wf in (("journeys", "W15"), ("seo-diagnostics", "W13")):
        no(ask(path, wf), 409, "PROPERTY_SWITCH_OFF")
    no(switch(c, MAIN, cta=True), 409, "NOT_READY")
    book = next(x for x in prop(c)["destinations"] if x["label"] == "Book")
    say = f"{P}/{MAIN}/destinations/{book['destination_id']}/decision"
    ok(c.post(say, headers=H("approver"), json={"expected_version": 0, "decision": "approve"}))
    for path, wf, function in (("journeys", "W15", "cta"), ("seo-diagnostics", "W13", "seo")):
        ok(switch(c, MAIN, **{function: True}))
        no(ask(path, wf), 409, "PROPERTY_SWITCH_OFF")  # asked for, not confirmed yet
        ok(confirm(c, MAIN))
        ok(ask(path, wf), 202)
        ok(switch(c, MAIN, **{function: False}))
        no(ask(path, wf), 409, "PROPERTY_SWITCH_OFF")
    ok(c.post(say, headers=H("author"), json={"expected_version": 1, "decision": "withdraw"}))


def route(c, pid: str, who="admin", **over):
    return c.put(f"{P}/{pid}/routes", headers=H(who), json={"platform": "whatsapp", "format": "whatsapp_text", "action": "publish", **over})


def test_a_way_out_works_only_with_a_connected_account_and_a_confirmed_permission(c, world, db):
    acc = world["account"]["account_id"]

    def out(automatic: bool, fmt="whatsapp_text"):
        with db.scoped(A) as conn:
            return G.route_refusal(conn, A, MAIN, platform="whatsapp", account_id=acc, fmt=fmt, automatic=automatic)

    assert out(False) == ("DENY", "ROUTE_NOT_REGISTERED")
    e = no(switch(c, MAIN, publishing=True), 409, "NOT_READY")
    assert "connected account" in e["message"]
    no(route(c, MAIN, account_id=acc, mode="automatic"), 409, "ROUTE_NOT_VERIFIED")
    no(route(c, MAIN, account_id="nobody"), 404, "ACCOUNT_NOT_FOUND")
    no(route(c, MAIN, "author", account_id=acc), 403, "CLIENT_ADMIN_REQUIRED")
    r = ok(route(c, MAIN, account_id=acc))["routes"][0]
    assert (r["mode"], r["evidence_state"], r["account_connected"]) == ("off", "none", False) and out(False) == ("DENY", "ROUTE_OFF")
    ev = f"{P}/{MAIN}/routes/{r['route_id']}/evidence"
    ok(c.post(ev, headers=H("admin"), json={"expected_version": 0, "step": "declare", "reference": "folder: channel permission"}))
    no(c.post(ev, headers=H("admin"), json={"expected_version": 1, "step": "verify"}), 403, "SELF_APPROVAL")
    no(c.post(ev, headers=H("boss"), json={"expected_version": 1, "step": "verify"}), 409, "ACCOUNT_NOT_CONNECTED")
    for to in ("pending_authorization", "connected_synthetic"):
        a = ok(c.get(f"/sandbox/v1/accounts/{acc}", headers=H("admin")))
        ok(c.post(f"/sandbox/v1/accounts/{acc}/status", headers=H("admin"), json={"status": to, "expected_version": a["version"], "reason": "test"}))
    ok(c.post(ev, headers=H("boss"), json={"expected_version": 1, "step": "verify"}))
    no(route(c, MAIN, account_id=acc, mode="manual", expected_version=1), 409, "VERSION_CONFLICT")
    ok(route(c, MAIN, account_id=acc, mode="manual", expected_version=2))
    assert out(False) is None and out(True) == ("HOLD", "ROUTE_MANUAL_ONLY") and out(False, "channel_update") == ("DENY", "ROUTE_NOT_REGISTERED")
    on_again(c, MAIN, publishing=True)
    ok(route(c, MAIN, account_id=acc, mode="automatic", expected_version=3))
    assert out(True) is None
    # one account, one format, one property
    second = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Side page", "copy_from": MAIN}), 201)
    assert (second["status"], second["routes"], second["destinations"], second["approvers"], second["languages"]) == ("draft", [], [], [], ["en", "hi"])
    assert not any(second["switches"].values())
    pid = second["property_id"]
    r2 = ok(route(c, pid, account_id=acc))["routes"][0]
    ev2 = f"{P}/{pid}/routes/{r2['route_id']}/evidence"
    ok(c.post(ev2, headers=H("admin"), json={"expected_version": 0, "step": "declare", "reference": "the same folder"}))
    ok(c.post(ev2, headers=H("boss"), json={"expected_version": 1, "step": "verify"}))
    no(route(c, pid, account_id=acc, mode="manual", expected_version=2), 409, "ROUTE_COLLISION")
    # a permission that is no longer proven closes the way at once
    ok(c.post(ev, headers=H("boss"), json={"expected_version": 4, "step": "reset"}))
    assert out(False) == ("DENY", "ROUTE_OFF")


def test_the_publishing_gate_obeys_the_switch_and_the_way(c, world, settings, db):
    from brain_nexus.core.contracts import PublishRequest, Route
    from brain_nexus.publishing.gate import PublishGate, PublishOutcome

    acc = world["account"]["account_id"]
    gate = PublishGate(db, settings)
    who = Principal(actor_id=f"{A}-author", roles=frozenset({"publisher"}), human=True, scope=Scope(tenant_id=A, brand_id=ONE, property_id=None))
    req = PublishRequest.model_construct(asset_sha256="a" * 64, approval_id=None, idempotency_key="k", route=Route(
        scope=Scope(tenant_id=A, brand_id=ONE, property_id=MAIN), platform="whatsapp", account_id=acc, format="whatsapp_text"))

    def code():
        with db.scoped(A, ONE) as conn:
            out = gate._common(conn, who, req)
        return out.reason if isinstance(out, PublishOutcome) and hasattr(out, "reason") else out

    assert "ROUTE_OFF" in str(code())
    ok(switch(c, MAIN, publishing=False))
    assert "PROPERTY_SWITCH_OFF" in str(code())


# ---- several brands, generic properties, clients apart -----------------------------------------------------------------
def test_a_generic_property_says_who_runs_it_and_other_clients_see_nothing(c, world):
    g = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Money basics", "kind": "generic", **FILLED}), 201)
    pid = g["property_id"]
    assert pid == f"{ONE}-money-basics" and g["kind"] == "generic"
    ok(switch(c, pid, seo=True, cta=True, website=True))
    missing = {x["key"] for x in ok(c.get(f"{P}/{pid}/dry-run", headers=H("admin")))["checks"] if not x["ok"]}
    assert missing == {"disclosure", "cta", "website"}
    no(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Money basics"}), 409, "PROPERTY_EXISTS")
    for who in ("viewer", "author"):
        assert c.post(f"{CL}/brands/{ONE}/properties", headers=H(who), json={"name": "Mine"}).status_code == 403
    for path in (f"{P}/{pid}", f"{P}/{pid}/dry-run", P, f"{CL}/launch"):
        assert c.get(path, headers=H(f"{B}:admin")).status_code == 403
    own = f"/sandbox/v1/clients/{B}"
    no(c.get(f"{own}/properties/{pid}", headers=H(f"{B}:admin")), 404, "PROPERTY_NOT_FOUND")
    no(c.post(f"{own}/brands/{B}-one/properties", headers=H(f"{B}:admin"), json={"name": "Copy", "copy_from": pid}), 404, "PROPERTY_NOT_FOUND")
    no(c.post(f"{own}/brands/{ONE}/properties", headers=H(f"{B}:admin"), json={"name": "Copy"}), 404, "NOT_FOUND")
    ok(step(c, pid, "archive"))
    no(switch(c, pid, seo=False), 409, "PROPERTY_ARCHIVED")


def test_a_false_statement_about_who_runs_it_is_held_and_an_unclear_one_goes_to_a_person(c, world):
    """G46-03: what is said is compared with the client, the brand and its people; nobody guesses what cannot be compared."""
    pid = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "First salary", "kind": "generic", **FILLED}), 201)["property_id"]
    ok(switch(c, pid, content=True))

    def write(said: str, **over):
        return c.patch(f"{P}/{pid}", headers=H("admin"), json={"expected_version": prop(c, pid)["version"],
                                                              "identity": {**FILLED["identity"], "disclosure": said}, **over})

    def rehearsal():
        d = ok(c.get(f"{P}/{pid}/dry-run", headers=H("admin")))
        return d, next(x for x in d["checks"] if x["key"] == "affiliation")

    brand = prop(c, pid)["brand_name"]
    for said, why in (("Run by Northwind Traders Ltd.", "Northwind Traders Ltd is not on record for it"), ("Not affiliated with any company.", "A connection that exists is not denied"),
                      (f"This page is not connected to {brand}.", "A connection that exists is not denied")):
        ok(write(said))
        d, point = rehearsal()
        assert not point["ok"] and not d["ready"] and why in point["detail"] and said.rstrip(".") in point["detail"], point
        assert why in no(step(c, pid, "request"), 409, "NOT_READY")["message"]
    ok(write(FILLED["identity"]["description"], name="Official Northwind Page"))  # the name says it too
    assert "The name says" in rehearsal()[1]["detail"] and not rehearsal()[1]["ok"]
    ok(write(f"Run by {brand}.", name="First salary"))
    d, point = rehearsal()
    assert point["ok"] and d["ready"] and d["to_confirm"] is None

    ok(write("Run by our team, in partnership with Northwind."))  # nothing on record to compare it with
    d, point = rehearsal()
    assert point["ok"] and d["ready"] and "cannot be compared" in d["to_confirm"]
    ok(step(c, pid, "request"))
    assert "Northwind" in no(step(c, pid, "activate", "boss"), 409, "AFFILIATION_UNCONFIRMED")["message"]
    yes = {"step": "activate", "reason": "I called them", "confirms_who_runs_it": True}
    no(c.post(f"{P}/{pid}/status", headers=H("admin"), json={**yes, "expected_version": prop(c, pid)["version"]}), 403, "SELF_APPROVAL")
    on = ok(c.post(f"{P}/{pid}/status", headers=H("boss"), json={**yes, "expected_version": prop(c, pid)["version"]}))
    done = next(x for x in on["history"] if x["event"] == "activated")
    assert on["status"] == "active" and "Northwind" in " ".join(done["detail"]["confirmed_who_runs_it"]) and done["actor_id"] == f"{A}-boss"

    no(write("Run by Northwind Traders Ltd."), 409, "AFFILIATION_CONTRADICTS")  # at work it does not change to such words
    no(write("Sponsored by Northwind."), 409, "AFFILIATION_UNCONFIRMED")
    ok(write("Run by our team, in partnership with Northwind.", languages=["en"]))  # the confirmed words stay possible
    ok(write(f"Run by {brand}."))
    ok(step(c, pid, "archive"))


def test_a_page_about_a_neighbouring_subject_goes_the_whole_way(c, db, world, admin_engine):
    """TR01-01: named and set up, activated by a second person, planned for in the calendar, written for its own people, in the download."""
    new = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Kitchen tools", "kind": "adjacent", **FILLED}), 201)
    pid = new["property_id"]
    assert new["kind"] == "adjacent"
    assert next(x for x in ok(c.get(f"{CL}/launch", headers=H("admin")))["properties"] if x["property_id"] == pid)["kind"] == "adjacent"
    ok(switch(c, pid, content=True))

    def missing() -> set[str]:
        return {x["key"] for x in ok(c.get(f"{P}/{pid}/dry-run", headers=H("admin")))["checks"] if not x["ok"]}

    assert missing() == {"disclosure", "subject"}
    assert no(step(c, pid, "request"), 409, "NOT_READY")["details"]["checks"]
    who = {**FILLED["identity"], "audience": "People who cook at home", "niche": "Tools for the kitchen", "disclosure": f"Run by {new['brand_name']}."}
    ok(c.patch(f"{P}/{pid}", headers=H("admin"), json={"expected_version": prop(c, pid)["version"], "identity": who}))
    assert missing() == set()

    cal, day = "/sandbox/v1/calendar", (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()

    def plan(slot: str, **over):
        return c.post(f"{cal}/entries", headers=H("author"), json={"brand_id": ONE, "channel_id": f"{ONE}-whatsapp-1", "planned_date": day,
                                                                   "slot_local": slot, "timezone": "UTC", "topic": "How to choose a kitchen knife", **over})

    page = next(x for x in ok(c.get(f"{cal}/config", headers=H("author"), params={"brand_id": ONE}))["pages"] if x["property_id"] == pid)
    assert (page["name"], page["kind"], page["status"]) == ("Kitchen tools", "adjacent", "draft")
    entry = ok(plan("09:00", property_id=pid), 201)["entry_id"]
    seen = next(x for x in ok(c.get(f"{cal}/entries", headers=H("author"), params={"brand_id": ONE, "start": day, "end": day}))["items"] if x["entry_id"] == entry)
    assert (seen["property_id"], seen["property_name"], seen["property_kind"]) == (pid, "Kitchen tools", "adjacent")
    no(plan("12:00", property_id=f"{B}-one-main"), 404, "PROPERTY_NOT_FOUND")
    no(c.post(f"{cal}/entries/{entry}/generate", headers=H("author")), 409, "PROPERTY_NOT_ACTIVE")  # planned, but nothing is written before two people said yes

    ok(step(c, pid, "request"))
    no(step(c, pid, "activate"), 403, "SELF_APPROVAL")
    assert ok(step(c, pid, "activate", "boss"))["status"] == "active"
    ran = ok(c.post(f"{cal}/entries/{entry}/generate", headers=H("author")), 202)["execution"]["execution_id"]
    with db.scoped(A, ONE) as conn:
        made = conn.execute(text("SELECT property_id, context FROM brain_executions WHERE execution_id::text = :e"), {"e": ran}).mappings().one()
    voice = next(i["value"] for i in made["context"]["items"] if i["key"] == "client_voice")
    assert made["property_id"] == pid and (voice["settings"]["audience"], voice["sources"]["audience"]) == ("People who cook at home", "the page or channel")

    sheet = c.get(f"{CL}/export?what=properties", headers=H("admin"))
    assert next(x for x in sheet.text.splitlines() if "Kitchen tools" in x).split(",")[2].strip('"') == "neighbouring subject"
    no(c.get(f"/sandbox/v1/clients/{B}/properties/{pid}", headers=H(f"{B}:admin")), 404, "PROPERTY_NOT_FOUND")  # the wall between clients is the same
    assert c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Something else", "kind": "sideways"}).status_code == 422
    with pytest.raises(IntegrityError, match="properties_kind_check"), admin_engine.begin() as conn:
        conn.execute(text("UPDATE properties SET kind = 'sideways' WHERE property_id = :p"), {"p": pid})
    ok(step(c, pid, "archive"))
    no(plan("15:00", property_id=pid), 404, "PROPERTY_NOT_FOUND")


def test_a_suspended_client_can_still_switch_things_off(c, world):
    other = f"/sandbox/v1/clients/{B}"
    pid = f"{B}-one-main"
    url = f"{other}/properties/{pid}"

    def sw(on: bool):
        v = ok(c.get(url, headers=H(f"{B}:admin")))["version"]
        return c.put(f"{url}/switches", headers=H(f"{B}:admin"), json={"expected_version": v, "switches": {"content": on}, "reason": "agreed"})

    ok(sw(True))
    cv = ok(c.get(other, headers=H("padmin")))["version"]
    ok(c.post(f"/sandbox/v1/platform/clients/{B}/status", headers=H("padmin"), json={"status": "suspended", "reason": "test", "expected_version": cv}))
    ok(sw(False))
    no(sw(True), 403, "CLIENT_SUSPENDED")


# ---- an approved onboarding becomes records (UI 07) ----------------------------------------------------------------------
def _approved(mode="existing_brand", name=None, eid=None):
    return {"tenant_id": A, "brand_id": ONE, "execution_id": eid or uuid.uuid4(), "actor_id": f"{A}-author",
            "objective": {"onboarding": {"jurisdiction": "IN", "knowledge": [{"rights": "owned"}, {"rights": "licensed"}]}},
            "result": {"universe": {"mode": mode, "brand_name": "One", "proposed_brand_name": name, "niche": "budgeting", "regulated": False,
                                    "description": "Plain budgeting help", "commercial_destination": {"value": "https://example.com/new"},
                                    "objectives": [{"metric": "approved posts", "target": 5, "unit": "posts", "horizon_days": 30}]},
                       "memory": {"preferences": {"languages": ["en"], "tone_words": ["calm"]}, "proposed_items": []}}}


def test_an_approved_onboarding_writes_a_draft_property_with_regions_and_rights_once(c, world, db, settings):
    row = _approved()
    out = onboarding_records.create(db, settings, row, f"{A}-approver")
    assert out["created"] is True, out
    p = prop(c, out["property_id"])
    assert (p["status"], p["regions"], p["languages"], p["rights"]["basis"], p["goals"][0]["days"]) == ("draft", ["IN"], ["en"], "mixed", 30)
    assert not any(p["switches"].values()) and [d["state"] for d in p["destinations"]] == ["proposed"]
    again = onboarding_records.create(db, settings, row, f"{A}-approver")
    assert again["created"] is False and again["property_id"] == out["property_id"]
    # a new brand, within the limit of the client; the next one over the limit is refused and says so
    new = onboarding_records.create(db, settings, _approved("new_brand_proposal", "Fresh Start"), f"{A}-approver")
    assert new["created"] is True and new["brand_id"] == f"{A}-fresh-start"
    assert prop(c, new["property_id"])["regions"] == ["IN"]
    made = {x["property_id"]: x["from_form"] for x in ok(c.get(f"{CL}/launch", headers=H("admin")))["properties"]}
    assert made[new["property_id"]] and made[out["property_id"]] == str(row["execution_id"])
    onboarding_records.create(db, settings, _approved("new_brand_proposal", "Third"), f"{A}-approver")
    onboarding_records.create(db, settings, _approved("new_brand_proposal", "Fourth"), f"{A}-approver")
    over = onboarding_records.create(db, settings, _approved("new_brand_proposal", "Fifth"), f"{A}-approver")
    assert (over["created"], over["code"]) == (False, "LIMIT_EXCEEDED")


# ---- the database -------------------------------------------------------------------------------------------------------
def test_the_database_keeps_identity_history_and_defaults(c, world, db, admin_engine):
    for sql in ("UPDATE property_events SET event='x'", "DELETE FROM property_events", "UPDATE properties SET carried_over=true",
                "DELETE FROM properties"):
        with pytest.raises(DBAPIError), db.scoped(A) as conn:
            conn.execute(text(sql))
    with pytest.raises(IntegrityError), db.scoped(A) as conn:  # working without a confirmed permission
        conn.execute(text("UPDATE property_routes SET mode='automatic' WHERE evidence_state <> 'verified'"))


def test_0067_down_and_up_and_a_refusal_while_records_exist(c, world, admin_engine, settings, request):
    from brain_nexus.infra import bootstrap
    from brain_nexus.tests.test_m40r_migration_0040 import _alembic

    request.getfixturevalue("downgradable")  # without the rows of other files: here one record of this migration has to be what stops it
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO property_events (tenant_id, brand_id, property_id, event, actor_id, version) SELECT tenant_id, brand_id, property_id,"
                          " 'm45-0067', 'test', 1 FROM properties LIMIT 1"))
    with pytest.raises(RuntimeError, match="downgrade refused"):
        _alembic("downgrade", "0067_brand_access-1")
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        assert conn.execute(text("DELETE FROM property_events WHERE event = 'm45-0067'")).rowcount == 1
    try:
        _alembic("downgrade", "0067_brand_access-1")
        with admin_engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('member_access_grants'), (SELECT count(*) FROM pg_policy WHERE polname ="
                                     " 'access_scope')")).one() == (None, 0)
    finally:
        bootstrap.migrate(settings)
    with admin_engine.connect() as conn:  # brands that worked before go on; a property made later starts closed
        assert conn.execute(text("SELECT bool_and(status = 'active' AND carried_over AND switches->>'content' = 'true') FROM properties")).scalar()
        walls = "SELECT bool_and(relforcerowsecurity) FROM pg_class WHERE relname IN ('brands', 'properties', 'client_team_members', 'property_events')"
        assert conn.execute(text(walls)).scalar()
        assert conn.execute(text("SELECT count(*) FROM brands b WHERE NOT EXISTS (SELECT 1 FROM properties p WHERE p.brand_id=b.brand_id)")).scalar() == 0
        assert conn.execute(text("SELECT column_default FROM information_schema.columns WHERE table_name='properties' AND"
                                 " column_name='status'")).scalar().startswith("'draft'")
    assert access_grants.ROLES
