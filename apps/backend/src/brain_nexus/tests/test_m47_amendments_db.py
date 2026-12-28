"""Mission 47 (PROPOSED ADR-0080; migration 0129, throwaway database): a part of the amendment is in force only with the founder's decision, both recorded
reviews of the same file and all its evidence. Everything else, and every doubt, leaves the specification as it is. All people and digests are invented."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import amendment_evidence as E
from brain_nexus.core.amendments import PARTS, accepted
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.human_session import AGENT_MARKERS
from brain_nexus.infra import bootstrap
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import conftest
from brain_nexus.tests.amendment_support import DOCUMENT, add, forget, parts_in_force, pieces
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PAGE = "/sandbox/v1/platform/amendments"
OTHER = "b" * 64
WHO = {"founder": (["platform_admin"], "Fay Founder"), "admin": (["platform_admin"], "Adam Admin"), "lead": (["release_reviewer"], "Lea Lead"),
       "independent": (["release_reviewer"], "Ina Independent"), "stranger": (["release_reviewer"], "Sam Stranger"), "robot": (["platform_admin"], "Robo Robot"),
       "client": (["tenant_admin"], "Cleo Client")}


@pytest.fixture()
def office(monkeypatch: Any, db: Any, settings: Any, admin_engine: Any) -> Any:
    for k in AGENT_MARKERS:  # this suite may itself run in an AI or CI session; that case has a test of its own
        monkeypatch.delenv(k, raising=False)
    checks = {c: SimpleNamespace(item=c, result="success", simulated=False, reference="run 1", digest="e" * 64, at=datetime.now(timezone.utc))
              for p in E.EVIDENCE.values() for x in p.values() for c in x.checks}
    monkeypatch.setattr(E, "_release", lambda _c: (checks, None))
    monkeypatch.setattr(E, "NOT_BUILT", frozenset())
    tok = {k: secrets.token_urlsafe(32) for k in WHO}
    http = inprocess.build_client(settings, db, {tok[k]: {
        "actor_id": f"{k}@bn.test", "roles": roles, "tenant_id": T1 if k == "client" else operator_tenant(), "brand_id": None, "property_id": None, "human": k != "robot"}
        for k, (roles, _n) in WHO.items()})

    def call(k: str, path: str = "", body: dict[str, Any] | None = None, status: int | None = None) -> Any:
        r = http.request("POST" if body is not None else "GET", PAGE + path, headers={"Authorization": f"Bearer {tok[k]}"}, **({"json": body} if body is not None else {}))
        assert r.status_code == (status or (201 if body is not None else 200)), (r.status_code, r.text[:1200])
        return r.json()

    def decide(k: str = "founder", yes: tuple[int, ...] = (1, 4), status: int = 201, **kw: Any) -> Any:
        return call(k, "/decision", {"document_sha256": DOCUMENT, "answers": [{"part": n, "accepted": n in yes} for n in PARTS], "l00_actor": "lead@bn.test",
                                     "l06_actor": "independent@bn.test", "person_name": WHO[k][1], "accept": True, **kw}, status)

    def review(k: str, status: int = 201, **kw: Any) -> Any:
        d = call("founder")["decision"] or {"seq": 1, "decision_sha256": OTHER}
        return call(k, "/review", {"role": "L06" if k == "independent" else "L00", "decision_seq": d["seq"], "decision_sha256": d["decision_sha256"], "document_sha256": DOCUMENT,
                                   "result": "ACCEPTED", "remarks": "read completely", "person_name": WHO[k][1], "accept": True, **kw}, status)

    def prove(part: int, k: str = "founder", status: int = 201, **kw: Any) -> Any:
        """The installed release is invented: every fixed check passed. What lies outside the software stays open unless a person names it."""
        seen = call("founder")["parts"][part - 1]["evidence_seen"]
        return call(k, "/evidence", {"part": part, "seen": seen, "added": [{"item": i, "reference": "an invented letter"} for i, p in E.EVIDENCE[part].items() if p.record],
                                     "person_name": WHO[k][1], "accept": True, **kw}, status)

    def now() -> set[int]:
        with db.scoped(T1) as conn:  # asked by the work of a client, which reads no row of it
            assert conn.execute(text("SELECT count(*) FROM amendment_acceptances")).scalar_one() == 0
            return {n for n in PARTS if accepted(conn, n)}

    def clean() -> None:
        with admin_engine.begin() as c:
            forget(c)
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM release_records WHERE builder = 'independent@bn.test'"))
    clean()
    yield SimpleNamespace(call=call, decide=decide, review=review, prove=prove, now=now, db=db, checks=checks)
    clean()


def _err(r: Any) -> str:
    return r["error_code"]


def test_nothing_is_in_force_until_the_last_required_record_exists(office):
    assert office.now() == set() and office.call("founder")["decision"] is None
    s = office.decide()
    assert office.now() == set() and [p["missing"] for p in s["parts"]][:2] == [
        ["the review of the integration lead", "the review of the independent person", "a person confirms the evidence once"], ["the founder said no: the specification stays as it is"]]
    office.review("lead")
    office.prove(4)
    assert office.now() == set()
    office.review("independent")
    assert office.now() == {4}  # nobody confirmed the evidence of part 1, the others were declined
    s = office.prove(1)
    assert office.now() == {1, 4} and [p["in_force"] for p in s["parts"]] == [True, False, False, True, False, False]
    with office.db.scoped(T1) as conn:
        a = accepted(conn, 4)
        assert a and (a.document_sha256, a.decision_seq) == (DOCUMENT, s["decision"]["seq"]) and a.since.tzinfo
        with pytest.raises(ValueError):
            accepted(conn, 7)


def test_a_withdrawal_counts_at_once_and_a_new_decision_starts_again(office):
    office.decide(yes=(1, 4, 5))
    for n in (1, 4, 5):
        office.prove(n)
    office.review("lead"), office.review("independent")
    assert office.now() == {1, 4, 5}
    assert _err(office.call("stranger", "/withdrawal", {"part": 4, "reason": "no reason", "person_name": "Sam Stranger"}, 403)) == "FORBIDDEN"
    office.call("independent", "/withdrawal", {"part": 4, "reason": "a wrong post", "person_name": "Ina Independent"})
    assert office.now() == {1, 5}
    assert _err(office.prove(4, status=409)) == "AMENDMENT_EVIDENCE_CHANGED"  # a confirmed list is not confirmed again, and brings nothing back
    assert office.now() == {1, 5}
    s = office.call("admin", "/withdrawal", {"part": None, "reason": "everything stops", "person_name": "Adam Admin"})
    assert office.now() == set() and s["decision"]["withdrawn"] and not s["may_confirm_evidence"]
    assert _err(office.review("lead", 409)) == "AMENDMENT_OTHER_DECISION"
    office.decide(yes=(1,))
    assert office.now() == set() and {p["missing"][-1] for p in office.call("founder")["parts"][:1]} == {"a person confirms the evidence once"}
    office.prove(1), office.review("lead"), office.review("independent")
    assert office.now() == {1}
    office.decide(yes=(1,))  # a newer decision ends one that is in force, also when it says the same
    assert office.now() == set()


def test_another_file_another_person_and_a_no_open_nothing(office):
    office.decide(), office.prove(1), office.review("lead")
    assert _err(office.review("independent", 409, document_sha256=OTHER)) == "AMENDMENT_OTHER_DOCUMENT"
    assert _err(office.review("independent", 409, decision_sha256=OTHER)) == "AMENDMENT_OTHER_DECISION"
    assert _err(office.review("stranger", 409, role="L06")) == "AMENDMENT_NOT_YOUR_REVIEW"
    assert _err(office.review("lead", 409, role="L06")) == "AMENDMENT_NOT_YOUR_REVIEW"
    assert _err(office.review("independent", 409, person_name="fay  FOUNDER")) == "AMENDMENT_NOT_INDEPENDENT"
    assert _err(office.review("independent", 409, person_name="Lea Lead")) == "AMENDMENT_NOT_INDEPENDENT"
    office.review("independent", result="NOT_ACCEPTED")
    assert office.now() == set()
    office.review("independent")
    assert office.now() == {1}
    office.review("lead", result="NOT_ACCEPTED")  # the last word of each counts
    assert office.now() == set()
    assert _err(office.prove(2, status=409)) == "AMENDMENT_PART"  # declined


def test_the_server_fills_the_list_and_an_open_piece_is_never_assumed(office, monkeypatch, admin_engine):
    office.decide(yes=(1, 3, 4))
    s = office.call("founder")["parts"]
    assert [(x["source"], bool(x["digest"])) for x in s[0]["evidence"]] == [("release", True)] * 3 and "run 1" in s[0]["evidence"][0]["reference"]
    assert [x["source"] for x in s[2]["evidence"]] == ["release", "release", None] and s[2]["evidence"][2]["why"] == "no real invoice of a supplier was compared yet"
    assert s[3]["evidence"][0]["why"] == "no first real post was finished on youtube yet"
    assert _err(office.prove(4, status=409, added=[])) == "AMENDMENT_EVIDENCE"
    assert _err(office.prove(1, status=409, seen=OTHER)) == "AMENDMENT_EVIDENCE_CHANGED"
    for name, value in (("result", "failure"), ("result", "missing"), ("simulated", True)):
        was = getattr(office.checks["tests"], name)
        setattr(office.checks["tests"], name, value)
        x = office.call("founder")["parts"][0]["evidence"][0]
        assert x["reference"] is None and x["why"] and not x["by_person"]
        # nobody can write over what the software has to show
        assert _err(office.prove(1, status=409, added=[{"item": "SELF_REVIEW_REFUSED", "reference": "believe me"}])) == "AMENDMENT_EVIDENCE"
        setattr(office.checks["tests"], name, was)
    monkeypatch.undo()
    with office.db.scoped(operator_tenant()) as conn:  # without a known release: none
        assert {x["reference"] for p in E.found(conn).values() for x in p} == {None}
    with admin_engine.connect() as c, c.begin() as tx:  # the database takes no list with a hole
        c.execute(text(f"SELECT set_config('app.tenant_id', '{operator_tenant()}', true)"))
        d = c.execute(text("SELECT seq, decision_sha256 FROM amendment_acceptances WHERE kind = 'DECISION'")).one()
        for bad in ("[]", pieces(4), pieces(1, simulated=True), pieces(1, digest="x"), pieces(1, reference="")):
            with pytest.raises(DBAPIError, match="AMENDMENT_EVIDENCE"), c.begin_nested():
                add(c, kind="EVIDENCE", part=1, evidence=bad, decision_seq=d[0], decision_sha256=d[1], person_name="Fay Founder", actor_id="f", user_id="u")
        tx.rollback()


def test_a_piece_counts_only_when_its_tests_exist_in_this_program():
    here = Path(conftest.__file__).parent.parent

    def there(name):
        file, test = name.split("::")  # always one single test, never only a file
        return (here / file).exists() and f"\ndef {test}(" in (here / file).read_text(encoding="utf-8")
    missing = {i for p in E.EVIDENCE.values() for i, x in p.items() if not all(there(f) for f in x.tests)}
    assert missing == E.NOT_BUILT, "after a lane was joined: take the pieces whose tests are here now out of NOT_BUILT"
    assert all(bool(x.checks) != bool(x.record) for p in E.EVIDENCE.values() for x in p.values())


def test_records_of_this_application_are_linked(office, admin_engine):
    op = {"o": operator_tenant(), "t": T1}
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO release_records (release_id, tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa, human, expires_at, created_by, state,"
                       " started_at, ended_at, manifest_sha256) VALUES ('00000000-0000-4000-8000-000000000047', :o, 'First real post', :t, 'b', 'p', 'youtube', 'independent@bn.test',"
                       " 'two', 'three', now() + interval '1 day', 'one', 'passed', now(), now(), repeat('a', 64))"), op)
        c.execute(text("INSERT INTO release_events (tenant_id, release_id, event, detail, actor) VALUES (:o, '00000000-0000-4000-8000-000000000047', 'observed',"
                       " '{\"evidence\": \"receipt 77\"}', 'two')"), op)
    try:
        x = office.call("founder")["parts"][3]["evidence"][0]
        assert (x["source"], x["reference"]) == ("record", "First real post: receipt 77")
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM release_events WHERE release_id = '00000000-0000-4000-8000-000000000047'"))


def test_the_independent_person_is_no_founder_no_lead_and_no_builder(office, admin_engine):
    for bad in ("founder@bn.test", "FOUNDER@bn.test", "lead@bn.test", "agent:A52"):
        assert _err(office.decide(status=409, l06_actor=bad)) == "AMENDMENT_NOT_INDEPENDENT"
    office.decide(l00_actor="founder@bn.test")  # the founder may be the integration lead
    office.prove(1), office.review("founder"), office.review("independent")
    assert office.now() == {1}
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO release_records (tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa, human, expires_at, created_by) VALUES"
                       " (:o, 'A release', :t, 'b', 'p', 'youtube', 'independent@bn.test', 'two', 'three', now() + interval '1 day', 'one')"), {"o": operator_tenant(), "t": T1})
    assert _err(office.decide(status=409)) == "AMENDMENT_NOT_INDEPENDENT"


def test_no_workload_no_client_no_ai_session_and_no_unread_sentence(office, monkeypatch):
    for k in ("robot", "client"):
        assert office.call(k, status=403)
        assert office.decide(k, status=403)
    assert _err(office.decide("lead", status=403)) == "PLATFORM_ADMIN_REQUIRED"
    assert _err(office.decide(status=422, accept=False)) == "CONFIRMATION_REQUIRED"
    assert _err(office.decide(status=422, person_name="Fay")) == "FULL_NAME_REQUIRED"
    office.decide()
    monkeypatch.setenv("CLAUDECODE", "1")
    assert _err(office.decide(status=409)) == _err(office.review("lead", 409)) == _err(office.prove(1, status=409)) == "AGENT_OR_CI_SESSION"
    office.call("founder", "/withdrawal", {"reason": "always possible", "person_name": "Fay Founder"})


def test_the_database_keeps_the_rules_without_the_program(office, admin_engine, db):
    office.decide(), office.prove(1), office.review("lead"), office.review("independent")
    assert office.now() == {1}
    for sql in ("UPDATE amendment_acceptances SET parts = '{\"2\": true}' WHERE kind = 'DECISION'", "DELETE FROM amendment_acceptances", "TRUNCATE amendment_acceptances CASCADE"):
        for engine in (db.engine, admin_engine):
            with pytest.raises(DBAPIError), engine.begin() as c:
                c.execute(text(f"SELECT set_config('app.tenant_id', '{operator_tenant()}', true), set_config('app.platform_admin', 'on', true)"))
                c.execute(text(sql))
    with pytest.raises(DBAPIError), db.scoped(operator_tenant()) as conn:  # the application without the claim of the platform
        add(conn, kind="DECISION", parts='{"2": true}', l00_actor="x", l06_actor="y", person_name="Any Body", actor_id="any", user_id="u")
    with db.scoped(operator_tenant()) as conn:  # no setting of a session opens a part or shows a row to another client
        for k in ("app.amendments", "app.platform_admin"):
            conn.execute(text("SELECT set_config(:k, 'on', true)"), {"k": k})
        assert accepted(conn, 2) is None
    with db.scoped(T1) as conn:
        conn.execute(text("SELECT set_config('app.amendments', 'on', true)"))
        assert conn.execute(text("SELECT count(*) FROM amendment_acceptances")).scalar_one() == 0
    with pytest.raises(DBAPIError), admin_engine.begin() as c:  # a workload signs nothing
        c.execute(text(f"SELECT set_config('app.tenant_id', '{operator_tenant()}', true)"))
        add(c, kind="DECISION", parts='{"2": true}', l00_actor="x", l06_actor="y", person_name="Any Body", actor_id="agent:A44", user_id="u")
    assert office.now() == {1}


def test_down_and_up_again_and_a_record_stops_the_way_down(settings, admin_engine, db):
    try:
        with parts_in_force(admin_engine, 2):
            with db.scoped(T1) as conn:
                assert accepted(conn, 2) and accepted(conn, 1) is None
            conftest._GUARD_OF_0129["on"] = True
            with pytest.raises(Exception, match="AMENDMENT_PRESENT"):
                _alembic("downgrade", "0125_generation_activation")
        _alembic("downgrade", "0125_generation_activation")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('amendment_acceptances')")).scalar() is None
            assert c.execute(text("SELECT count(*) FROM pg_proc WHERE proname LIKE 'amendment%'")).scalar_one() == 0
            assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name LIKE 'amendment%'")).scalar_one() == 0
    finally:
        conftest._GUARD_OF_0129["on"] = False
        bootstrap.migrate(settings)
    with db.scoped(T1) as conn:
        assert not any(accepted(conn, n) for n in PARTS)
