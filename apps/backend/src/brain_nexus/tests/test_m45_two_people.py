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
                          " temporal_workflow_id, status, objective, result) VALUES (CAST(:e AS uuid), :t, :b, :a, :e, :e, :h, :e, 'RUNNING', '{}', '{}')"),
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


def person(name: str, *, roles: tuple[str, ...] = ("brand_editor", "sandbox_approver"), brand: str | None = f"{A}-one", tenant: str = A,
           user: str | None = None) -> Principal:
    return Principal(actor_id=f"{A}-{name}", roles=frozenset(roles), human=True, user_id=user, scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))


@pytest.fixture(scope="module")
def sign_in(world, admin_engine) -> str:
    """The one sign-in behind "admin" and "alias"; since now it also has an account of the platform's own team, "staff"."""
    with admin_engine.begin() as conn:
        uid = str(conn.execute(text("SELECT user_id FROM users WHERE subject = 'one-person'")).scalar_one())
        conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by) VALUES"
                          " (:u, 'platform-operator', :a, ARRAY['platform_admin'], 'internal', 'test')"), {"u": uid, "a": f"{A}-staff"})
    return uid


def staff(name: str = "staff", user: str | None = None) -> Principal:
    return person(name, roles=("platform_admin",), brand=None, tenant="platform-operator", user=user)


def answers(tries: dict[str, tuple]) -> dict[str, str]:
    """What each try was answered with: the code of the refusal, or "done"."""
    from brain_nexus.core.clients import ClientError

    out = {}
    for name, (act, *args) in tries.items():
        try:
            act(*args)
            out[name] = "done"
        except ClientError as e:
            out[name] = e.code
    return out


def test_a_page_asks_once_who_is_the_same_person_and_gets_the_answer_of_the_decision(world, sign_in, db):
    from sqlalchemy import event

    from brain_nexus.core.separation import own_accounts

    everybody = [f"{A}-{n}" for n in ("admin", "alias", "boss", "writer", "nobody")]
    with db.scoped(A) as conn:
        for p in (person("admin"), person("alias"), person("boss"), person("nobody"), person("elsewhere", user=sign_in), person("boss", user=sign_in)):
            assert own_accounts(conn, A, p, everybody) == {a for a in everybody if is_same_person(conn, A, p, a)}, (p.actor_id, p.user_id)
        assert own_accounts(conn, A, person("alias"), everybody) == {f"{A}-admin", f"{A}-alias"}
        asked: list[str] = []
        note = lambda *a: asked.append(a[2])  # noqa: E731
        event.listen(db.engine, "before_cursor_execute", note)
        try:
            assert own_accounts(conn, A, person("alias"), [None, *everybody, *(f"made-up-{n}" for n in range(200))])
            assert len(asked) == 1 and own_accounts(conn, A, person("alias"), [None]) == frozenset() and len(asked) == 1
        finally:
            event.remove(db.engine, "before_cursor_execute", note)


def test_whoever_asked_for_a_season_from_figures_does_not_approve_it(world, sign_in, db, settings):
    from brain_nexus.memory.brand_planning import BrandPlanning
    from brain_nexus.memory.learning_center import LearningCenter

    brand, x = f"{A}-one", BrandPlanning(LearningCenter(db, settings))

    def season(title: str, **asked: str) -> str:
        """As ``from_figures`` writes it: the system is its author, and the figures say who asked."""
        return x._insert(person("admin"), A, brand, {
            "kind": "season", "title": title, "language": "en", "dates": [], "lead_days": None, "all_year": True, "from_day": None, "to_day": None, "intent": None,
            "place": None, "source": "Figures of the platform: 1 video, 12 months", "remark": "made-up figures", "basis": "figures",
            "figures": {"months": [], "videos": 1, **asked}}, by="system:figures")["entry_id"]

    def decide(who: Principal, entry: str, what: str = "approved"):
        return x.decide(who, entry, {"brand_id": brand, "decision": what, "note": "looked at the figures"})

    asked, alone, later = season("rye", asked_by=f"{A}-admin"), season("wheat"), season("spelt", asked_by=f"{A}-admin")
    got = answers({f"{n} {what}": (decide, person(n), asked, what) for n in ("admin", "alias") for what in ("approved", "rejected")})
    assert set(got.values()) == {"SECOND_PERSON"}, got
    for name, own in (("admin", {asked, later}), ("alias", {asked, later}), ("boss", set())):
        assert {e["entry_id"] for e in x.view(person(name), brand)["items"] if e["own"] and e["basis"] == "figures"} == own, name
    assert decide(person("boss"), asked)["state"] == "approved" and decide(person("alias"), alone)["state"] == "approved"  # nobody asked for "wheat"
    assert decide(person("admin"), later, "withdrawn")["state"] == "withdrawn"  # taking the own wish back stays possible


def test_a_missing_sign_in_leaves_no_gap_in_a_promotion(world, sign_in, db, settings, admin_engine):
    from brain_nexus.memory.category_knowledge import KnowledgeStore

    store, made = KnowledgeStore(db, settings), []

    def promotion(proposer: str, consent: str, proposer_user: str | None = None, consent_user: str | None = None) -> str:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))  # without its item and category: nothing is taken over here
            made.append(str(conn.execute(text(
                "INSERT INTO knowledge_promotions (tenant_id, client_item_id, node_id, title, content, content_sha256, status, proposed_by, proposed_by_user,"
                " consent_by, consent_by_user, consent_at, consent_statement) VALUES (:t, gen_random_uuid(), gen_random_uuid(), 'Rye', 'Made-up words', :h,"
                " 'consented', :p, :pu, :c, :cu, now(), 'we agree to this') RETURNING promotion_id"),
                {"t": A, "h": "b" * 64, "p": f"{A}-{proposer}", "pu": proposer_user, "c": f"{A}-{consent}", "cu": consent_user}).scalar_one()))
        return made[-1]

    def review(who: Principal, pid: str):
        return store.review_promotion(who, A, pid, {"decision": "reject", "note": "not for everybody"})

    try:
        asked, agreed, known, far = promotion("admin", "boss"), promotion("boss", "alias"), promotion("gone", "boss", sign_in), promotion("writer", "gone", None, sign_in)
        got = answers({f"{n} {k}": (review, w, pid) for n, pid in (("asked", asked), ("agreed", agreed), ("known", known), ("far", far))
                       for k, w in (("without", staff()), ("with", staff(user=sign_in)))}
                      | {"name asked": (review, staff("admin"), asked), "name agreed": (review, staff("alias"), agreed)})  # as before
        assert set(got.values()) == {"SELF_APPROVAL"}, got
        assert set(answers({p: (review, staff("other-staff"), p) for p in (asked, agreed, known, far)}).values()) == {"done"}
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("DELETE FROM knowledge_promotions WHERE promotion_id = ANY(CAST(:i AS uuid[]))"), {"i": made})


def test_a_missing_sign_in_leaves_no_gap_in_a_learning_proposal(world, sign_in, db, settings):
    from brain_nexus.memory import change_control as cc
    from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS
    from brain_nexus.memory.learning_center import LearningCenter, _user_sha

    brand, center, scope = f"{A}-one", LearningCenter(db, settings), {"scope_level": "brand", "tenant_id": A, "brand_id": f"{A}-one"}
    what = {"kind": "retrieval_weighting", "target_key": "composer.weights", "payload": {"weights": dict(DEFAULT_WEIGHTS)}, "rationale": "a made-up change"}

    def proposal(who: Principal) -> str:
        return str(center.create(who, {**scope, **what})["proposal_id"])

    def repair(by: str, sha: str | None) -> str:
        """As the repair of a fault is written: the system proposes it, and the record says who started the search."""
        with db.scoped(A, brand) as conn:
            return center._insert(conn, tenant=A, brand=brand, scope_level="brand", node=None, kind=what["kind"], target=what["target_key"], payload=what["payload"],
                                  rationale="a made-up repair", actor=cc.SELF_HEAL_ACTOR, user=None, source_mp=None, origin="self_heal", corrects=None,
                                  lineage=[{"kind": "self_heal_fault", "id": None, "triggered_by": by, "triggered_by_user_sha256": sha}])

    def approve(who: Principal, pid: str):
        return center.approve(who, pid, scope)

    ids = {"admin": proposal(person("admin")), "admin, known": proposal(person("admin", user=sign_in)), "staff": proposal(staff()),
           "staff, known": proposal(staff(user=sign_in)), "repair": repair(f"{A}-admin", None), "repair, known": repair("gone", _user_sha(sign_in)),
           "repair by staff": repair(f"{A}-staff", None)}
    same = {"alias": person("alias"), "alias, known": person("alias", user=sign_in), "staff": staff(), "staff, known": staff(user=sign_in)}
    got = answers({f"{n} <- {w}": (approve, p, pid) for n, pid in ids.items() for w, p in same.items()})
    assert set(got.values()) == {"SELF_APPROVAL"}, {k: v for k, v in got.items() if v != "SELF_APPROVAL"}
    # another person comes past this check (and is told that nobody has tried the proposal out yet)
    other = answers({f"{n} <- {p.actor_id}": (approve, p, pid) for n, pid in ids.items() for p in (person("boss"), staff("other-staff"))})
    assert set(other.values()) == {"EVALUATION_REQUIRED"}, other

    # once the test passed, the list tells each of them the same as the decision, and never whose sign-in it compared
    writer = person("writer", roles=("brand_editor",))
    for pid in ids.values():
        assert center.evaluate(writer, pid, scope)["may_decide"] is False  # a writer approves nothing
    for name, p in {**same, "boss": person("boss"), "other staff": staff("other-staff")}.items():
        listed = {str(x["proposal_id"]): x for x in center.list(p, **scope)["proposals"]}
        own = {n: "STARTED_REPAIR" if n.startswith("repair") else "OWN_WORK" for n in ids}
        said = {n: listed[pid]["why_not"] for n, pid in ids.items()}
        assert said == (own if name in same else dict.fromkeys(ids)), name
        assert all(x["may_decide"] is (x["why_not"] is None) and "proposer_sign_in" not in x for x in listed.values())
        assert str(sign_in) not in str(listed)
        assert center.get(p, ids["admin"], **scope)["why_not"] == said["admin"]
    assert {x["why_not"] for x in center.list(writer, **scope)["proposals"] if x["status"] == "EVALUATED"} == {"ROLE"}
    again = answers({f"{n} <- {w}": (approve, p, pid) for n, pid in ids.items() for w, p in same.items()})
    assert set(again.values()) == {"SELF_APPROVAL"}, again
    done = center.approve(person("boss"), ids["admin"], scope)
    assert (done["status"], done["may_decide"], done["why_not"]) == ("APPROVED", False, "NOT_OPEN")


def test_no_page_offers_the_second_account_what_the_decision_refuses(world, sign_in, db, settings, admin_engine):
    """The marks of a property, a cost, a library entry, a withdrawal, a content strategy and a claim say the same as the decisions behind them."""
    from brain_nexus.core.commercial import second
    from brain_nexus.core.content_strategy import ContentStrategies, Strategy
    from brain_nexus.core.properties import PropertyStore, event
    from brain_nexus.memory import revocation, withdrawals
    from brain_nexus.memory.claims import CHECKS, Claims
    from brain_nexus.memory.library import Library

    brand, prop = f"{A}-one", f"{A}-one-main"
    offered: dict[str, dict[str, bool]] = {}

    def see(what: str, look, **who: Principal) -> None:
        offered[what] = {n: bool(look(p)) for n, p in who.items()}

    team = {n: person(n) for n in ("admin", "alias", "boss")}
    admins = {n: person(n, roles=("tenant_admin",), brand=None) for n in ("admin", "alias", "boss")}
    with admin_engine.connect() as conn:  # nothing of this is kept
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE properties SET status = 'requested', requested_by = :a, requested_at = now() WHERE property_id = :p"), {"a": f"{A}-admin", "p": prop})
        store = PropertyStore(db, settings)
        see("activate a property", lambda p: store._view(conn, p, A, prop)["may"]["activate"], **admins)
        v = conn.execute(text("UPDATE properties SET status = 'active', requested_by = NULL, requested_at = NULL WHERE property_id = :p RETURNING version"), {"p": prop}).scalar_one()
        event(conn, A, brand, prop, "switch_requested", f"{A}-admin", v, {"on": ["publishing"], "reason": "we begin"})
        see("confirm a function", lambda p: store._view(conn, p, A, prop)["may"]["confirm_switches"], **admins)
        cost = str(conn.execute(text(
            "INSERT INTO shared_costs (tenant_id, name, category, amount_micro, currency, period_start, period_end, basis, source_ref, example, reason, recorded_by,"
            " needs_second) VALUES ('platform-operator', 'A fee', 'other', 10, 'INR', '2026-11-01', '2026-11-30', 'NOT_SHARED_YET', 'example', true, 'why', :a, true)"
            " RETURNING cost_id"), {"a": f"{A}-staff"}).scalar_one())
        see("decide a cost", lambda p: not second.states(conn, "SHARED_COST", p)[cost]["own"], admin=staff(), alias=staff("staff-2", sign_in), boss=staff("other-staff"))
        conn.rollback()

    lib = Library(db, settings)
    entry = lib.feed(team["admin"], "client", A, {"brand_id": brand, "title": "Rye", "text": "A made-up text about rye bread.", "synthetic": True})["entry"]["entry_id"]
    strategies = ContentStrategies(db, settings)
    draft = strategies.save(team["admin"], None, brand, Strategy.model_validate({
        "goals": ["More people bake at home"], "audience": "People who bake for the first time", "pillars": [{"name": "Bread", "share": 100, "words": ["flour"]}],
        "channels": [{"platform": "youtube", "formats": ["youtube_short"], "posts_per_week": 1}], "languages": ["en"]}))["strategy_id"]
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE knowledge_entry_versions SET status = 'current' WHERE entry_id = CAST(:e AS uuid)"), {"e": entry})
        conn.execute(text("UPDATE content_strategies SET status = 'SUBMITTED' WHERE strategy_id = CAST(:s AS uuid)"), {"s": str(draft)})
    see("review an entry", lambda p: lib.entry(p, "client", A, entry)["may"]["review"], **team)
    see("decide a strategy", lambda p: next(x for x in strategies.overview(p, None, brand)["versions"] if str(x["strategy_id"]) == str(draft))["can"]["decide"], **team)
    with db.scoped(A, brand) as conn:
        gone = revocation.record(conn, tenant_id=A, brand_id=brand, kind="memory_item", subject_id=str(uuid.uuid4()), content_sha256=None,
                                 source_event="memory.item_revoked", reason="not right any more", actor_id=f"{A}-admin")["tombstone_id"]
    see("release a withdrawal", lambda p: next(x for x in withdrawals.listing(db, p, brand) if str(x["tombstone_id"]) == str(gone))["can_release"], **team)
    claims = Claims(db, settings)
    said = "Walking in the morning is good for most people."

    def claim(by: str, said: str) -> uuid.UUID:
        return uuid.UUID(str(claims.submit(person(by), brand, {
            "statement": said, "kind": "regulated", "topic": None, "jurisdiction": "Testland", "calculation": None, "expires_at": datetime.now(timezone.utc) + timedelta(days=30),
            "sources": [{"title": f"Made-up source {n}", "url": f"https://source{n}.example/page", "published_on": None, "quote": said} for n in (1, 2)]})["claim_id"]))

    def options(p: Principal, cid: uuid.UUID) -> list[str]:
        return next(x for x in claims.list(p, brand) if str(x["claim_id"]) == str(cid))["options"]

    first, other = claim("admin", said), claim("writer", "Walking in the evening is good for most people.")
    see("support a claim", lambda p: "supported" in options(p, first), **team)
    claims.decide(team["admin"], brand, other, "supported", "sources read", list(CHECKS))
    see("confirm a claim as the second", lambda p: {"expert_confirmed", "rejected"} & set(options(p, other)), **team)
    assert offered == {k: {"admin": False, "alias": False, "boss": True} for k in offered} and len(offered) == 8, offered
    refusals = answers({f"{n} {what}": (claims.decide, person(n), brand, other, what, "looked at it", list(CHECKS)) for n in ("admin", "alias") for what in ("expert_confirmed", "rejected")})
    assert set(refusals.values()) == {"SELF_APPROVAL"}, refusals


def test_each_record_says_who_may_decide_as_its_decision_does(c, world, sign_in, db, settings, admin_engine):
    """Addresses, permissions and the activation of a property, the rights of the studio and the versions of an automation: what the answer
    says to this person is what the decision does with them, and a page asks once who is the same person."""
    from datetime import date

    from sqlalchemy import event

    from brain_nexus.core.properties import PropertyStore
    from brain_nexus.media.studio_library import Library as Studio
    from brain_nexus.workflows.automation.store import AutomationStore

    brand, prop = f"{A}-one", f"{A}-one-main"
    store, studio, autos = PropertyStore(db, settings), Studio(db, settings), AutomationStore(db, settings)
    team = {n: person(n, roles=("tenant_admin",), brand=None) for n in ("admin", "alias", "boss")}
    own = {"admin": "OWN_WORK", "alias": "OWN_WORK", "boss": None}

    def said(look, people=team) -> dict[str, str | None]:
        out = {}
        for n, p in people.items():
            asked: list[str] = []
            note = lambda *a: asked.append(a[2])  # noqa: E731
            event.listen(db.engine, "before_cursor_execute", note)
            try:
                x = look(p)
            finally:
                event.remove(db.engine, "before_cursor_execute", note)
            assert x["may_decide"] is (x["why_not"] is None), x
            assert sum("DISTINCT ON (actor_id)" in s for s in asked) <= 1, n
            out[n] = x["why_not"]
        return out

    def record(rows: list[dict], key: str, value) -> dict:
        return next(x for x in rows if str(x[key]) == str(value))

    # an address
    for n in range(3):
        d = ok(propose(c, A, "admin", f"https://example.com/more-{n}"), 201)["destinations"][-1]
    assert said(lambda p: record(store.get(p, A, prop)["destinations"], "destination_id", d["destination_id"])) == own
    assert said(lambda p: record(store.get(p, A, prop)["destinations"], "destination_id", d["destination_id"]), {"writer": person("writer", roles=("brand_editor",))}) == {"writer": "ROLE"}
    yes = {"decision": "approve", "expected_version": d["version"]}
    tried = answers({n: (store.decide_destination, team[n], A, prop, uuid.UUID(d["destination_id"]), yes) for n in own})
    assert tried == {"admin": "SELF_APPROVAL", "alias": "SELF_APPROVAL", "boss": "done"}
    assert record(store.get(team["boss"], A, prop)["destinations"], "destination_id", d["destination_id"])["why_not"] == "NOT_OPEN"

    # the proof of a permission
    account = ok(c.get("/sandbox/v1/accounts", headers=H("admin")))["items"][0]["account_id"]
    way = store.set_route(team["admin"], A, prop, {"platform": "whatsapp", "account_id": account, "format": "whatsapp_text", "action": "publish", "mode": "off", "expected_version": None})["routes"][0]
    look = lambda p: record(store.get(p, A, prop)["routes"], "route_id", way["route_id"])  # noqa: E731
    assert set(said(look).values()) == {"NOT_OPEN"}
    rid = uuid.UUID(str(way["route_id"]))
    v = store.route_evidence(team["admin"], A, prop, rid, {"expected_version": way["version"], "step": "declare", "reference": "folder: permission"})["routes"][0]["version"]
    assert said(look) == {**own, "boss": "NOT_CONNECTED"}
    assert said(look, {"approver": person("boss")}) == {"approver": "ROLE"}
    verify = {n: (store.route_evidence, team[n], A, prop, rid, {"expected_version": v, "step": "verify"}) for n in own}
    assert answers(verify) == {"admin": "SELF_APPROVAL", "alias": "SELF_APPROVAL", "boss": "ACCOUNT_NOT_CONNECTED"}

    def account_is(status: str) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("UPDATE social_accounts SET status = :s WHERE account_id = :a"), {"s": status, "a": account})

    account_is("connected_synthetic")
    assert said(look) == own
    assert answers(verify) == {"admin": "SELF_APPROVAL", "alias": "SELF_APPROVAL", "boss": "done"}
    account_is("draft")

    # the activation: on the page of the property and in the list of the launch
    def property_is(status: str, by: str | None) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("UPDATE properties SET status = :s, requested_by = :a, requested_at = CASE WHEN CAST(:a AS text) IS NULL THEN NULL ELSE now() END"
                              " WHERE property_id = :p"), {"s": status, "a": by, "p": prop})

    was = store.get(team["boss"], A, prop)["status"]
    property_is("requested", f"{A}-admin")
    assert said(lambda p: store.get(p, A, prop)) == own
    assert said(lambda p: record(store.launch(p, A)["properties"], "property_id", prop)) == own
    assert said(lambda p: record(store.launch(p, A)["properties"], "property_id", prop), {"approver": person("boss")}) == {"approver": "ROLE"}
    go = {"step": "activate", "expected_version": store.get(team["boss"], A, prop)["version"], "reason": "go"}
    tried = answers({n: (store.move, team[n], A, prop, go) for n in own})
    assert tried["admin"] == tried["alias"] == "SELF_APPROVAL" != tried["boss"]
    property_is(was, None)
    assert said(lambda p: store.get(p, A, prop)) == dict.fromkeys(own, "NOT_OPEN")

    # a right to a likeness: a Super Admin decides, also about what the same person recorded as the client's administrator
    ask = {"provider_id": "heygen", "kind": "avatar", "person_id": "look_two_people", "display_name": "A look", "custom": True, "subject": "employee", "consent_ref": "folder 7",
           "brands": [brand], "languages": [], "uses": ["presenter_segment"], "voice_ids": ["voice_a"], "expires_on": date(2099, 1, 1)}
    supers = {"admin": staff(), "alias": staff("staff-2", sign_in), "boss": staff("other-staff")}
    by_client = studio.request_right(team["admin"], tenant_id=A, body=ask)
    by_staff = studio.request_right(supers["admin"], tenant_id=A, body={**ask, "person_id": "look_by_staff"})
    licence = studio.request_right(supers["admin"], tenant_id=A, body={**ask, "person_id": "look_licence", "subject": "stock"})
    assert (by_client["why_not"], by_staff["why_not"], licence["why_not"]) == ("ROLE", "OWN_WORK", None)
    right = lambda r: lambda p: record(studio.rights(p, tenant_id=A), "right_id", r["right_id"])  # noqa: E731
    assert said(right(by_client), {n: supers[n] for n in ("alias", "boss")}) == {"alias": "OWN_WORK", "boss": None}
    assert said(right(by_staff), {n: supers[n] for n in ("admin", "boss")}) == {"admin": "OWN_WORK", "boss": None}
    assert said(right(licence), supers) == dict.fromkeys(supers)
    decided = answers({f"{k} <- {n}": (lambda p, r: studio.decide_right(p, str(r["right_id"]), tenant_id=A, decision="APPROVED", note="seen"), supers[n], r)
                       for k, r, n in (("client", by_client, "alias"), ("staff", by_staff, "admin"), ("client", by_client, "boss"), ("staff", by_staff, "boss"), ("licence", licence, "admin"))})
    assert decided == {"client <- alias": "SECOND_PERSON_REQUIRED", "staff <- admin": "SECOND_PERSON_REQUIRED", "client <- boss": "done", "staff <- boss": "done", "licence <- admin": "done"}

    # a version of an automation
    aid = ok(c.post("/sandbox/v1/automations", headers=H("admin"), json={"brand_id": brand, "name": "Two people", "template_id": "whatsapp_educational"}), 201)["automation_id"]
    version = lambda p: autos.get(p, A, aid)["versions"][0]  # noqa: E731
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE automation_versions SET state = 'VALIDATED' WHERE automation_id = CAST(:a AS uuid)"), {"a": aid})
    assert said(version) == own
    assert said(version, {"writer": person("writer", roles=("brand_editor",)), "staff": staff()}) == {"writer": "ROLE", "staff": "ROLE"}
    tried = answers({n: (autos.approve_version, team[n], A, aid, 1, "looked at it") for n in own})
    assert tried["admin"] == tried["alias"] == "SELF_APPROVAL" != tried["boss"]
    # and the fields reach the page
    seen = ok(c.get(f"/sandbox/v1/automations/{aid}", headers=H("admin")))["versions"][0]
    assert {"may_decide", "why_not"} <= seen.keys()
    assert {"may_decide", "why_not"} <= ok(c.get(P(A), headers=H("admin")))["destinations"][0].keys()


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


def test_a_registry_entry_and_a_piece_of_knowledge_say_who_may_check_them_as_the_check_does(c, world, db, settings):
    """Mission 46. "admin" wrote both, "alias" is another account of the same person, "boss" is somebody else."""
    from brain_nexus.core.authz import AuthError
    from brain_nexus.memory.intelligence import MemoryIntelligence
    from brain_nexus.publishing.registries.store import RegistryError, RegistryStore

    brand, store, memory = f"{A}-one", RegistryStore(db), MemoryIntelligence(db, settings)
    mine = store.record(person("admin"), brand, "consent", "m46-list", {"basis": "sign-up form", "purpose": "news"})["entry_id"]
    chunk = memory.ingest(person("admin"), brand, "Rye bread needs a warm place and time (made up).", source_kind="manual", source_ref="m46-two", origin="human", require_review=True)
    chunk = str(chunk.chunk_ids[0])

    def entry_says(p: Principal) -> tuple:
        shown = store.history(A, brand, "consent", "m46-list")
        store.say(p, A, brand, shown)
        return shown[0]["may_decide"], shown[0]["why_not"]

    def piece_says(p: Principal) -> tuple:
        with db.scoped(A, brand) as conn:
            shown = [dict(r) for r in conn.execute(text("SELECT chunk_id, actor_id, approval_state, (SELECT decision FROM memory_chunk_reviews r WHERE r.chunk_id = m.chunk_id)"
                                                        " AS review_decision FROM memory_chunks m WHERE brand_id = :b"), {"b": brand}).mappings()]
            memory.say(conn, p, shown)
        return next((x["may_decide"], x["why_not"]) for x in shown if str(x["chunk_id"]) == chunk)

    def check(p: Principal) -> tuple:
        out = []
        for act in (lambda: store.review(p, brand, mine, "APPROVED"), lambda: memory.review(p, brand, uuid.UUID(chunk), "APPROVED", "read it")):
            try:
                act()
                out.append("done")
            except RegistryError as e:
                out.append(e.code)
            except AuthError as e:
                out.append("SELF_REVIEW" if "SELF_APPROVAL" in str(e) else "FORBIDDEN")
        return tuple(out)

    for name in ("admin", "alias"):
        assert entry_says(person(name)) == piece_says(person(name)) == (False, "OWN_WORK"), name
        assert check(person(name)) == ("SELF_REVIEW", "SELF_REVIEW"), name
    nobody = person("boss", roles=("publisher",))
    assert entry_says(nobody) == piece_says(nobody) == (False, "ROLE") and check(nobody) == ("FORBIDDEN", "FORBIDDEN")
    shown = next(x for x in ok(c.get("/sandbox/v1/registries/consent/entries", headers=H("alias")))["items"] if x["entry_id"] == mine)
    assert (shown["may_decide"], shown["why_not"]) == (False, "OWN_WORK")  # and so does the page's own question
    assert next(x for x in ok(c.get("/sandbox/v1/knowledge", params={"brand_id": brand}, headers=H("admin")))["chunks"] if x["chunk_id"] == chunk)["may_decide"] is False
    assert entry_says(person("boss")) == piece_says(person("boss")) == (True, None) and check(person("boss")) == ("done", "done")
    assert entry_says(person("boss")) == piece_says(person("boss")) == (False, "NOT_OPEN")
