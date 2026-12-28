"""The releases of a server (PROPOSED ADR-0082, migration 0131; throwaway database). A stand-in plays the program of the server; proofs come from a
throwaway authority. The amendment is accepted by nobody: where a test needs it, it answers the question itself, in this process only."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import amendments as AM
from brain_nexus.core import release_center as C
from brain_nexus.core import release_reviews as RV
from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.core.human_session import AGENT_MARKERS
from brain_nexus.core.release_evidence import release_evidence
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.m47_release import BASE, authority, package, proof
from brain_nexus.tests.test_m47_release_rules import review

PAGE = "/sandbox/v1/release-center"
APP = "apps/backend/src/brain_nexus/"
ROUTINE, SENSITIVE, HELD = [["M", APP + "core/priorities.py"]], [["M", APP + "connectors/heygen.py"]], [["M", APP + "core/release_gate.py"]]
PEOPLE = {"owner": "platform_admin", "second": "platform_admin", "robot": "platform_admin", "reviewer": "financial_reviewer"}
GRANT = {"kinds": ["routine"], "first_production": False, "timezone": "Asia/Kolkata", "weekdays": [1, 2, 3, 4, 5, 6, 7], "from_minute": 0, "to_minute": 0,
         "per_week": 5, "trial_minutes": 30, "accept": True}


@pytest.fixture
def s(db, settings, admin_engine, monkeypatch):
    """A test server with its page, its people and the stand-in of its program."""
    drop_m44_rows(admin_engine)
    trust = authority()[1]
    for k in AGENT_MARKERS:
        monkeypatch.delenv(k, raising=False)
    tok = {k: secrets.token_urlsafe(32) for k in PEOPLE}
    http = inprocess.build_client(settings, db, {tok[k]: {"actor_id": f"{k}@bn.test", "roles": [r], "tenant_id": operator_tenant(), "brand_id": None,
                                                          "property_id": None, "human": k != "robot"} for k, r in PEOPLE.items()})
    monkeypatch.setenv("BN_ENV", "staging")
    monkeypatch.setattr("brain_nexus.core.release_provenance.load_trust", lambda *_a: trust)
    center = C.ReleaseCenter(db, settings, trust)

    def call(k, method, path="", body=None, status=200):
        r = http.request(method, PAGE + path, headers={"Authorization": f"Bearer {tok[k]}"}, **({"json": body} if body is not None else {}))
        assert r.status_code == status, (r.status_code, r.text[:1500])
        return r.json()

    def offer(n: str = "a", changed=ROUTINE, base: str = BASE, makers=("maker@bn.test",), **kw):
        raw = package(n * 40, **kw)
        return center.offer(package=raw, bundle=proof(raw), base=base, changed=changed, sources={}, makers=list(makers))["candidate_id"]

    x = SimpleNamespace(
        call=call, offer=offer, center=center, db=db, engine=admin_engine, see=lambda k="owner": call(k, "GET"), next=lambda base=BASE: center.next_release(installed=base),
        decide=lambda cid, decision="go", k="owner", status=201, **kw: call(k, "POST", f"/releases/{cid}/decision", {"decision": decision, "accept": True, **kw}, status),
        grant=lambda status=201, k="owner", **kw: call(k, "POST", "/authorization", {**GRANT, **kw}, status), n=iter(range(1, 900)))
    x.told = lambda run, *events: center.told(run_id=run, events=[{"number": next(x.n), "event": e, "at": datetime.now(timezone.utc), "detail": {}} for e in events])
    x.conditions = lambda: {c["id"]: c["state"] for c in x.see()["releases"][0]["conditions"]}

    def accepted():
        monkeypatch.setattr(AM, "accepted", lambda _conn, part: True if part in (AM.RELEASE_REVIEW, AM.RELEASE_APPROVAL) else None)
        x.reviews = lambda commit, sha: [review(r, commit=commit, package_sha256=sha, at=datetime.now(timezone.utc) - timedelta(hours=1),
                                                expires_at=datetime.now(timezone.utc) + timedelta(days=1)) for r in RV.ROLES]
        monkeypatch.setattr(RV, "reviews", lambda _conn, commit, sha: x.reviews(commit, sha))

    x.accept = accepted
    yield x
    drop_m44_rows(admin_engine)


def change(x, sql: str, **kw) -> None:
    with x.engine.begin() as c:  # what a test cannot wait for; no code of the application can do this
        c.execute(text("SET LOCAL session_replication_role = replica"))
        assert c.execute(text(sql), kw).rowcount


def tell_time(x, hours: int = 4) -> None:
    change(x, "UPDATE release_candidate_events SET at = at - make_interval(hours => :h) WHERE event = 'announced'", h=hours)


# ---- by hand: one confirmation -----------------------------------------------------------------------------------------------------------
def test_one_person_orders_a_release_on_the_test_server_and_the_program_does_the_rest(s):
    assert s.next()["why"] == ["There is no release for this server."]
    cid = s.offer(changed=[*ROUTINE, *HELD])
    assert s.offer(changed=[*ROUTINE, *HELD]) == cid  # brought twice, kept once
    v = s.see()
    assert v["state"] == "people" and not v["accepted"] and not v["may_grant"] and v["releases"][0]["may_install"] and not v["releases"][0]["may_check"]
    assert [k["id"] for k in v["releases"][0]["kinds"]] == ["routine", "release_controls"]
    assert s.next()["run"] is None and s.grant(409)["error_code"] == "RELEASE_NEEDS_PEOPLE"
    assert s.decide(cid, status=422, accept=False)["error_code"] == "CONFIRMATION_REQUIRED"
    v = s.decide(cid)
    assert v["releases"][0]["state"] == "ready" and not v["releases"][0]["may_install"]
    run = s.next()["run"]
    assert run["commit"] == "a" * 40 and run["ordered"] and run["trial_minutes"] == C.ORDER_TRIAL and run["package_sha256"] == v["releases"][0]["package_sha256"]
    assert s.next()["open"] == run["run_id"]  # one at a time
    assert s.center.still(run_id=run["run_id"]) == {"go": True, "settled": False, "why": []}
    s.told(run["run_id"], "images", "stopping", "backup", "switching", "installed", "healthy", "trial", "finished")
    v = s.see()
    r = v["runs"][0]
    assert r["state"] == "installed" == v["releases"][0]["state"] and r["allowed_by"] == "owner@bn.test" and r["ordered"] and not r["real"] and "REHEARSAL" in r["trust"]
    assert len(r["events"]) == 8 and v["stopped"] is None
    assert s.next()["run"] is None and s.decide(cid, status=409)["error_code"] == "RELEASE_HELD"  # never twice


def test_nobody_else_orders_and_no_session_of_an_ai(s, monkeypatch):
    cid = s.offer()
    assert s.decide(cid, k="robot", status=403)["error_code"] == "FORBIDDEN" and s.call("reviewer", "GET", status=403)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert {s.decide(cid, status=409)["error_code"], s.call("owner", "POST", "/stop", {}, 409)["error_code"]} == {"AGENT_OR_CI_SESSION"}
    monkeypatch.delenv("CLAUDECODE")
    assert s.decide(str(uuid.uuid4()), status=404) and s.decide(cid, status=422, reason="token sk-" + "a1B2" * 12)["error_code"] == "SECRET_REFUSED"
    monkeypatch.setenv("BN_ENV", "dev")
    assert not s.see()["server"] and s.decide(cid, status=409)["error_code"] == "RELEASE_NOT_A_SERVER"
    with pytest.raises(ClientError, match="only on a server"):
        s.next()


@pytest.mark.parametrize("kw", [{"failed": ["tests"]}, {"without": ["rehearsal_release"]}, {"failed": ["secrets"]}])
def test_no_order_and_no_authorization_passes_a_failed_or_missing_check(s, kw):
    s.accept()
    s.grant()
    cid = s.offer(**kw)
    assert s.next()["run"] is None and not s.see()["releases"][0]["may_install"]
    assert s.decide(cid, status=409)["details"]["missing"] == [(kw.get("failed") or kw.get("without"))[0]]


def test_a_refusal_is_for_ever_and_a_stop_ends_an_order(s):
    cid = s.offer()
    s.decide(cid)
    s.call("second", "POST", "/stop", {}, 201)
    assert s.next()["run"] is None  # the order was given before the stop
    s.decide(cid)
    run = s.next()["run"]
    s.call("second", "POST", "/stop", {"reason": "wait please"}, 201)
    assert not s.center.still(run_id=run["run_id"])["go"]
    s.told(run["run_id"], "stopped")
    other = s.offer("c")
    s.decide(other, "refused", reason="not this one")
    assert s.decide(other, status=409)["error_code"] == "RELEASE_HELD" and s.next()["run"] is None
    with pytest.raises(DBAPIError, match="RELEASE_REFUSED"), s.db.scoped(operator_tenant()) as conn:  # and the database says the same
        conn.execute(text("INSERT INTO release_candidate_events (tenant_id, candidate_id, event, words, actor_id, human_name) VALUES (:t, :c, 'go', 'install it', 'x', 'Any Body')"),
                     {"t": operator_tenant(), "c": other})
    change(s, "UPDATE release_candidate_events SET at = at - interval '25 hours' WHERE event = 'go'")
    assert s.next()["run"] is None


def test_the_main_server_needs_two_people_who_did_not_make_it(s, monkeypatch):
    monkeypatch.setenv("BN_ENV", "production")
    cid = s.offer(makers=("maker@bn.test", "OWNER@bn.test"))
    assert s.decide(cid, status=409)["error_code"] == "RELEASE_OWN_WORK" == s.decide(cid, "checked", status=409)["error_code"]
    cid = s.offer("c")
    v = s.see()["releases"][0]
    assert not v["may_install"] and v["may_check"] and s.decide(cid, status=409)["details"]["missing"] == ["people"]
    s.decide(cid, "checked")
    assert s.decide(cid, status=409)["details"]["missing"] == ["people"]  # the same person twice is one person
    assert s.see("second")["releases"][0]["may_install"]
    s.decide(cid, k="second")
    run = s.next()["run"]
    assert run and s.see()["runs"][0]["first_production"]


# ---- by itself ------------------------------------------------------------------------------------------------------------------------------
def test_a_release_starts_by_itself_only_inside_everything(s):
    s.accept()
    s.offer()
    assert s.next()["run"] is None and s.conditions()["policy_no_policy"] == "person"
    assert s.grant(422, kinds=["irreversible"])["error_code"] == "RELEASE_KIND_NOT_ALLOWED" and s.grant(422, accept=False) and s.grant(409, timezone="Mars/Base")
    v = s.grant()
    assert v["state"] == "on" and v["policy"]["expires_at"] is None and v["policy"]["human_name"] == "owner@bn.test"
    good = s.reviews
    s.reviews = lambda *_a: []
    assert s.next()["run"] is None and s.conditions()["review_reviewer"] == "missing"
    s.reviews = lambda c, p: [*good(c, p)[:2], review("security", commit=c, package_sha256=p, verdict="hold", at=datetime.now(timezone.utc) - timedelta(minutes=1),
                                                      expires_at=datetime.now(timezone.utc) + timedelta(days=1))]
    assert s.next()["run"] is None and s.conditions()["review_agree"] == "person"
    s.reviews = good
    run = s.next()["run"]
    assert run and not run["ordered"] and run["trial_minutes"] == 30
    s.told(run["run_id"], "switching", "going_back", "went_back")
    v = s.see()
    assert v["state"] == "off" and v["stopped"]["by"] == "The server itself" and v["may_reopen"] and v["runs"][0]["state"] == "went_back"
    s.offer("c")
    assert s.next()["run"] is None
    s.grant()
    assert s.next()["run"] is None and s.conditions()["policy_stopped"] == "person"  # a new authorization does not lift a stop
    s.call("owner", "POST", "/reopen", {"reason": "I looked at it"}, 201)
    assert s.next()["run"]["commit"] == "c" * 40


def test_a_sensitive_release_is_announced_four_hours_before_and_can_be_stopped(s):
    def told():
        with s.db.scoped(operator_tenant()) as conn:   # the tests before this one share the database
            return conn.execute(text("SELECT title FROM client_notifications WHERE tenant_id=:t AND kind='release.automation' AND title LIKE '%four hours%'"),
                                {"t": operator_tenant()}).scalars().all()
    before = told()
    s.accept()
    s.grant(kinds=["routine", "providers"])
    cid = s.offer(changed=SENSITIVE)
    assert s.next()["run"] is None and s.next()["run"] is None and s.conditions()["notice"] == "waiting"
    assert told() == [*before, "A release starts by itself in four hours"]   # said once, however often the server asks
    tell_time(s, 3)
    assert s.next()["run"] is None
    tell_time(s, 1)
    s.decide(cid, "refused")
    assert s.next()["run"] is None
    s.offer("c", changed=SENSITIVE)
    assert s.next()["run"] is None
    tell_time(s)
    assert s.next()["run"]["commit"] == "c" * 40


def test_the_release_controls_and_a_kind_outside_wait_for_a_person(s):
    s.accept()
    s.grant()
    for n, files in (("c", HELD), ("d", SENSITIVE), ("e", [["M", "unknown/file.bin"]])):
        cid = s.offer(n, changed=files)
        assert s.next()["run"] is None and s.conditions()["kind"] == "person"
        s.decide(cid)
        run = s.next()["run"]
        assert run["ordered"]
        s.told(run["run_id"], "finished")


def test_the_first_production_release_needs_its_own_permission(s, monkeypatch):
    monkeypatch.setenv("BN_ENV", "production")
    s.accept()
    s.grant()
    s.offer()
    assert s.next()["run"] is None and s.conditions()["kind"] == "person"
    s.grant(first_production=True)
    assert s.next()["run"] is None and s.conditions()["notice"] == "waiting"
    tell_time(s)
    run = s.next()["run"]
    s.told(run["run_id"], "finished")
    s.offer("c")
    assert s.next()["run"]["commit"] == "c" * 40  # the second is an ordinary one
    assert [r["first_production"] for r in s.see()["runs"]] == [False, True]


def test_time_number_end_and_incident_each_hold_it(s):
    s.accept()
    s.offer()
    now = datetime.now(timezone.utc)
    minute = now.hour * 60 + now.minute
    s.grant(timezone="UTC", from_minute=(minute + 60) % 1440, to_minute=(minute + 120) % 1440)
    assert s.next()["run"] is None and s.conditions()["policy_outside_hours"] == "waiting"
    s.grant(days=1)
    change(s, "UPDATE release_policies SET at = at - interval '2 days', expires_at = expires_at - interval '2 days' WHERE expires_at IS NOT NULL")
    assert s.conditions()["policy_policy_over"] == "person"
    s.grant()
    s.call("second", "POST", "/authorization/end", {}, 201)
    assert s.next()["run"] is None and s.see()["policy"] is None
    s.grant(per_week=1)
    change(s, "INSERT INTO guardian_incidents (tenant_id, title, severity, what_happened, scope_level, scope_key, opened_by, opened_key) VALUES (:t, 'An outage',"
              " 'critical', 'nothing could be opened', 'global', 'all', 'x', 'x')", t=operator_tenant())
    cid = s.see()["releases"][0]["candidate_id"]
    assert s.next()["run"] is None and s.conditions()["policy_incident_open"] == "person"
    assert s.call("owner", "POST", "/reopen", {}, 409)["error_code"] == "RELEASE_INCIDENT_OPEN" and s.decide(cid, status=409)  # not even by hand
    change(s, "UPDATE guardian_incidents SET state = 'closed', repair = 'it was restarted', repair_proof = 'the page', repaired_by = 'y', repaired_key = 'y', cause = 'server',"
              " repaired_at = now(), closed_by = 'z', closed_key = 'z', close_note = 'it runs', closed_at = now()")
    assert s.next()["run"] is None and s.conditions()["policy_incident_since"] == "person"
    s.call("owner", "POST", "/reopen", {}, 201)
    s.told(s.next()["run"]["run_id"], "finished")
    s.offer("c")
    assert s.next()["run"] is None and s.conditions()["policy_week_full"] == "waiting"


def test_an_authorization_without_the_accepted_amendment_starts_nothing(s, monkeypatch):
    s.accept()
    s.grant()
    s.offer()
    run = s.next()["run"]
    monkeypatch.setattr(AM, "accepted", lambda *_a: None)
    assert not s.center.still(run_id=run["run_id"])["go"]  # asked again right before the server is touched
    s.told(run["run_id"], "stopped")
    s.call("owner", "POST", "/reopen", {}, 201)
    s.offer("c")
    assert s.next()["run"] is None and s.see()["state"] == "people"


# ---- what the server reports, and what others read -----------------------------------------------------------------------------------------------
def test_every_step_once_and_a_person_settles_what_did_not_come_back(s):
    cid = s.offer()
    s.decide(cid)
    run = s.next()["run"]["run_id"]
    steps = [{"number": 1, "event": "switching", "at": datetime.now(timezone.utc), "detail": {"words": "key sk-" + "a1B2" * 12}},
             {"number": 2, "event": "needs_person", "at": datetime.now(timezone.utc)}]
    assert s.center.told(run_id=run, events=steps) == {"kept": 2} and s.center.told(run_id=run, events=steps) == {"kept": 0}
    v = s.see()
    assert v["runs"][0]["state"] == "needs_person" and v["may_reopen"] and "sk-a1B2" not in json.dumps(v)
    s.offer("c")
    assert s.next()["open"] == run
    v = s.call("owner", "POST", "/reopen", {"reason": "restored by hand"}, 201)
    assert v["runs"][0]["state"] == "settled" and s.center.still(run_id=run)["settled"]
    with pytest.raises(ClientError):
        s.center.told(run_id=str(uuid.uuid4()), events=[])


def test_the_proven_checks_of_a_release_are_read_by_others_without_a_form(s):
    def read(commit):
        with s.db.scoped(operator_tenant()) as conn:
            return release_evidence(conn, commit, authority()[1])

    assert read(BASE) == [] and read("a" * 40) == []
    s.offer("b", changed=[], failed=["pages"])  # the release that runs here
    got = {e.item: e for e in read(BASE)}
    assert got["tests"].result == "success" and got["pages"].result == "failure" and got["tests"].simulated and "actions/runs" in got["tests"].reference
    assert len(got["tests"].digest) == 64 and s.see()["releases"] == [] and s.next()["why"] == ["There is no release for this server."]
    with s.db.scoped(operator_tenant()) as conn:
        assert release_evidence(conn, BASE, {**authority()[1], "ref": "refs/heads/x"}) == []  # a proof this server does not trust proves nothing


def test_a_wrong_proof_is_not_even_kept(s):
    raw = package()
    for bundle, code in ((None, "RELEASE_PROOF_MISSING"), (proof(package("c" * 40)), "RELEASE_OTHER_PACKAGE"), (proof(raw, ref="refs/heads/x"), "RELEASE_PROOF_INVALID")):
        with pytest.raises(ClientError) as e:
            s.center.offer(package=raw, bundle=bundle, base=BASE, changed=ROUTINE, sources={}, makers=[])
        assert e.value.code == code
    assert s.see()["releases"] == []


def test_the_database_itself_refuses_what_no_program_may_do(s):
    s.accept()
    cid = s.offer(changed=HELD)
    v = s.grant()
    row = {"t": operator_tenant(), "c": cid, "a": "a" * 40, "f": BASE, "p": v["policy"]["seq"], "g": None}
    sql = ("INSERT INTO release_runs (tenant_id, environment, candidate_id, commit_sha, from_commit, policy_seq, go_seq, first_production, basis)"
           " VALUES (:t, 'staging', :c, :a, :f, :p, :g, false, '{}')")
    for kw, said in (({}, "RELEASE_NEEDS_PERSON"), ({"a": "d" * 40}, "RELEASE_NOT_THIS"), ({"p": None, "g": 1}, "RELEASE_NO_ORDER"), ({"p": None}, "num_nonnulls|check constraint|RELEASE_NOT")):
        with pytest.raises(DBAPIError, match=said), s.db.scoped(operator_tenant()) as conn:
            conn.execute(text(sql), {**row, **kw})
    for kind, actor, name in (("GRANT", "agent:x", "Agent X"), ("REOPEN", "service:x", None), ("STOP", "service:x", None)):
        with pytest.raises(DBAPIError), s.db.scoped(operator_tenant()) as conn:
            conn.execute(text("INSERT INTO release_policies (tenant_id, environment, kind, words, actor_id, human_name) VALUES (:t, 'staging', :k, 'some words', :a, :n)"),
                         {"t": operator_tenant(), "k": kind, "a": actor, "n": name})
    for sql in ("UPDATE release_policies SET words = 'other words'", "DELETE FROM release_candidates"):
        with pytest.raises(DBAPIError), s.db.scoped(operator_tenant()) as conn:
            conn.execute(text(sql))
