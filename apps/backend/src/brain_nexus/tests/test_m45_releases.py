"""Mission 45: named people, two checks and one trial per release, and what stays shut without them (throwaway database; the
manifests, keys and people are made up for these tests)."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import release_manifest as RM
from brain_nexus.core import release_records as RR
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import RELEASES
from brain_nexus.tests.wire import wire_errors

OP, A = "platform-operator", "m45r"
TOK: dict[str, str] = {}
TABLE: dict[str, dict] = {}
for _n in ("builder", "qa", "human", "other"):
    TOK[_n] = secrets.token_urlsafe(32)
    TABLE[TOK[_n]] = {"actor_id": f"m45r-{_n}", "roles": ["platform_admin"], "tenant_id": OP, "human": True}
TOK["client"] = secrets.token_urlsafe(32)
TABLE[TOK["client"]] = {"actor_id": "m45r-client", "roles": ["tenant_admin"], "tenant_id": A, "human": True}
R = "/sandbox/v1/platform/releases"
BUILD, NEXT = "a" * 64, "b" * 64


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45r-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    out = r.json()
    assert R not in str(r.request.url) or wire_errors(out) == []
    return out


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:600]


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45r-runs")))
    with inprocess.build_client(settings, db, TABLE) as client:
        ok(client.post("/sandbox/v1/platform/clients", headers=H("other"), json={
            "tenant_id": A, "display_name": "M45 release (synthetic)", "brands": [{"brand_id": f"{A}-one", "name": "One"}]}), 201)
        with admin_engine.begin() as x:
            x.execute(text("INSERT INTO properties VALUES (:p, :t, :b, 'standard-demo', 'STANDARD') ON CONFLICT DO NOTHING"),
                      {"p": f"{A}-prop", "t": A, "b": f"{A}-one"})
        yield client
    mp.undo()


@pytest.fixture(autouse=True)
def clean(admin_engine):
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in RELEASES:
            x.execute(text(f"DELETE FROM {t}"))


@pytest.fixture
def build(monkeypatch):
    """What this installation says about its own build."""
    def set_(sha: str | None, state: str = "VALID") -> None:
        m = {"manifest_sha256": sha, "created_at": "2026-12-01T00:00:00.000Z"} if sha else None
        monkeypatch.setattr(RM, "installed", lambda: m)
        monkeypatch.setattr(RM, "status", lambda: {"state": state if m else "NO_MANIFEST", "text": "", "manifest": m, "signed_at": None, "key_id": None})
    return set_


def body(**kw) -> dict:
    return {"name": "First release", "scope_tenant": A, "scope_brand": f"{A}-one", "scope_property": f"{A}-prop", "platform": "youtube",
            "builder": "m45r-builder", "qa": "m45r-qa", "human": "m45r-human",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=20)).isoformat(), **kw}


def check(c, who: str, i: str, gate: str, decision: str = "GO", proof: str | None = None):
    return c.post(f"{R}/{i}/decisions", headers=H(who), json={
        "gate": gate, "decision": decision, "evidence_sha256": hashlib.sha256((proof or str(uuid.uuid4())).encode()).hexdigest(),
        "evidence_name": "test report 7", "intent": "everything on the list was run"})


def codes(r: dict) -> list[str]:
    return [m["code"] for m in r["missing"]]


@pytest.fixture
def server(db, settings):
    """The same rules as a server would apply them; nothing is installed anywhere."""
    return RR.ReleaseRecords(db, replace(settings, env="staging"))


def person(name: str):
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    return Principal(actor_id=f"m45r-{name}", roles=frozenset({"platform_admin"}), human=True, scope=Scope(tenant_id=OP, brand_id=None, property_id=None))


@pytest.fixture
def launched(admin_engine):
    """A launch check (W25) of the brand that ended, as the Central Brain stores it."""
    made = []

    def run(said: str = "HELD", *, at: str = "2026-12-20T00:00:00Z", status: str = "HELD", brand: str = f"{A}-one", why: str = "") -> str:
        eid = str(uuid.uuid4())
        made.append(eid)
        with admin_engine.begin() as x:
            x.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                           " temporal_workflow_id, spec_workflow_id, status, objective, result, failure, created_at) VALUES (:e, :t, :b, 'm45r-qa', 'c', :k,"
                           " :h, :k, 'W25', :s, '{}'::jsonb, CAST(:r AS jsonb), CAST(:f AS jsonb), CAST(:at AS timestamptz))"),
                      {"e": eid, "t": A, "b": brand, "k": f"m45r-{eid}", "h": "0" * 64, "s": status, "at": at,
                       "r": json.dumps({"status": said} if said else {}), "f": json.dumps({"code": said, "message": why})})
        return eid

    yield run
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM brain_executions WHERE execution_id = ANY(CAST(:e AS uuid[]))"), {"e": made})


def test_a_serious_failure_of_the_launch_check_stops_the_launch_and_says_which(c, build, server, db, launched):
    """T084: everything else passed; the test that separates the clients failed."""
    build(BUILD)
    i = ok(c.post(R, headers=H("other"), json=body()), 201)["release_id"]
    ok(check(c, "qa", i, "T19"), 201)
    assert codes(ok(check(c, "human", i, "T47"), 201)) == ["NO_LAUNCH_CHECK", "NOT_A_SERVER"]
    launched(at="2026-11-01T00:00:00Z")  # older than the build: it checked something else
    launched(brand=f"{A}-two")
    with pytest.raises(RR.ClientError) as e:
        server.start(person("human"), i, "all optional tests passed")
    assert e.value.details == {"missing": ["NO_LAUNCH_CHECK"]}
    bad = launched("P0_OPEN", at="2026-12-21T00:00:00Z", why="P0 open: separation of clients: 1 failed")
    launched("", at="2026-12-22T00:00:00Z", status="RUNNING")  # one that still runs does not cover it up
    launched("HELD", at="2026-12-22T00:00:00Z", status="CANCELLED")
    r = ok(c.get(R, headers=H("qa")))["items"][0]
    m = next(x for x in r["missing"] if x["code"] == "P0_OPEN")
    assert "separation of clients: 1 failed" in m["text"] and "m45r-builder" in m["text"] and m["href"] == f"/executions/workflow/{bad}"
    with pytest.raises(RR.ClientError) as e:
        server.start(person("human"), i, "all optional tests passed")
    assert e.value.details == {"missing": ["P0_OPEN"]}

    def shut():
        with db.scoped(A) as conn:
            return RR.live_refusal(conn, "staging", A, f"{A}-one", f"{A}-prop", "youtube")

    assert shut() == RR.NEEDED
    launched(at="2026-12-23T00:00:00Z")  # corrected and checked again
    assert server.start(person("human"), i, "all checks passed")["state"] == "canary" and shut() is None
    launched("P0_OPEN", at="2026-12-24T00:00:00Z", why="P0 open: a post was sent twice")
    assert shut() == RR.NEEDED  # found during the trial: the way is shut at once


def test_three_different_people_one_exact_place_and_an_end(c, build):
    build(None)
    no(c.post(R, headers=H("client"), json=body()), 403, "PLATFORM_ADMIN_REQUIRED")
    no(c.get(R, headers=H("client")), 403, "PLATFORM_ADMIN_REQUIRED")
    no(c.post(R, headers=H("other"), json=body(human="M45R-Builder")), 422, "THREE_PEOPLE_REQUIRED")
    no(c.post(R, headers=H("other"), json=body(scope_property="nothing")), 404, "NOT_FOUND")
    no(c.post(R, headers=H("other"), json=body(expires_at="2020-01-01T00:00:00Z")), 422, "VALIDATION_FAILED")
    r = ok(c.post(R, headers=H("other"), json=body()), 201)
    assert (r["state"], codes(r)) == ("open", ["NO_MANIFEST", "NOT_SIGNED", "T19", "T47", "NO_LAUNCH_CHECK", "NOT_A_SERVER"])
    no(check(c, "qa", r["release_id"], "T19"), 409, "NO_MANIFEST")  # nobody decides about a build that is not known
    assert [x["release_id"] for x in ok(c.get(R, headers=H("qa")))["items"]] == [r["release_id"]]


def test_only_the_named_person_decides_in_order_and_a_proof_counts_once(c, build, db, launched):
    launched()
    build(BUILD)
    i = ok(c.post(R, headers=H("other"), json=body()), 201)["release_id"]
    no(check(c, "builder", i, "T19"), 403, "NOT_YOUR_CHECK")
    no(check(c, "human", i, "T19"), 403, "NOT_YOUR_CHECK")
    no(check(c, "human", i, "T47"), 409, "ORDER")
    ok(check(c, "qa", i, "T19", proof="one"), 201)
    no(check(c, "qa", i, "T19", proof="one"), 409, "ALREADY_USED")
    no(check(c, "human", i, "T47", proof="one"), 409, "ALREADY_USED")
    assert codes(ok(check(c, "human", i, "T47"), 201)) == ["NOT_A_SERVER"]
    # a newer HOLD counts more than the older GO, and another build needs its own checks
    assert codes(ok(check(c, "qa", i, "T19", "HOLD"), 201)) == ["T19", "NOT_A_SERVER"]
    ok(check(c, "qa", i, "T19"), 201)
    build(NEXT)
    r = ok(c.get(R, headers=H("qa")))["items"][0]
    assert codes(r) == ["T19", "T47", "NOT_A_SERVER"] and not any(d["for_this_build"] for d in r["decisions"])
    with pytest.raises(DBAPIError), db.scoped(OP) as conn:  # the database holds the same rule
        conn.execute(text("INSERT INTO release_decisions (tenant_id, scope_tenant, release_id, gate, decision, manifest_sha256, evidence_sha256,"
                          " evidence_name, intent, decided_by) VALUES (:o, :a, :r, 'T47', 'GO', :m, :e, 'report', 'made up', 'm45r-builder')"),
                     {"o": OP, "a": A, "r": uuid.UUID(i), "m": NEXT, "e": "c" * 64})
    with pytest.raises(DBAPIError), db.scoped(OP) as conn:
        conn.execute(text("UPDATE release_decisions SET decision='GO'"))


def test_the_trial_starts_only_on_a_server_with_a_signed_build_and_ends_by_what_was_seen(c, build, server, launched):
    launched()
    build(BUILD)
    i = ok(c.post(R, headers=H("other"), json=body()), 201)["release_id"]
    ok(check(c, "qa", i, "T19"), 201)
    ok(check(c, "human", i, "T47"), 201)
    no(c.post(f"{R}/{i}/canary", headers=H("human"), json={"reason": "all checks passed"}), 409, RR.NEEDED)  # not on this computer
    build(BUILD, "UNSIGNED")
    with pytest.raises(RR.ClientError) as e:
        server.start(person("human"), i, "all checks passed")
    assert e.value.details == {"missing": ["NOT_SIGNED"]}
    build(BUILD)
    with pytest.raises(RR.ClientError, match="only m45r-human"):
        server.start(person("qa"), i, "all checks passed")
    assert server.start(person("human"), i, "all checks passed")["state"] == "canary"
    second = ok(c.post(R, headers=H("other"), json=body(name="Second release")), 201)
    assert "ANOTHER_TRIAL" in codes(second)
    with pytest.raises(RR.ClientError) as e:
        server.finish(person("qa"), i, "passed", "it looks good")
    assert e.value.code == "NOTHING_OBSERVED"
    server.observe(person("other"), i, "one video is private on the channel", "receipt 12 in the publication history")
    with pytest.raises(RR.ClientError, match="only m45r-qa"):
        server.finish(person("human"), i, "passed", "it looks good")
    done = server.finish(person("qa"), i, "passed", "seen on the channel")
    assert (done["state"], [x["event"] for x in done["events"]]) == (
        "passed", ["recorded", "decided", "decided", "canary_started", "observed", "canary_passed"])
    no(c.post(f"{R}/{i}/finish", headers=H("other"), json={"result": "rolled_back", "reason": "too late"}), 409, "WRONG_STATE")


def test_live_stays_shut_for_every_other_place_build_and_after_a_rollback(c, build, server, db, launched):
    launched()
    def shut(env="staging", brand=f"{A}-one", prop: str | None = f"{A}-prop", platform="youtube"):
        with db.scoped(A) as conn:
            return RR.live_refusal(conn, env, A, brand, prop, platform)

    build(BUILD)
    assert shut() == RR.NEEDED and shut("dev") is None
    i = ok(c.post(R, headers=H("other"), json=body()), 201)["release_id"]
    ok(check(c, "qa", i, "T19"), 201)
    ok(check(c, "human", i, "T47"), 201)
    assert shut() == RR.NEEDED  # both checks passed, and still nobody started the trial
    server.start(person("human"), i, "all checks passed")
    assert shut() is None
    assert {shut(platform="whatsapp"), shut(prop="other"), shut(prop=None), shut(brand="other")} == {RR.NEEDED}
    build(BUILD, "INVALID")
    assert shut() == RR.NEEDED
    build(NEXT)
    assert shut() == RR.NEEDED
    build(BUILD)
    server.finish(person("other"), i, "rolled_back", "wrong picture on the channel")
    assert shut() == RR.NEEDED


def test_a_client_reads_no_other_place_and_no_history(c, build, db):
    build(BUILD)
    ok(c.post(R, headers=H("other"), json=body()), 201)
    with db.scoped(A) as conn:
        assert conn.execute(text("SELECT count(*) FROM release_records")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM release_events")).scalar() == 0
    with db.scoped("m45r-stranger") as conn:
        assert conn.execute(text("SELECT count(*) FROM release_records")).scalar() == 0


def test_a_key_is_refused(c, build):
    build(BUILD)
    fake = "sk-" + "a1B2" * 12
    r = c.post(R, headers=H("other"), json=body(name=f"release {fake}"))
    no(r, 422, "SECRET_REFUSED")
    assert fake not in json.dumps(r.json())
