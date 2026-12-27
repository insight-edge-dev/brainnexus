"""Mission 45: where a second person has to decide, two accounts of one person are not two people; a regulated property needs
two signers; and nothing an administrator does in one client changes a record of another client. Everything is synthetic."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.separation import is_same_person
from brain_nexus.scenarios import inprocess

A, B = "m45two", "m45far"
TOK = {"padmin": secrets.token_urlsafe(32)}
TABLE = {TOK["padmin"]: {"actor_id": "m45two-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True}}
for _cid in (A, B):
    for _k in ("admin", "alias", "boss"):
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "roles": ["tenant_admin"], "tenant_id": _cid, "human": True,
                     **({"roles": ["sandbox_approver"], "brand_id": f"{_cid}-one"} if _k == "alias" else {})}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, as_in_production):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45two-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c, admin_engine):
    for cid in (A, B):
        cr = ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 3, "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                  json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        ok(c.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={
            "actor_id": f"{cid}-writer", "display_name": "Writer", "roles": ["brand_editor"], "brand_id": f"{cid}-one"}), 201)
        ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
            "brand_id": f"{cid}-one", "platform": "whatsapp", "handle": f"{cid}-wa", "display_name": "Channel", "timezone": "UTC",
            "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{cid}/wa"}), 201)
        ok(propose(c, cid, "admin", "https://example.com/first"), 201)
    ok(c.post(f"/sandbox/v1/clients/{A}/team", headers=H("boss"), json={
        "actor_id": f"{A}-alias", "display_name": "Second account", "roles": ["sandbox_approver"], "brand_id": f"{A}-one"}), 201)
    with admin_engine.begin() as conn:  # "admin" and "alias" are two accounts of one sign-in
        uid = conn.execute(text("INSERT INTO users (issuer, subject) VALUES ('https://idp.m45two.test', 'one-person') RETURNING user_id")).scalar()
        for a, brand, role in (("admin", None, "tenant_admin"), ("alias", f"{A}-one", "sandbox_approver")):
            conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, created_by) VALUES"
                              " (:u, :t, :b, :a, ARRAY[:r], 'internal', 'test')"), {"u": uid, "t": A, "b": brand, "a": f"{A}-{a}", "r": role})
    return True


def P(cid: str) -> str:
    return f"/sandbox/v1/clients/{cid}/properties/{cid}-one-main"


def propose(c, cid: str, who: str, url: str):
    return c.post(f"{P(cid)}/destinations", headers=H(f"{cid}:{who}"), json={"url": url, "label": "Place", "purpose": "website"})


def decide(c, d: dict, who: str, what: str = "approve", cid: str = A):
    return c.post(f"{P(cid)}/destinations/{d['destination_id']}/decision", headers=H(who), json={"decision": what, "expected_version": d["version"]})


def test_two_accounts_of_one_person_are_not_two_people(c, world, db):
    d = next(x for x in ok(c.get(P(A), headers=H("admin")))["destinations"] if x["state"] == "proposed")
    for who in ("admin", "alias"):
        r = decide(c, d, who)
        assert (r.status_code, r.json()["error_code"]) == (403, "SELF_APPROVAL"), who
    assert ok(decide(c, d, "boss"))["destinations"][0]["state"] == "approved"
    with db.scoped(A) as conn:
        p = Principal(actor_id=f"{A}-alias", roles=frozenset({"sandbox_approver"}), human=True, scope=Scope(tenant_id=A, brand_id=f"{A}-one", property_id=None))
        assert is_same_person(conn, A, p, None, f"{A}-admin")
        assert not is_same_person(conn, A, p, f"{A}-boss", None)
        assert not is_same_person(conn, A, p)


def test_nobody_widens_their_own_access_through_a_second_account(c, world):
    url = f"/sandbox/v1/clients/{A}/team/{A}-alias"
    v = ok(c.get(f"{url}/access", headers=H("admin")))["version"]
    for who, code in (("admin", 403), ("boss", 200)):  # the same change: refused to the person, open to another administrator
        r = c.put(f"{url}/access", headers=H(who), json={"expected_version": v, "reason": "wider", "include_new_brands": True,
                                                         "include_role": "full", "grants": []})
        assert r.status_code == code, (who, r.text[:300])
        assert code == 200 or r.json()["error_code"] == "SELF_ESCALATION"
    r = c.patch(url, headers=H("admin"), json={"expected_version": v + 1, "roles": ["sandbox_approver", "publisher"]})
    assert (r.status_code, r.json()["error_code"]) == (403, "SELF_ESCALATION")


def test_the_deletion_of_a_client_is_not_decided_by_the_person_who_asked(c, world, db, settings, admin_engine):
    from brain_nexus.core.clients import ClientError
    from brain_nexus.core.commercial.privacy import Privacy

    with admin_engine.connect() as conn:
        uid = str(conn.execute(text("SELECT user_id FROM users WHERE subject = 'one-person'")).scalar())
    privacy = Privacy(db, settings)
    asker = Principal(actor_id=f"{A}-admin", roles=frozenset({"tenant_admin"}), human=True, scope=Scope(tenant_id=A, brand_id=None, property_id=None))
    asked = privacy.ask_deletion(asker, "we stop our work here")
    rid = next(str(x["request_id"]) for x in asked["requests"] if x["state"] == "requested")

    def decides(user_id: str | None):
        me = Principal(actor_id="m45two-padmin", roles=frozenset({"platform_admin"}), human=True, user_id=user_id,
                       scope=Scope(tenant_id="platform-operator", brand_id=None, property_id=None))
        return privacy.decide(me, A, rid, {"approve": False, "reason": "not wanted any more"})

    with pytest.raises(ClientError) as e:
        decides(uid)  # the same sign-in, now as a person of the platform
    assert (e.value.status, e.value.code) == (403, "SELF_APPROVAL")
    decides(None)
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT state FROM privacy_requests WHERE request_id::text = :r"), {"r": rid}).scalar() == "refused"


def test_a_claim_is_not_reviewed_through_a_second_account(c, world, db, settings):
    from brain_nexus.core.clients import ClientError
    from brain_nexus.memory.claims import CHECKS, Claims

    brand, claims = f"{A}-one", Claims(db, settings)

    def who(name: str) -> Principal:
        return Principal(actor_id=f"{A}-{name}", roles=frozenset({"brand_editor"}), human=True, scope=Scope(tenant_id=A, brand_id=brand, property_id=None))

    made = claims.submit(who("admin"), brand, {
        "statement": "Walking every day is good for most people.", "kind": "regulated", "topic": None, "jurisdiction": "Testland", "calculation": None,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=30), "sources": [{"title": f"Made-up source {n}", "url": f"https://source{n}.example/page", "published_on": None,
                                         "quote": "Walking every day is good for most people."} for n in (1, 2)]})
    cid = uuid.UUID(str(made["claim_id"]))

    def refused(name: str, decision: str):
        with pytest.raises(ClientError) as e:
            claims.decide(who(name), brand, cid, decision, "looked at it", list(CHECKS))
        assert (e.value.status, e.value.code) == (403, "SELF_APPROVAL"), (name, decision)

    for name in ("admin", "alias"):
        refused(name, "supported")
        refused(name, "rejected")
    assert claims.decide(who("boss"), brand, cid, "supported", "sources read", list(CHECKS))["state"] == "waiting_for_second_review"
    refused("boss", "expert_confirmed")
    refused("alias", "expert_confirmed")
    assert claims.decide(who("writer"), brand, cid, "expert_confirmed", "sources read", list(CHECKS))["state"] == "in_use"


def test_plans_trials_and_calendar_entries_are_not_approved_through_a_second_account(c, world, db, settings, admin_engine):
    """The three places of the Learning Center where the refusal looked only at the name of the account."""
    from brain_nexus.agents.central_brain.prompt_trials import PromptTrials
    from brain_nexus.core.clients import ClientError
    from brain_nexus.memory.brand_planning import BrandPlanning
    from brain_nexus.memory.experiments import Experiments
    from brain_nexus.memory.learning_center import LearningCenter

    brand, center = f"{A}-one", LearningCenter(db, settings)
    plans, entries, trials = Experiments(center), BrandPlanning(center), PromptTrials(db, settings, c.app.state.sandbox.brain.registry)

    def who(name: str) -> Principal:
        return Principal(actor_id=f"{A}-{name}", roles=frozenset({"brand_editor", "sandbox_approver"}), human=True,
                         scope=Scope(tenant_id=A, brand_id=brand, property_id=None))

    run, trial = str(uuid.uuid4()), str(uuid.uuid4())
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, status, created_by) VALUES"
                          " (:a, :t, :b, 'youtube', :a, :a, 'draft', 'test')"), {"a": f"{A}-yt", "t": A, "b": brand})
        conn.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                          " temporal_workflow_id, status, objective, result) VALUES (CAST(:e AS uuid), :t, :b, :a, :e, :e, :h, :e, 'COMPLETED', '{}', '{}')"),
                     {"e": run, "t": A, "b": brand, "a": f"{A}-admin", "h": "a" * 64})
        conn.execute(text("INSERT INTO prompt_trials (trial_id, tenant_id, brand_id, execution_id, role_id, capability_id, version_id, share_percent, reason,"
                          " created_by) VALUES (CAST(:i AS uuid), :t, :b, CAST(:e AS uuid), 'A15', 'C021', 'made-up', 50, 'try it first', :a)"),
                     {"i": trial, "t": A, "b": brand, "e": run, "a": f"{A}-admin"})
    for kind in ("stopped", "proposed"):
        with admin_engine.begin() as conn:
            conn.execute(text("INSERT INTO prompt_trial_events (event_id, trial_id, tenant_id, brand_id, kind, note, actor_id) VALUES (:i, CAST(:x AS uuid), :t,"
                              " :b, :k, 'as agreed', :a)"), {"i": uuid.uuid4(), "x": trial, "t": A, "b": brand, "k": kind, "a": f"{A}-admin"})
    plan = plans.create(who("admin"), {
        "brand_id": brand, "account_id": f"{A}-yt", "format": "youtube_short", "question": "Which opening keeps people longer?", "variable": "opening",
        "version_a": "Open with a plain statement.", "version_b": "Open with a short question.", "metric": "average_view_duration_seconds", "window_days": 7,
        "pieces_per_version": 10})
    entry = entries.add(who("admin"), {"brand_id": brand, "kind": "word", "title": "rye bread", "language": "en", "intent": "learn", "place": "title",
                                       "source": "made-up list, page 2"})
    approve = {
        "SECOND_PERSON_REQUIRED": lambda p: plans.approve(p, plan["experiment_id"], {"brand_id": brand, "note": "looked at it"})["state"],
        "SECOND_PERSON (entry)": lambda p: entries.decide(p, entry["entry_id"], {"brand_id": brand, "decision": "approved", "note": "looked at it"})["state"],
        "SECOND_PERSON (trial)": lambda p: trials.decide(p, A, brand, trial, True, "looked at it")["state"]}
    missed = []
    for code, act in approve.items():
        for name in ("admin", "alias"):
            try:
                missed.append((code, name, act(who(name))))
            except ClientError as e:
                assert (e.status, e.code) == (403, code.split()[0]), (code, name)
    assert missed == []
    for name, own in (("admin", True), ("alias", True), ("boss", False)):  # and the pages offer no button that would be refused
        assert next(x["own"] for x in entries.view(who(name), brand)["items"] if x["entry_id"] == entry["entry_id"]) is own, name
        assert next(x["can_decide"] for x in trials.list(who(name), A, brand) if x["trial_id"] == trial) is not own, name
    assert [act(who("boss")) for act in approve.values()] == ["collecting", "approved", "accepted"]


def test_a_regulated_property_needs_two_signers_one_of_them_qualified(c, world, db, admin_engine):
    with admin_engine.begin() as conn:
        for pid, before in (("new", False), ("old", True)):
            conn.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, carried_over) VALUES"
                              " (:p, :t, :b, :p, 'REGULATED', :c)"), {"p": f"{A}-{pid}", "t": A, "b": f"{A}-one", "c": before})

    def need(pid: str | None, **row):
        with db.scoped(A) as conn:
            return AD.requirement(conn, {"tenant_id": A, "brand_id": f"{A}-one", "property_id": pid, **row})

    new, old, plain = need(f"{A}-new"), need(f"{A}-old"), need(f"{A}-one-main")
    assert (new.min_signers, new.financial_required, new.human_required, new.regulated_content) == (2, True, True, True)
    assert need(f"{A}-new", risk_class="regulated").min_signers == 2
    assert (old.min_signers, old.financial_required, old.regulated_content) == (1, False, True)  # as before this mission
    assert (plain.min_signers, plain.financial_required) == (1, False)


def records_of(admin_engine, tenant: str) -> dict[str, str]:
    """Every row of every table that belongs to this client, as one fingerprint per table."""
    with admin_engine.connect() as conn:
        tables = conn.execute(text("SELECT c.table_name FROM information_schema.columns c JOIN information_schema.tables t USING"
                                   " (table_schema, table_name) WHERE c.table_schema='public' AND c.column_name='tenant_id' AND"
                                   " t.table_type='BASE TABLE' ORDER BY 1")).scalars().all()
        return {t: conn.execute(text(f"SELECT count(*) || ':' || coalesce(md5(string_agg(x.r, '|' ORDER BY x.r)), '') FROM"
                                     f" (SELECT to_jsonb(q)::text AS r FROM {t} q WHERE q.tenant_id = :t) x"), {"t": tenant}).scalar()
                for t in tables}


def test_nothing_done_in_one_client_changes_a_record_of_another(c, world, admin_engine):
    far = ok(c.get(P(B), headers=H(f"{B}:admin")))
    d_far, before = far["destinations"][0], records_of(admin_engine, B)
    assert int(before["properties"].split(":")[0]) == 1 and int(before["social_accounts"].split(":")[0]) == 1
    # 1. the same kind of change at home, also where both clients hold the same address and an invalid record exists far away
    mine = ok(propose(c, A, "boss", "https://example.com/second"), 201)
    home = next(x for x in mine["destinations"] if x["url"].endswith("/second"))
    ok(decide(c, home, "admin"))
    ok(decide(c, {**home, "version": home["version"] + 1}, "admin", "withdraw"))
    team = f"/sandbox/v1/clients/{A}/team/{A}-writer/access"
    v = ok(c.get(team, headers=H("admin")))["version"]
    ok(c.put(team, headers=H("admin"), json={"expected_version": v, "reason": "left", "grants": []}))
    p = ok(c.get(P(A), headers=H("admin")))
    ok(c.post(f"{P(A)}/status", headers=H("admin"), json={"expected_version": p["version"], "step": "archive", "reason": "closed"}))
    # 2. the far record named directly
    tries = [
        c.patch(P(B), headers=H("admin"), json={"expected_version": far["version"], "name": "Taken"}),
        c.post(f"{P(B)}/status", headers=H("admin"), json={"expected_version": far["version"], "step": "archive", "reason": "mine now"}),
        decide(c, d_far, "admin", "withdraw", B),
        c.post(f"{P(A)}/destinations/{d_far['destination_id']}/decision", headers=H("admin"), json={"decision": "withdraw", "expected_version": d_far["version"]}),
        c.patch(f"/sandbox/v1/clients/{A}/properties/{B}-one-main", headers=H("admin"), json={"expected_version": far["version"], "name": "Taken"}),
        c.put(f"/sandbox/v1/clients/{B}/team/{B}-writer/access", headers=H("admin"), json={"expected_version": 0, "reason": "mine", "grants": []}),
        c.put(f"/sandbox/v1/clients/{A}/team/{B}-writer/access", headers=H("admin"), json={"expected_version": 0, "reason": "mine", "grants": []}),
        c.get(f"/sandbox/v1/clients/{B}/export?what=properties", headers=H("admin")),
    ]
    assert [r.status_code for r in tries if r.status_code not in (403, 404)] == []
    assert records_of(admin_engine, B) == before
