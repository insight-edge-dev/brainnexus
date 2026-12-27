"""Mission 45 (T41): the whole way of a new client that applies by itself, as in the product: application, a person who decides,
launch steps, dry run, a second administrator, trial credits and the first piece. Nothing on this way publishes anything.

The people sign in with the keys of the test; accepting an invitation with a real sign-in is ``test_m39_onboarding.py``. One
invented company, example prices, the simulated engine only."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import approve_waiting
from brain_nexus.tests.m41lg_support import FOREX, authorize_category

OP, CID = "platform-operator", "example-journey-works"
BRAND, M = f"{CID}-main", 1_000_000
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "boss", "author", "approver", "writer")}
TABLE = {TOK["padmin"]: {"actor_id": "m45s-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
         TOK["admin"]: {"actor_id": f"{CID}-admin", "roles": ["tenant_admin"], "tenant_id": CID, "human": True},
         TOK["boss"]: {"actor_id": f"{CID}-boss", "roles": ["tenant_admin"], "tenant_id": CID, "human": True},
         TOK["author"]: {"actor_id": f"{CID}-author", "roles": ["brand_editor", "publisher"], "tenant_id": CID, "brand_id": BRAND, "human": True},
         TOK["approver"]: {"actor_id": f"{CID}-approver", "roles": ["sandbox_approver"], "tenant_id": CID, "brand_id": BRAND, "human": True},
         TOK["writer"]: {"actor_id": f"{CID}-writer", "roles": ["viewer"], "tenant_id": CID, "brand_id": BRAND, "human": True}}
MY, X = "/sandbox/v1", "/sandbox/v1/platform/commercial"
NAMED = {"person_name": "Example Person", "reason": "an example of this test"}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45s-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:700]
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, as_in_production):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45s-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    mp.setenv("BN_SELF_SERVICE_SIGNUP", "1")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def test_an_applicant_launches_step_by_step_and_nothing_starts_before_two_people_agreed(c, admin_engine, db, settings):
    # an example price and a plan with a trial, open for applications
    ok(c.put(f"{MY}/platform/plans", headers=H("padmin"), json={"plan_id": "m45s-plan", "name": "Example journey plan", "limits": {
        "max_brands": 2, "max_accounts": 2, "max_automations": 2, "max_concurrent_runs": 2}, "expected_version": None}))
    ok(c.post(f"{X}/plans/m45s-plan/terms", headers=H("padmin"), json={**NAMED, "status": "EXAMPLE", "expected_version": 0, "terms": {
        "credits_month_microcredits": 20 * M, "credits_year_microcredits": 200 * M, "trial_days": 7, "trial_microcredits": 10 * M}}), 201)
    known = ok(c.get(f"{X}/prices", headers=H("padmin")))["items"]
    ok(c.post(f"{X}/prices", headers=H("padmin"), json={**NAMED, "status": "EXAMPLE", "expected_version": max([x["version"] for x in known], default=0),
                                                        "credit_price_micropaisa": 900 * M, "charges": {"whatsapp": 3 * M, "static": 6 * M, "carousel": 9 * M, "shorts": 30 * M, "longform": 90 * M}}), 201)
    approve_waiting(db, settings)

    # the application; only a person makes a client of it
    sent = ok(c.post(f"{MY}/sign-up", json={
        "company": "Example Journey Works", "contact_name": "Example Person", "contact_email": "journey@example.com", "brand_name": "Journey",
        "about": "An invented school that explains how currency markets work.", "language": "en", "timezone": "UTC", "platforms": ["whatsapp"], "plan_id": "m45s-plan",
        "words_to_use": ["clear"], "words_to_avoid": ["guaranteed"], "proof": "We answer from the address of the account.", "agreed": True}), 201)
    item = next(i for i in ok(c.get(f"{X}/applications", headers=H("padmin")))["items"] if i["request_id"] == sent["request_id"])
    assert item["suggested_client_id"] == CID
    done = ok(c.post(f"{X}/applications/{sent['request_id']}", headers=H("padmin"), json={**NAMED, "approve": True, "client_id": CID, "accounts_proved": True}))
    assert done["invitation"]["token"]

    # everything is a draft with every switch off: the launch page names what is missing
    launch = ok(c.get(f"{MY}/clients/{CID}/launch", headers=H("admin")))
    assert launch["client_status"] == "onboarding" and [b["brand_id"] for b in launch["brands"]] == [BRAND] and len(launch["properties"]) == 1
    pid = launch["properties"][0]["property_id"]
    prop, team = f"{MY}/clients/{CID}/properties/{pid}", f"{MY}/clients/{CID}/team"
    assert launch["properties"][0]["status"] == "draft" and {"identity", "goals", "approvers", "rights"} <= set(launch["properties"][0]["missing"])

    def version() -> int:
        return ok(c.get(prop, headers=H("admin")))["version"]

    def begin(topic: str, days: int = 9):
        return c.post(f"{MY}/production/runs", headers=H("author"), json={"brand_id": BRAND, "property_id": pid, "pipeline": "whatsapp", "topic": topic,
                                                                         "planned_date": (date.today() + timedelta(days=days)).isoformat()})

    def step(what: str, who: str):
        return c.post(f"{prop}/status", headers=H(who), json={"expected_version": version(), "step": what, "reason": "agreed with everybody"})

    no(begin("Position sizing for forex beginners"), 403, "CLIENT_ONBOARDING")
    no(step("request", "admin"), 409, "NOT_READY")
    ok(c.post(team, headers=H("admin"), json={"actor_id": f"{CID}-approver", "display_name": "Approver", "roles": ["sandbox_approver"], "brand_id": BRAND}), 201)
    ok(c.patch(prop, headers=H("admin"), json={
        "expected_version": version(), "identity": {"description": "Plain lessons about risk", "audience": "Beginners", "tone": "calm"},
        "languages": ["en"], "regions": ["IN"], "goals": [{"metric": "approved posts", "target": 5, "unit": "posts", "days": 30, "owner": f"{CID}-approver",
                                                             "due_on": (date.today() + timedelta(days=30)).isoformat()}],
        "rights": {"basis": "owned", "holder": "The client"}, "approvers": [f"{CID}-approver"]}))
    ok(c.put(f"{prop}/switches", headers=H("admin"), json={"expected_version": version(), "switches": {"content": True, "research": True}, "reason": "agreed"}))
    dry = ok(c.get(f"{prop}/dry-run", headers=H("admin")))
    assert dry["ready"] is True and dry["changed_anything"] is False
    ok(step("request", "admin"))
    no(step("activate", "admin"), 403, "SELF_APPROVAL")
    # the operator opens the client: that alone starts nothing, the property still waits for a second administrator
    now = ok(c.get(f"{MY}/clients/{CID}", headers=H("padmin")))
    ok(c.post(f"{MY}/platform/clients/{CID}/status", headers=H("padmin"), json={"status": "active", "reason": "launch is complete", "expected_version": now["version"]}))
    no(begin("Position sizing for forex beginners"), 409, "PROPERTY_NOT_ACTIVE")
    assert ok(step("activate", "boss"))["status"] == "active"

    # the subject of the client: the page of the brand names it as open until the operator allows one and the client chooses it
    def subject() -> str:
        return next(i for i in ok(c.get(f"{MY}/clients/{CID}/brands/{BRAND}/basics", headers=H("admin")))["items"] if i["key"] == "niche")["state"]

    assert subject() == "open"
    authorize_category(c, H("padmin"), CID, FOREX)
    niches = f"{MY}/clients/{CID}/brands/{BRAND}/niches"
    node = ok(c.get(f"{MY}/clients/{CID}/taxonomy", headers=H("admin")))["authorizations"][0]["node_id"]
    ok(c.put(niches, headers=H("admin"), json={"node_ids": [node], "primary_node_id": node}))
    assert subject() == "set"

    # the operator starts the trial. Without approved knowledge the first piece is held, and its credits come back
    ok(c.post(f"{X}/clients/{CID}/subscription", headers=H("padmin"), json={
        "plan_id": "m45s-plan", "billing_period": "month", "with_trial": True, "reason": "an example of this test"}), 201)

    def credits() -> tuple[int, int]:
        mine = ok(c.get(f"{MY}/my-plan", headers=H("admin")))
        assert mine["subscription"]["state"] == "trial"
        return mine["credits"]["available_microcredits"], mine["credits"]["held_microcredits"]

    def stops(run: dict) -> list:
        return [(s["key"], s["status"], s["reason"]) for s in run["stages"] if s["status"] not in ("PASS", "WAITING")]

    held = ok(begin("Position sizing for forex beginners"), 202)
    assert held["run_status"] == "COMPLETED_WITH_HOLDS" and "approved knowledge" in str(stops(held)), stops(held)
    assert credits() == (10 * M, 0)

    # what the brand knows: items of its editor, and a text that somebody else reads before it counts
    for i, (title, content) in enumerate(inprocess.FULLER):
        ok(c.post(f"{MY}/knowledge/items", headers=H("author"), json={
            "brand_id": BRAND, "kind": "knowledge", "title": title, "content": content, "source_ref": f"synthetic:m45s#{i}", "topic": "forex position sizing"}), 201)
        doc = ok(c.post(f"{MY}/knowledge/documents", headers=H("writer"), json={
            "brand_id": BRAND, "title": title, "content": content, "source_ref": f"synthetic:m45s:doc#{i}", "domain": "financial", "topic": "forex position sizing"}), 201)
        for chunk in doc["chunk_ids"]:
            ok(c.post(f"{MY}/knowledge/chunks/{chunk}/review", headers=H("author"), json={"brand_id": BRAND, "decision": "APPROVED", "note": "read by another person"}))
    run = ok(begin("Position sizing in forex trading", 16), 202)
    assert run["run_status"] == "AWAITING_APPROVAL", stops(run)  # the finished piece waits for a person
    assert credits() == (7 * M, 3 * M)
    with admin_engine.connect() as conn:
        for t in ("publication_jobs", "automations", "social_accounts"):  # nothing was published, connected or set to run by itself
            assert conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": CID}).scalar_one() == 0, t
