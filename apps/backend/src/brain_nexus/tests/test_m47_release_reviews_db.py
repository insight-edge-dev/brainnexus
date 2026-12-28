"""Mission 47 (PROPOSED ADR-0080): three separate agents look at one exact release; the database keeps their rules. Throwaway database, invented release, stand-in model."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import release_ai_reviews as R
from brain_nexus.core.ai_governance import dump
from brain_nexus.core.clients import ClientStore, claim, operator_tenant
from brain_nexus.tests.test_m47_release_reviews import CHECKS, FILES

OP = operator_tenant()


@pytest.fixture()
def release(db, settings, admin_engine):
    ClientStore(db, settings).ensure_operator()

    def keep(**over):
        commit = uuid.uuid4().hex + "0" * 8
        with db.scoped(OP) as conn:
            return R.keep(conn, **{"commit": commit, "package_sha256": "b" * 64, "base": "f" * 40, "files": FILES, "checks": CHECKS, "kinds": {"routine": ["words.py"]}, "makers": ["a developer"], **over}), commit
    yield keep
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM ai_release_reviews"))
        x.execute(text("DELETE FROM ai_release_changes"))


def said(db, commit):
    with db.scoped(OP) as conn:
        return R.rows(conn, commit, "b" * 64)


def write(db, change_id, commit, role="reviewer", **over):
    rid = R.ROLES[role][0]
    v = {"review_id": uuid.uuid4(), "tenant_id": OP, "change_id": change_id, "commit_sha": commit, "package_sha256": "b" * 64, "role": role, "identity": R.WHO[role], "role_id": rid,
         "run_id": str(uuid.uuid4()), "answered": True, "verdict": "pass", "checks": dump([{"id": k, "state": "pass", "text": "x"} for k in R.REQUIRED[role]]), "evidence": dump([FILES[0]["path"]]),
         "findings": "fine", "uncertainty": "it was not started", "provider_id": "invented", "model_id": "m", "request_refs": '["r1"]', "synthetic": False,
         "valid_until": datetime.now(timezone.utc) + timedelta(days=30), **over}
    with db.scoped(OP) as conn:
        claim(conn, OP, platform=True)
        conn.execute(text(f"INSERT INTO ai_release_reviews ({', '.join(v)}) VALUES (" + ", ".join(f"CAST(:{k} AS jsonb)" if k in ("checks", "evidence", "request_refs") else f":{k}" for k in v) + ")"), v)


def test_three_agents_look_at_one_release_and_say_what_they_read(release, db, settings):
    change, commit = release()
    me = R.ReleaseReviews(db, settings)
    assert me.look(change) == {"reviewer": "pass", "verifier": "pass", "security": "pass"}
    got = said(db, commit)
    assert [r["role"] for r in got] == ["reviewer", "verifier", "security"] and len({r["agent"] for r in got}) == 3
    assert all(r["simulated"] and r["uncertainty"] and FILES[0]["path"] in r["evidence"] and r["commit"] == commit for r in got)  # a stand-in: it never counts
    assert me.look(change) and len(said(db, commit)) == 3  # nobody is asked twice
    with db.scoped(OP) as conn:
        assert R.rows(conn, commit, "c" * 64) == []  # another package of the same commit is another release


def test_nobody_reviews_the_own_work_not_even_with_another_name(release, db):
    change, commit = release(makers=["agent:A52@somewhere-else"])
    with pytest.raises(DBAPIError, match="AI_SELF_APPROVAL"):
        write(db, change, commit)
    change, commit = release()
    write(db, change, commit)
    for over in ({"role_id": "A52", "identity": "agent:A52@release-verifier"}, {"role_id": "A52", "identity": R.WHO["reviewer"]}):
        with pytest.raises(DBAPIError, match="AI_SELF_APPROVAL"):
            write(db, change, commit, "verifier", **over)
    write(db, change, commit, "verifier")


def test_a_pass_without_named_evidence_is_refused(release, db):
    change, commit = release()
    with pytest.raises(DBAPIError, match="AI_NO_EVIDENCE"):
        write(db, change, commit, evidence="[]")
    with pytest.raises(DBAPIError, match="AI_RELEASE_OTHER"):
        write(db, change, "e" * 40)
    with pytest.raises(DBAPIError, match="check constraint"):  # a stand-in is not written down as a real model
        write(db, change, commit, request_refs="[]")


def test_no_agent_passes_a_failed_fixed_check(release, db, settings):
    for bad, want in (("failure", "block"), ("missing", "hold")):
        change, commit = release(checks=[*CHECKS[:-1], {"id": "clients", "result": bad, "source": "run 1"}])
        got = R.ReleaseReviews(db, settings).look(change)
        assert got["security"] == want and got["verifier"] == want
        with pytest.raises(DBAPIError, match="AI_CHECK_MISSING|AI_RELEASE_ANSWERED"):
            write(db, change, commit, "security")
        change, commit = release(checks=[*CHECKS[:-1], {"id": "clients", "result": bad, "source": "run 1"}])
        with pytest.raises(DBAPIError, match="AI_CHECK_MISSING"):
            write(db, change, commit, "security")


def test_a_missing_or_doubtful_answer_and_a_disagreement_hold_the_release(release, db, settings):
    from brain_nexus.agents.central_brain.production_b9c_ai import StageAI

    def model(reply):
        class AI(StageAI):
            def run(self, key, inp):
                if reply is None and "ai_release_security" in self.tasks:
                    raise TimeoutError("no answer")
                out, prov = super().run(key, inp)
                if reply == "unsure" and key == "ai_release_check":
                    out["answers"][0]["reply"] = "unsure"
                return out, prov
        return AI
    change, commit = release()
    assert R.ReleaseReviews(db, settings, ai_factory=model("unsure")).look(change) == {"reviewer": "pass", "verifier": "hold", "security": "pass"}
    assert R.ReleaseReviews(db, settings).look(change)["verifier"] == "hold"  # asking again does not undo it
    with pytest.raises(DBAPIError, match="AI_RELEASE_ANSWERED"):
        write(db, change, commit, "verifier", synthetic=True, provider_id="mock", request_refs="[]")
    change, commit = release()
    assert R.ReleaseReviews(db, settings, ai_factory=model(None)).look(change)["security"] == "no answer"
    assert [r["role"] for r in said(db, commit)] == ["reviewer", "verifier"]  # missing, so the release waits
    assert R.ReleaseReviews(db, settings).look(change)["security"] == "pass"  # and it can be asked again


def test_nothing_of_it_changes_and_no_client_reads_it(release, db, settings):
    change, commit = release()
    R.ReleaseReviews(db, settings).look(change)
    for sql in ("UPDATE ai_release_reviews SET verdict = 'pass'", "DELETE FROM ai_release_reviews", "UPDATE ai_release_changes SET files = '[]'"):
        with pytest.raises(DBAPIError), db.scoped(OP) as conn:
            conn.execute(text(sql))
    with db.scoped("some-client") as conn:
        assert conn.execute(text("SELECT count(*) FROM ai_release_reviews")).scalar_one() == 0 == conn.execute(text("SELECT count(*) FROM ai_release_changes")).scalar_one()


def test_on_a_server_the_stand_in_is_never_asked(release, db, settings, monkeypatch):
    from brain_nexus.core import generation_activation as ga

    change, commit = release()
    monkeypatch.setattr(ga, "server", lambda s: "staging")
    assert set(R.ReleaseReviews(db, settings).look(change).values()) == {"no answer"} and said(db, commit) == []
