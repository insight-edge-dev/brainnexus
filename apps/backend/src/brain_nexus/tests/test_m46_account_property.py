"""Mission 46: the property an account belongs to. The publishing gate refuses an account without one, so a person chooses it: one of the
same brand that is in use. Not while a publication waits that was approved for the present one, and not while another property still
works through the account. API over a throwaway DB; everything is synthetic."""

from __future__ import annotations

import hashlib
import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess

A, B = "m46ap", "m46aq"
ONE, TWO = f"{A}-one", f"{A}-two"
MAIN = f"{ONE}-main"
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "author", "page", "other")}
TABLE = {
    TOK["padmin"]: {"actor_id": "m46ap-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
    TOK["admin"]: {"actor_id": "m46ap-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["author"]: {"actor_id": "m46ap-author", "roles": ["brand_editor"], "tenant_id": A, "brand_id": ONE, "human": True},
    TOK["page"]: {"actor_id": "m46ap-page", "roles": ["publisher"], "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True},
    TOK["other"]: {"actor_id": "m46aq-admin", "roles": ["tenant_admin"], "tenant_id": B, "human": True}}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46ap-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:700]
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid, brands in ((A, (ONE, TWO)), (B, (f"{B}-one",))):
            cr = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"{cid} (synthetic)", "max_brands": 4, "brands": [{"brand_id": b, "name": b} for b in brands]}), 201)
            ok(client.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                           json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        yield client


@pytest.fixture(scope="module")
def second(c):
    return ok(c.post(f"/sandbox/v1/clients/{A}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Second page", "kind": "branded"}), 201)["property_id"]


def add(c, who="admin", **kw):
    return c.post("/sandbox/v1/accounts", headers=H(who), json={
        "brand_id": ONE, "platform": "youtube", "handle": f"@{uuid.uuid4().hex[:8]}", "display_name": "A channel", **kw})


def give(c, a: dict, prop: str | None, who="admin"):
    now = ok(c.get(f"/sandbox/v1/accounts/{a['account_id']}", headers=H("admin")))
    return c.patch(f"/sandbox/v1/accounts/{a['account_id']}", headers=H(who), json={"expected_version": now["version"], "property_id": prop})


def of(c, a: dict) -> str | None:
    return next(x for x in ok(c.get("/sandbox/v1/accounts", headers=H("admin"), params={"limit": 200}))["items"] if x["account_id"] == a["account_id"])["property_id"]


def waiting(admin_engine, a: dict, prop: str | None, state="PENDING") -> str:
    j = uuid.uuid4()
    sha = hashlib.sha256(j.bytes).hexdigest()
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO publication_jobs (job_id, tenant_id, brand_id, property_id, platform, account_id, idempotency_key, billable_key,"
                       " request_sha256, asset_sha256, content_version, format, content, state, automated, created_by) VALUES (:j, :t, :b, :p,"
                       " 'youtube', :a, :k, :s, :s, :s, 1, 'youtube_short', '{}', :st, false, 'test')"),
                  {"j": j, "t": A, "b": ONE, "p": prop, "a": a["account_id"], "k": f"m46ap-{j}", "s": sha, "st": state})
    return str(j)


def test_an_account_takes_a_property_of_its_own_brand_and_no_other(c, second):
    a = ok(add(c), 201)
    assert a["property_id"] is None and of(c, a) is None  # nothing is chosen for anybody
    for foreign in (f"{TWO}-main", f"{B}-one-main", "nowhere"):  # another brand, another client, none at all
        no(add(c, property_id=foreign), 422, "VALIDATION_FAILED")
        no(give(c, a, foreign), 422, "VALIDATION_FAILED")
    assert of(c, a) is None
    assert ok(give(c, a, MAIN))["property_id"] == MAIN and of(c, a) == MAIN
    assert ok(add(c, property_id=second), 201)["property_id"] == second
    assert ok(give(c, a, None))["property_id"] is None
    no(give(c, a, MAIN, who="author"), 403, "FORBIDDEN")  # an editor manages no accounts
    no(give(c, a, MAIN, who="other"), 404, "NOT_FOUND")


def test_a_person_with_one_property_gives_an_account_to_that_one_only(c, second):
    a = ok(add(c), 201)
    no(give(c, a, second, who="page"), 403, "SCOPE_DENIED")
    assert ok(give(c, a, MAIN, who="page"))["property_id"] == MAIN
    no(give(c, a, None, who="page"), 403, "SCOPE_DENIED")


def test_a_person_with_one_property_takes_no_account_from_another_one(c, second):
    a = ok(add(c, property_id=second), 201)
    for to in (MAIN, None):
        no(give(c, a, to, who="page"), 403, "SCOPE_DENIED")
    assert of(c, a) == second
    assert ok(give(c, a, MAIN))["property_id"] == MAIN  # who may work with both moves it


def test_an_archived_property_takes_no_account(c):
    p = ok(c.post(f"/sandbox/v1/clients/{A}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Old page", "kind": "branded"}), 201)
    ok(c.post(f"/sandbox/v1/clients/{A}/properties/{p['property_id']}/status", headers=H("admin"),
              json={"expected_version": p["version"], "step": "archive", "reason": "no longer used"}))
    no(add(c, property_id=p["property_id"]), 409, "PROPERTY_ARCHIVED")
    no(give(c, ok(add(c), 201), p["property_id"]), 409, "PROPERTY_ARCHIVED")


@pytest.mark.parametrize("state", ["PENDING", "HELD", "FAILED_RETRYABLE", "DELIVERING", "RECONCILE_REQUIRED"])
def test_the_property_stays_while_a_publication_approved_for_it_waits(c, second, admin_engine, state):
    a = ok(add(c, property_id=MAIN), 201)
    j = waiting(admin_engine, a, MAIN, state)
    for to in (second, None):
        assert no(give(c, a, to), 409, "PUBLICATION_WAITS")["details"]["waiting"] == 1
    assert of(c, a) == MAIN
    now = ok(c.get(f"/sandbox/v1/accounts/{a['account_id']}", headers=H("admin")))
    ok(c.patch(f"/sandbox/v1/accounts/{a['account_id']}", headers=H("admin"),
               json={"expected_version": now["version"], "property_id": MAIN, "display_name": "Another name"}))  # the rest can change
    with admin_engine.begin() as x:
        x.execute(text("UPDATE publication_jobs SET state='CANCELLED' WHERE job_id=CAST(:j AS uuid)"), {"j": j})
    assert ok(give(c, a, second))["property_id"] == second


def test_a_first_property_can_be_chosen_although_something_waits_and_that_stays_refused(c, admin_engine):
    """It was planned without a property: the gate refuses it before and after, so nothing gets out by this choice."""
    a = ok(add(c), 201)
    j = waiting(admin_engine, a, None, "HELD")
    ok(give(c, a, MAIN))
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT property_id, state FROM publication_jobs WHERE job_id=CAST(:j AS uuid)"), {"j": j}).one() == (None, "HELD")


def test_an_account_another_property_still_works_through_is_not_given_away(c, second, admin_engine):
    a = ok(add(c), 201)
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state, evidence_ref,"
                       " evidence_by, evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'youtube', :a, 'youtube_short', 'publish', 'manual', 'verified',"
                       " 'made up', 'two', now(), 'one', 'one')"), {"t": A, "b": ONE, "p": MAIN, "a": a["account_id"]})
    assert "switch that off first" in no(give(c, a, second), 409, "OTHER_PROPERTY_USES_ACCOUNT")["message"]
    assert ok(give(c, a, MAIN))["property_id"] == MAIN


def test_the_history_says_from_which_property_to_which(c, second, admin_engine):
    a = ok(add(c, property_id=MAIN), 201)
    ok(give(c, a, second))
    with admin_engine.connect() as x:
        rows = x.execute(text("SELECT event->'detail' FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'task_id'=:a ORDER BY chain_index DESC LIMIT 1"),
                         {"t": A, "a": a["account_id"]}).scalars().all()
    assert (rows[0]["property_from"], rows[0]["property_to"]) == (MAIN, second)
