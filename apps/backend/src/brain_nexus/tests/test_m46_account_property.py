"""Mission 46: the property an account belongs to. The publishing gate refuses an account without one, so a person chooses it: one of the
same brand that is in use. Not while a publication waits that was approved for the present one, and not while another property still
works through the account. Somebody limited to one property changes only accounts of that one, whatever the change is; an account without
a property is for people of the whole brand, except for giving it its first one. API over a throwaway DB; everything is synthetic."""

from __future__ import annotations

import hashlib
import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.publishing.platforms.oauth import state_hash
from brain_nexus.scenarios import inprocess

A, B = "m46ap", "m46aq"
ONE, TWO = f"{A}-one", f"{A}-two"
MAIN = f"{ONE}-main"
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "author", "page", "boss", "other")}
TABLE = {
    TOK["padmin"]: {"actor_id": "m46ap-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
    TOK["admin"]: {"actor_id": "m46ap-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["author"]: {"actor_id": "m46ap-author", "roles": ["brand_editor"], "tenant_id": A, "brand_id": ONE, "human": True},
    TOK["page"]: {"actor_id": "m46ap-page", "roles": ["publisher"], "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True},
    TOK["boss"]: {"actor_id": "m46ap-boss", "roles": ["tenant_admin"], "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True},
    TOK["other"]: {"actor_id": "m46aq-admin", "roles": ["tenant_admin"], "tenant_id": B, "human": True}}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46ap-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text[:700]
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid, brands in ((A, (ONE, TWO)), (B, (f"{B}-one",))):
            cr = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"{cid} (synthetic)", "max_brands": 4, "max_accounts": 200, "brands": [{"brand_id": b, "name": b} for b in brands]}), 201)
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


# ---- every other write on an account --------------------------------------------------------------------------
S = "/sandbox/v1"


def now(c, a: dict) -> dict:
    return ok(c.get(f"{S}/accounts/{a['account_id']}", headers=H("admin")))


def not_theirs(c, second, platform="youtube") -> list[dict]:
    """One account of another property and one that belongs to none."""
    return [ok(add(c, platform=platform, property_id=second), 201), ok(add(c, platform=platform), 201)]


def theirs(c, platform="youtube") -> dict:
    return ok(add(c, platform=platform, property_id=MAIN), 201)


def rename(c, a: dict, who: str, **kw):
    return c.patch(f"{S}/accounts/{a['account_id']}", headers=H(who), json={"expected_version": now(c, a)["version"], "display_name": "Another name", **kw})


def step(c, a: dict, who: str, to: str):
    return c.post(f"{S}/accounts/{a['account_id']}/status", headers=H(who), json={"expected_version": now(c, a)["version"], "status": to, "reason": "synthetic test"})


@pytest.mark.parametrize("who", ["page", "boss"])
def test_name_and_status_only_of_an_account_of_the_own_property(c, second, who):
    for a in not_theirs(c, second):
        before = now(c, a)
        no(rename(c, a, who), 403, "SCOPE_DENIED")
        for to in ("disabled", "archived"):
            no(step(c, a, who, to), 403, "SCOPE_DENIED")
        assert now(c, a) == before
        assert ok(rename(c, a, "admin"))["display_name"] == "Another name"  # who works for the whole brand may
        ok(step(c, a, "admin", "disabled"))
    a = theirs(c)
    assert ok(rename(c, a, who))["display_name"] == "Another name"
    ok(step(c, a, who, "disabled"))
    assert ok(step(c, a, who, "archived"))["status"] == "archived"


def test_the_first_property_is_given_alone(c):
    a = ok(add(c), 201)
    no(rename(c, a, "page", property_id=MAIN), 403, "SCOPE_DENIED")  # nothing else is changed with it
    assert ok(give(c, a, MAIN, who="page"))["property_id"] == MAIN
    ok(rename(c, a, "page"))


def test_a_new_account_belongs_to_the_own_property(c, second):
    no(add(c, who="page"), 403, "SCOPE_DENIED")
    no(add(c, who="page", property_id=second), 403, "SCOPE_DENIED")
    assert ok(add(c, who="page", property_id=MAIN), 201)["property_id"] == MAIN


def refused(r) -> bool:
    return (r.status_code, r.json().get("error_code")) == (403, "SCOPE_DENIED")


def test_a_youtube_connection_is_made_renewed_and_ended_only_for_the_own_property(c, second):
    def calls(a: dict) -> dict[str, bool]:
        at = f"{S}/youtube/accounts/{a['account_id']}"
        return {"start": refused(c.post(f"{at}/oauth/start", headers=H("page"), json={})),
                "refresh": refused(c.post(f"{at}/refresh", headers=H("page"))),
                "revoke": refused(c.post(f"{at}/revoke", headers=H("page"), json={"reason": "synthetic test"}))}

    for a in not_theirs(c, second):
        assert calls(a) == {"start": True, "refresh": True, "revoke": True}
    assert calls(theirs(c)) == {"start": False, "refresh": False, "revoke": False}


def test_a_connection_begun_is_not_finished_when_the_account_went_to_another_property(c, second, admin_engine):
    a, state = theirs(c), f"m46-{uuid.uuid4().hex}"
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO youtube_oauth_sessions (session_id, tenant_id, brand_id, account_id, purpose, state_sha256, code_verifier, code_challenge,"
                       " redirect_uri, scopes, created_by, expires_at) VALUES (:i, :t, :b, :a, 'connect', :h, :v, :ch, 'http://localhost/callback',"
                       " ARRAY['synthetic'], 'm46ap-page', now() + interval '5 minutes')"),
                  {"i": uuid.uuid4(), "t": A, "b": ONE, "a": a["account_id"], "h": state_hash(state), "v": "v" * 43, "ch": "c" * 43})
    ok(give(c, a, second))
    no(c.post(f"{S}/youtube/oauth/callback", headers=H("page"), json={"state": state, "code": "synthetic-code"}), 403, "SCOPE_DENIED")
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT count(*) FROM youtube_connections WHERE account_id=:a"), {"a": a["account_id"]}).scalar() == 0


def test_whatsapp_settings_stop_and_connection_only_for_the_own_property(c, second):
    def calls(a: dict) -> dict[str, bool]:
        at, h, why = f"{S}/whatsapp/accounts/{a['account_id']}", H("boss"), {"reason": "synthetic test"}
        return {"settings": refused(c.put(f"{at}/settings", headers=h, json={"mode": "manual", **why})),
                "stop": refused(c.post(f"{S}/whatsapp/kill-switch", headers=h, json={"scope": "account", "account_id": a["account_id"], "engaged": False, **why})),
                "clear": refused(c.post(f"{at}/enforcement/clear", headers=h, json=why)),
                "release": refused(c.post(f"{at}/lease/release", headers=h)),
                "qr": refused(c.post(f"{at}/qr", headers=h)),
                "revoke": refused(c.post(f"{at}/revoke", headers=h, json=why))}

    for a in not_theirs(c, second, "whatsapp"):
        assert calls(a) == dict.fromkeys(("settings", "stop", "clear", "release", "qr", "revoke"), True)
    assert not any(calls(theirs(c, "whatsapp")).values())


def test_the_profile_of_a_channel_only_of_the_own_property(c, second):
    words = {"expected_version": 0, "description": "Short lessons for beginners.", "links": [], "platform_identity": None,
             "looks_after": "one", "recovery_owner": "two", "recovery_second": "three"}

    def calls(a: dict) -> dict[str, bool]:
        at = f"{S}/accounts/{a['account_id']}/profile"
        said = ok(c.get(at, headers=H("page")))["actions"]["write"]
        assert said["allowed"] is (said["reason"] is None)
        return {"offered": not said["allowed"], "write": refused(c.post(at, headers=H("page"), json=words)),
                "decide": refused(c.post(f"{at}/decision", headers=H("boss"), json={"version": 1, "approve": True, "note": None}))}

    for a in not_theirs(c, second):
        assert calls(a) == {"offered": True, "write": True, "decide": True}
    assert calls(theirs(c)) == {"offered": False, "write": False, "decide": False}


def test_targets_and_limits_only_of_the_own_property(c, second):
    def limit(a: dict, who: str):
        return c.put(f"{S}/publishing/format-settings/{a['account_id']}/short_video", headers=H(who),
                     json={"level": "main", "weekly_target": 2, "per_day": 1, "reason": "synthetic test", "expected_version": 0})

    for a in not_theirs(c, second):
        no(limit(a, "page"), 403, "SCOPE_DENIED")
        assert ok(limit(a, "admin"))["version"] == 1  # nothing was written before
    assert ok(limit(theirs(c), "page"))["version"] == 1
