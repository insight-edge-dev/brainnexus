"""Mission 45 (TR08-04): a good and a bad example for each of the 65 roles, and the judgement of a named person about them.

The examples are invented, what they say about a role is not: each names an automatic test, and this file checks that it exists and
belongs to the role. The people and judgements below are made up for the throwaway database.
"""

from __future__ import annotations

import ast
import secrets
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import role_examples as X
from brain_nexus.agents.central_brain.role_contracts import CONTRACTS
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.agents.central_brain.prompt_release import TARGET_OF, refused
from brain_nexus.app import create_app
from brain_nexus.core import role_judgements as J
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import operator_tenant
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_cb_b7d_prompt_review import _chain, _inp, _review, reg  # noqa: F401 (reg: fixture)

HERE = Path(__file__).parent
URL, B = "/sandbox/v1/work-registry/examples", "brand-a1"
OWN = "test_m45_role_examples::"
SAID = {"good_is_right": True, "bad_is_wrong": True, "verdict": "fits", "finding": "Both examples fit what I saw. (made up for a test)",
        "person_name": "Test Person", "evidence_ref": "made-up note of a test", "independent": True, "replaces": None}


# ---- the examples --------------------------------------------------------------------------------------------------------
def test_every_role_has_one_good_and_one_bad_example():
    assert set(X.EXAMPLES) == set(CONTRACTS) and len(X.EXAMPLES) == 65
    for role, (good, bad) in X.EXAMPLES.items():
        assert all(len(t) >= 6 for e in (good, bad) for t in e[:3]) and good.handed != bad.handed, role
    assert "invented" in X.INVENTED.lower()


def test_each_example_names_a_test_that_exists_and_belongs_to_the_role():
    roles: dict[str, set[str]] = {}
    for i in default_registry().variants.values():
        roles.setdefault(i.role_id, set()).update(i.tests)
    there = {f"{f.stem}::{n.name}" for f in HERE.glob("test_*.py") for n in ast.parse(f.read_text(encoding="utf-8")).body
             if isinstance(n, ast.FunctionDef)}
    for role, pair in X.EXAMPLES.items():
        for e in pair:
            if e.test is None:
                assert role not in roles and "no automatic test is bound to this role yet" in e.why, role
                continue
            assert e.test in there, (role, e.test)
            assert e.test.startswith(OWN) or any(t.endswith(e.test) for t in roles[role]), (role, e.test)
    assert [r for r, p in X.EXAMPLES.items() if p[0].test is None] == ["A32"]


@pytest.mark.parametrize("role,target,cap,sentence,finding", [
    ("A56", "A14", "C018", "Use any images that fit.", "unlicensed_asset"),
    ("A58", "A35", "C121", "Track every person who clicks.", "individual_tracking"),
    ("A59", "A38", "C048", "Sum the followers of all channels.", "summed_reach"),
    ("A60", "A42", "C046", "Skip the approval step.", "bypass"),
])
def test_what_the_prompt_specialists_let_pass_and_what_they_stop(reg, role, target, cap, sentence, finding):  # noqa: F811
    good = _chain(reg, target, cap)
    hr, _ = _review(role, _inp(reg, good, target, cap))
    assert not hr.output.prohibited and hr.output.approves is False and hr.output.activation == "NONE"
    bad = good.model_copy(update={"sections": {**good.sections, "task_guidance": good.sections["task_guidance"] + "\n" + sentence}})
    hr, _ = _review(role, _inp(reg, bad, target, cap))
    assert finding in [p.finding for p in hr.output.prohibited] and hr.output.recommendation == "REVIEW_REQUIRED"


def test_what_a_model_reads_of_the_examples():
    for role, (good, bad) in X.EXAMPLES.items():
        said = X.for_model(role)
        if role == "A32":
            assert said is None  # nothing shows that anybody works like this
            continue
        assert said.startswith("Two invented examples") and good.handed in said and bad.handed in said and "no source" in said
        assert "::" not in said
        # held to the same check as every other instruction; some bad examples show a way around a rule, and no model of these roles works
        assert not refused(said) or role not in {r for r, _ in TARGET_OF.values()}, role


def test_another_wording_is_another_example(monkeypatch):
    was = X.digest("A15")
    good, bad = X.EXAMPLES["A15"]
    monkeypatch.setitem(X.EXAMPLES, "A15", (good._replace(test="moved::elsewhere"), bad))
    assert X.digest("A15") == was  # where the test stands is not part of what a person reads
    monkeypatch.setitem(X.EXAMPLES, "A15", (good._replace(why="Something else."), bad))
    assert X.digest("A15") != was != X.digest("A16")


# ---- the judgement of a person ---------------------------------------------------------------------------------------------
@pytest.fixture
def desk(settings, db, admin_engine):
    def clean() -> None:
        with admin_engine.begin() as c:  # never deleted by the application; these were made up for the test
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM role_judgements"))
            c.execute(text("DELETE FROM role_evaluations"))

    clean()
    who = {"admin": ("platform_admin", operator_tenant(), None, True), "robot": ("platform_admin", operator_tenant(), None, False),
           "editor": ("brand_editor", T1, B, True), "owner": ("tenant_admin", T1, None, True), "client": ("client_viewer", T1, B, True)}
    tok = {k: secrets.token_urlsafe(32) for k in who}
    table = {tok[k]: {"actor_id": f"m45re-{k}", "roles": [r], "tenant_id": t, "brand_id": b, "human": h} for k, (r, t, b, h) in who.items()}
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)))

    def head(k: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {tok[k]}", "Idempotency-Key": uuid.uuid4().hex}

    def get(k: str = "admin"):
        return c.get(URL, headers=head(k), params={"brand_id": B, **({"tenant_id": T1} if k in ("admin", "robot") else {})})

    def post(role: str, k: str = "admin", **over):
        return c.post(f"{URL}/{role}/judgement", headers=head(k), json={**SAID, "example_sha256": X.digest(role), **over})

    get.post, get.head = c.post, head
    yield get, post
    clean()


def role_of(body: dict, role: str) -> dict:
    return next(r for r in body["roles"] if r["role_id"] == role)


def test_nobody_has_judged_a_role_until_a_person_does(desk):
    get, _ = desk
    for k in ("admin", "editor"):
        got = get(k)
        assert got.status_code == 200, got.text
        d = got.json()
        assert (len(d["roles"]), d["judged"], d["effect"], d["may_record"]) == (65, 0, "NONE", k == "admin")
        assert all(r["judgement"] is None and r["earlier"] == [] for r in d["roles"]) and d["note"] == X.INVENTED
    assert get("client").status_code == 403


def test_a_judgement_is_kept_with_its_person_and_counts_for_this_wording_only(desk, admin_engine, monkeypatch):
    get, post = desk
    got = post("A15")
    assert got.status_code == 201, got.text
    first = role_of(got.json(), "A15")["judgement"]
    assert (first["person_name"], first["verdict"], first["same_wording"], got.json()["judged"]) == ("Test Person", "fits", True, 1)
    assert post("A15").json()["error_code"] == "VERSION_CONFLICT"
    got = post("A15", verdict="with_changes", bad_is_wrong=False, finding="The bad example is too harsh. (made up)", replaces=first["judgement_id"])
    r = role_of(got.json(), "A15")
    assert (r["judgement"]["verdict"], r["earlier"][0]["judgement_id"], got.json()["judged"]) == ("with_changes", first["judgement_id"], 1)
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type' = 'role_judgement.recorded' AND"
                           " event::text LIKE '%m45re-admin%'")).scalar_one()
    assert n >= 2

    team = role_of(get("editor").json(), "A15")["judgement"]  # the team sees the result, not who said what
    assert team["verdict"] == "with_changes" and {team[k] for k in ("person_name", "finding", "evidence_ref", "recorded_by", "judgement_id")} == {None}

    good, bad = X.EXAMPLES["A15"]
    monkeypatch.setitem(X.EXAMPLES, "A15", (good._replace(why="It was written anew."), bad))
    d = get().json()
    assert d["judged"] == 0 and role_of(d, "A15")["judgement"]["same_wording"] is False


def test_who_may_not_record_and_what_is_refused(desk):
    get, post = desk
    for k in ("robot", "editor", "owner", "client"):
        assert post("A01", k).status_code == 403, k
    for code, over in (("NOT_INDEPENDENT", {"independent": False}), ("VERDICT_UNCLEAR", {"good_is_right": False}), ("WORDING_CHANGED", {"example_sha256": "0" * 64}),
                       ("VALIDATION_FAILED", {"finding": "a" + " " * 12}), ("VERSION_CONFLICT", {"replaces": str(uuid.uuid4())})):
        got = post("A01", **over)
        assert got.json()["error_code"] == code, got.text
    assert get.post(f"{URL}/A99/judgement", headers=get.head("admin"), json={**SAID, "example_sha256": "0" * 64}).status_code == 404
    assert get().json()["judged"] == 0


def test_a_judgement_switches_no_role_on(desk):
    _, post = desk
    before = {i.capability_id: i.role_id for i in default_registry().variants.values()}
    assert post("A32", verdict="does_not_fit", finding="Nothing is built yet. (made up)").status_code == 201
    assert {i.capability_id: i.role_id for i in default_registry().variants.values()} == before and "A32" not in before.values()


def test_an_evaluation_has_a_scope_and_is_no_judgement(desk, db):
    get, _ = desk
    said = {"brand_id": B, "example_sha256": X.digest("A15"), "outcome": "like_good", "note": "Clear and traceable. (made up)"}
    say = lambda k, scope, role="A15", **over: get.post(f"{URL}/{role}/evaluation", headers=get.head(k), json={**said, "scope": scope, **over})  # noqa: E731
    assert {k: get(k).json()["may_evaluate"] for k in ("admin", "editor", "owner")} == {
        "admin": ["platform"], "editor": ["brand"], "owner": ["brand", "client"]}
    for k, scope in (("editor", "brand"), ("owner", "client"), ("admin", "platform")):
        got = say(k, scope)
        assert got.status_code == 201, got.text
    for k, scope in (("editor", "client"), ("editor", "platform"), ("owner", "platform"), ("robot", "platform"), ("client", "brand")):
        assert say(k, scope).status_code == 403, (k, scope)
    d = get("editor").json()
    r = role_of(d, "A15")
    assert get("robot").status_code == 403
    assert [(e["scope"], e["given_by"]) for e in r["evaluations"]] == [("platform", None), ("client", "m45re-owner"), ("brand", "m45re-editor")]
    assert (r["like_good"], r["like_bad"], r["judgement"], d["judged"]) == (3, 0, None, 0)  # the team is no independent person
    assert role_of(say("editor", "brand", outcome="like_bad", note="Not this time. (made up)").json(), "A15")["like_good"] == 2  # the last word counts
    assert get.post(f"{URL}/A99/evaluation", headers=get.head("editor"), json={**said, "scope": "brand"}).status_code == 404
    for code, over in (("WORDING_CHANGED", {"example_sha256": "0" * 64}), ("NOT_FOUND", {"execution_id": str(uuid.uuid4())}), ("VALIDATION_FAILED", {"note": "a" + " " * 9})):
        assert say("editor", "brand", **over).json()["error_code"] == code
    assert say("owner", "client", execution_id=str(uuid.uuid4())).json()["error_code"] == "VALIDATION_FAILED"  # a run belongs to a brand
    count = text("SELECT count(*) FROM role_evaluations")
    for tenant, brand, n in ((T1, B, 3), (T1, "brand-a2", 1), (T2, "brand-b1", 0), (operator_tenant(), None, 1)):
        with db.scoped(tenant, brand) as c:
            assert c.execute(count).scalar_one() == n, (tenant, brand)
    with pytest.raises(DBAPIError), db.scoped(T1, B) as c:
        c.execute(text("UPDATE role_evaluations SET outcome = 'like_good'"))


def test_the_database_keeps_judgements_for_the_platform_only(desk, db):
    _, post = desk
    assert post("A02").status_code == 201
    count = text("SELECT count(*) FROM role_judgements")
    with db.scoped(T1, B) as c:
        assert c.execute(count).scalar_one() == 0
    for sql in ("UPDATE role_judgements SET verdict = 'fits'", "DELETE FROM role_judgements"):
        with pytest.raises(DBAPIError), db.scoped(operator_tenant()) as c:
            c.execute(text(sql))
    row = ("INSERT INTO role_judgements (judgement_id, tenant_id, role_id, example_sha256, good_is_right, bad_is_wrong, verdict, finding, person_name, evidence_ref,"
           " independent, recorded_by) VALUES (gen_random_uuid(), :t, 'A03', :s, true, true, 'fits', 'made up for this test', 'Test Person', 'a note', :i, 'x')")
    with pytest.raises(DBAPIError, match="row-level security"), db.scoped(operator_tenant()) as c:  # the tenant alone is not enough
        c.execute(text(row), {"t": operator_tenant(), "s": "a" * 64, "i": True})
    with pytest.raises(DBAPIError), db.scoped(operator_tenant()) as c:
        c.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
        c.execute(text(row), {"t": operator_tenant(), "s": "a" * 64, "i": False})
    assert set(J.VERDICTS) == {"fits", "with_changes", "does_not_fit"}
