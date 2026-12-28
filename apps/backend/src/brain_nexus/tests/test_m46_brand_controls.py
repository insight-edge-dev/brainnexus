"""Mission 46: what stops, starts, continues or sets something for a whole brand is for people of the whole brand or the platform. Somebody
limited to one property holds every role here and is still refused, with the reason; nothing changes and the refusal is in the audit chain.
API over a throwaway DB; everything is synthetic."""

from __future__ import annotations

import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import WHOLE_BRAND
from brain_nexus.scenarios import inprocess

A = "m46bc"
ONE, S = f"{A}-one", "/sandbox/v1"
MAIN = f"{ONE}-main"
EVERY = ["tenant_admin", "publisher", "brand_editor", "sandbox_approver"]
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "whole", "page")}
TABLE = {
    TOK["padmin"]: {"actor_id": f"{A}-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
    TOK["admin"]: {"actor_id": f"{A}-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["whole"]: {"actor_id": f"{A}-whole", "roles": EVERY, "tenant_id": A, "brand_id": ONE, "human": True},
    TOK["page"]: {"actor_id": f"{A}-page", "roles": EVERY, "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True}}
X, KEY = str(uuid.UUID(int=46)), "a" * 64  # an id that nothing has: the person is asked about before the record is looked for
B = {"brand_id": ONE}
NOTE = {**B, "note": "a synthetic reason"}
WHY = {**B, "reason": "a synthetic reason"}
GUIDE = {"node_id": X, "brand_id": ONE, "audience": "Beginners"}
STRATEGY = {"goals": ["More people know the basics"], "audience": "Beginners", "pillars": [{"name": "Basics", "share": 100, "words": ["basics"]}],
            "channels": [{"platform": "youtube", "formats": ["youtube_short"], "posts_per_week": 2}], "languages": ["en"]}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"{A}-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        cr = ok(client.post(f"{S}/platform/clients", headers=H("padmin"), json={
            "tenant_id": A, "display_name": f"{A} (synthetic)", "max_brands": 4, "max_accounts": 20, "max_automations": 20, "brands": [{"brand_id": ONE, "name": ONE}]}), 201)
        ok(client.post(f"{S}/platform/clients/{A}/status", headers=H("padmin"), json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        yield client
    mp.undo()


CONTROLS = {
    "take the brand over": ("POST", "/automations/takeovers/{b}/take", {"reason": "a synthetic reason"}),
    "hand the brand back": ("POST", "/automations/takeovers/{b}/release", {"expected_fence": 999}),
    "start what is due": ("POST", "/automations/scheduler/tick", {"execute": False}),
    "repair the timetable": ("POST", "/automations/scheduler/reconcile", None),
    "plan a comparison": ("POST", "/learning/experiments", {
        **B, "account_id": "none", "format": "youtube_short", "question": "Which opening is watched longer?", "variable": "opening", "version_a": "Open with a question",
        "version_b": "Open with a number", "metric": "views", "window_days": 7, "pieces_per_version": 20}),
    "approve a comparison": ("POST", "/learning/experiments/{x}/approve", NOTE),
    "stop a comparison": ("POST", "/learning/experiments/{x}/stop", NOTE),
    "put a piece into a comparison": ("POST", "/learning/experiments/{x}/pieces", {**B, "job_id": X}),
    "put a comparison forward": ("POST", "/learning/experiments/{x}/promote", NOTE),
    "decide about a season": ("POST", "/planning/entries/{x}/decision", {**NOTE, "decision": "approved"}),
    "withdraw a season": ("POST", "/planning/entries/{x}/decision", {**NOTE, "decision": "withdrawn"}),
    "approve a learning": ("POST", "/learning/proposals/{x}/approve", WHY),
    "use a learning": ("POST", "/learning/proposals/{x}/activate", WHY),
    "take a learning back": ("POST", "/learning/proposals/{x}/rollback", WHY),
    "refuse a learning": ("POST", "/learning/proposals/{x}/reject", WHY),
    "try a weighting": ("POST", "/learning/canaries", {**B, "proposal_id": X}),
    "stop a try": ("POST", "/learning/canaries/{x}/stop", WHY),
    "figures of a try": ("POST", "/learning/canaries/{x}/samples", {**B, "samples": [{"unit": "u1", "quality": 0.5}]}),
    "close a warning": ("POST", "/learning/drift/alerts/{x}/acknowledge", NOTE),
    "set a finding aside": ("POST", "/learning/insights/set-aside", {**WHY, "insight_key": KEY}),
    "try an instruction": ("POST", "/prompts/trials", {**WHY, "execution_id": X, "share": 20}),
    "stop a trial": ("POST", "/prompts/trials/{x}/stop", NOTE),
    "resume a trial": ("POST", "/prompts/trials/{x}/resume", NOTE),
    "propose a trial": ("POST", "/prompts/trials/{x}/propose", NOTE),
    "decide about a trial": ("POST", "/prompts/trials/{x}/decision", {**NOTE, "accept": True}),
    "take an instruction back": ("POST", "/prompts/releases/{x}/rollback", {"reason": "a synthetic reason"}),
    "change the rules": ("POST", "/policy/changes", {**B, "kind": "manual_review", "summary": "A synthetic rule", "source_ref": "test",
                                                    "rules": [{"rule": "prohibited_phrase", "value": "sure thing 46"}]}),
    "write the strategy": ("PUT", "/content-strategy/draft", {**B, "strategy": STRATEGY}),
    "submit the strategy": ("POST", "/content-strategy/{x}/submit", B),
    "decide about the strategy": ("POST", "/content-strategy/{x}/decision", {**B, "approve": True}),
    "withdraw the strategy": ("POST", "/content-strategy/{x}/withdraw", B),
    "set a quality limit": ("POST", "/quality/limits", {**WHY, "content_type": "youtube_short", "platform": "youtube", "language": "en", "min_scores": None, "name": "Asha"}),
    "adopt a rubric": ("POST", "/quality/rubrics", {**B, "content_type": "youtube_short", "criteria": [
        {"key": k, "label": k.title(), "question": "Is it as it should be?", "low": "no", "high": "yes"} for k in ("clear", "true")]}),
    "decide about a reference": ("POST", "/creative/references/{x}/decision", {**WHY, "verdict": "approved"}),
    "describe a reference": ("POST", "/creative/references/{x}/characteristics", {**B, "recorded": {}}),
    "archive a reference": ("POST", "/creative/references/{x}/archive", B),
    "add a source": ("POST", "/intelligence/sources?brand_id={b}", {"source_type": "manual_entry", "name": "Synthetic source"}),
    "pause a source": ("PATCH", "/intelligence/sources/{x}?brand_id={b}", {"status": "paused"}),
    "approve the address of a feed": ("POST", "/intelligence/sources/{x}/feed-approval?brand_id={b}", {"url": "https://news.example.org/feed.xml"}),
    "end a source": ("POST", "/intelligence/sources/{x}/revoke?brand_id={b}&reason=synthetic", None),
    "repair the timetable of the sources": ("POST", "/intelligence/schedules/reconcile?brand_id={b}", None),
    "delete what is out of date": ("POST", "/intelligence/retention/apply?brand_id={b}", None),
    "make a finding knowledge": ("POST", "/intelligence/items/{x}/promote?brand_id={b}", None),
    "change a competitor": ("PATCH", "/intelligence/competitors/{x}?brand_id={b}", {"status": "archived"}),
    "remove a competitor": ("DELETE", "/intelligence/competitors/{x}?brand_id={b}", None),
    "end files past their date": ("POST", "/creative/lifecycle/expire", B),
    "sweep the files": ("POST", "/creative/lifecycle/sweep", B),
    "withdraw files without rights": ("POST", "/creative/production/artifacts/revocation-sweep", B),
    "confirm the right to search figures": ("POST", "/search-figures/{x}/decision", {"confirm": True, "note": "a synthetic reason"}),
    "ask for search figures": ("POST", "/search-figures/{x}/requests", {}),
    "remove search figures": ("POST", "/search-figures/{x}/files/{x}/remove", None),
    "feed the library": ("POST", "/clients/{t}/library", {"title": "Synthetic entry", "text": "A synthetic text for the library.", "brand_id": ONE}),
    "write a subject guide": ("POST", "/clients/{t}/library/guides", GUIDE),
    "write about a competitor": ("POST", "/clients/{t}/brands/{b}/competitor-book/competitors", {"name": "Synthetic rival 46"}),
    "stop all real tests": ("POST", "/media/generations/test-mode/stop", {"reason": "a synthetic reason"}),
}


def ask(c, name: str, who: str):
    method, path, body = CONTROLS[name]
    return c.request(method, S + path.replace("{t}", A).replace("{b}", ONE).replace("{x}", X), headers=H(who), json=body)


def refusals(admin_engine) -> list[dict]:
    with admin_engine.connect() as x:
        return [r[0] for r in x.execute(text("SELECT event FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' = 'access.whole_brand_refused'"
                                             " ORDER BY chain_index"), {"t": A}).all()]


@pytest.mark.parametrize("name", CONTROLS)
def test_a_control_of_the_whole_brand_is_refused_to_somebody_of_one_property(c, admin_engine, name):
    before = len(refusals(admin_engine))
    r = ask(c, name, "page")
    assert (r.status_code, r.json().get("error_code"), r.json().get("message")) == (403, "SCOPE_DENIED", WHOLE_BRAND), r.text[:400]
    new = refusals(admin_engine)[before:]
    assert len(new) == 1
    env = new[0]["envelope"]
    assert (env["actor_id"], env["brand_id"], env["property_id"], env["status"]) == (f"{A}-page", ONE, MAIN, "rejected")
    r = ask(c, name, "whole")  # the same roles without the limit: whatever is answered, it is not this refusal
    assert r.status_code not in (401, 405, 500), f"{name}: {r.status_code} {r.text[:400]}"
    assert r.status_code != 403 or r.json()["error_code"] == "SIGNED_IN_PERSON_REQUIRED", f"{name}: {r.text[:400]}"  # quality: a real account
    assert len(refusals(admin_engine)) == before + 1


def test_a_takeover_stays_as_it_was_until_somebody_of_the_brand_changes_it(c):
    at = f"{S}/automations/takeovers/{ONE}"
    now = ok(c.get(at, headers=H("page")))  # reading stays
    if now["active"]:
        ok(c.post(f"{at}/release", headers=H("whole"), json={"expected_fence": now["fence"]}))
    before = ok(c.get(at, headers=H("page")))
    assert ask(c, "take the brand over", "page").status_code == 403 and ok(c.get(at, headers=H("page"))) == before
    taken = ok(c.post(f"{at}/take", headers=H("admin"), json={"reason": "a synthetic reason"}))
    assert taken["active"] and taken["fence"] == before["fence"] + 1
    r = c.post(f"{at}/release", headers=H("page"), json={"expected_fence": taken["fence"]})
    assert r.status_code == 403 and ok(c.get(at, headers=H("page")))["active"]
    assert ok(c.post(f"{at}/release", headers=H("whole"), json={"expected_fence": taken["fence"]}))["active"] is False


def test_the_switches_of_the_brand_and_the_stop_of_the_platform_were_closed_before(c):
    """The settings and the status of a brand need an administrator of the whole client, its switches and the stop of all work the platform."""
    brand = ok(c.get(f"{S}/clients/{A}/brands/{ONE}", headers=H("admin")))
    change = {"status": "paused", "expected_version": brand["version"]}
    assert c.patch(f"{S}/clients/{A}/brands/{ONE}", headers=H("page"), json=change).json()["error_code"] == "ADMIN_SCOPE_REQUIRED"
    stop = {"level": "brand", "tenant_id": A, "brand_id": ONE, "reason": "a synthetic reason", "confirm": ONE}
    assert c.post(f"{S}/work/stops", headers=H("page"), json=stop).json()["error_code"] == "PLATFORM_ADMIN_REQUIRED"
    toggle = {"tenant_id": A, "brand_id": ONE, "scope_kind": "platform", "scope_key": "youtube", "requested": "OFF", "reason": "a synthetic reason"}
    assert c.post(f"{S}/owner-toggles", headers=H("page"), json=toggle).status_code == 403
    kill = {"scope": "tenant", "engaged": True, "reason": "a synthetic reason"}
    assert c.post(f"{S}/whatsapp/kill-switch", headers=H("page"), json=kill).status_code == 403
    made = ok(c.post(f"{S}/work/stops", headers=H("padmin"), json=stop), 201)
    assert c.post(f"{S}/work/stops/{made['pause_id']}/end", headers=H("page"), json={"reason": "a synthetic reason"}).status_code == 403
    ok(c.post(f"{S}/work/stops/{made['pause_id']}/end", headers=H("padmin"), json={"reason": "a synthetic reason"}))
    brand = ok(c.patch(f"{S}/clients/{A}/brands/{ONE}", headers=H("admin"), json=change))
    ok(c.patch(f"{S}/clients/{A}/brands/{ONE}", headers=H("admin"), json={"status": "active", "expected_version": brand["version"]}))


def test_what_somebody_of_one_property_reads_says_that_it_is_not_theirs(c):
    for who, may in (("page", False), ("whole", True)):
        o = ok(c.get(f"{S}/content-strategy", headers=H(who), params=B))
        r = ok(c.get(f"{S}/creative/references", headers=H(who), params=B))
        assert o["can_write"] is may and r["may_decide"] is may
