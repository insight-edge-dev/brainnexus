"""What kind of change a release is, and what holds it (PROPOSED ADR-0082): fixed rules, no database, no network."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.core import release_gate as G
from brain_nexus.core import release_kinds as K
from brain_nexus.core.release_reviews import Review
from brain_nexus.tests.m47_release import ROOT

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
APP, MIG = "apps/backend/src/brain_nexus/", "apps/backend/migrations/versions/0200_x.py"
ADDS = 'DDL = "CREATE TABLE x (id int)"\ndef upgrade():\n    op.execute(DDL)\ndef downgrade():\n    op.execute("DROP TABLE x")\n'


def kinds(*paths: str, status: str = "M", **sources: str) -> set[str]:
    return set(K.classify([[status, p] for p in paths], sources))


@pytest.mark.parametrize(("path", "want"), [
    # what came with the other parts of Mission 47: none of it is routine
    (APP + "core/financial_eligibility.py", {"publishing"}), (APP + "core/trading_signals.py", {"publishing"}), (APP + "core/market_data.py", {"publishing"}),
    (APP + "core/compliance_notices.py", {"publishing"}), (APP + "connectors/keybox.py", {"security", "providers"}), (APP + "core/spending_budgets.py", {"money"}),
    (APP + "media/store_activation.py", {"providers"}), ("apps/frontend/src/components/m47/BudgetsView.tsx", {"money"}),
    # who decides, what stops work and whose data is reached is never routine; the rules of the AI review and of the amendment are release controls
    (APP + "core/approval_decision.py", {"security"}), (APP + "core/clients.py", {"security"}), (APP + "sandbox/service.py", {"security"}),
    (APP + "core/guardian/stop.py", {"security"}), (APP + "core/takeover.py", {"security"}), (APP + "workflows/automation/continuation.py", {"security"}),
    (APP + "core/amendment_evidence.py", {"release_controls", "security"}), (APP + "sandbox/amendment_router.py", {"release_controls"}),
    (APP + "sandbox/ai_governance_router.py", {"release_controls", "ai"}), (APP + "core/standing_roles.py", {"release_controls", "security"}),
    (APP + "core/compliance_policies.py", {"release_controls", "publishing"}), (APP + "agents/central_brain/ai_review.py", {"ai"}),
    (APP + "core/priorities.py", {"routine"}), ("apps/frontend/src/app/calendar/page.tsx", {"routine"}), ("docs/x.md", {"routine"}), (APP + "tests/test_x.py", {"routine"}),
    (APP + "core/authz.py", {"security"}), ("infra/deploy/compose.yml", {"security"}), ("apps/backend/uv.lock", {"security"}),
    (APP + "connectors/heygen.py", {"providers"}), (APP + "media/client_spending.py", {"money"}), (APP + "agents/central_brain/x.py", {"ai"}),
    (APP + "core/privacy.py", {"personal_data"}), (APP + "sandbox/publishing_router.py", {"publishing"}),
    (APP + "core/release_gate.py", {"release_controls"}), (APP + "core/amendments.py", {"release_controls"}), (".github/workflows/ci.yml", {"release_controls"}),
    ("infra/deploy/host/release_updater.example.py", {"release_controls", "security"}), ("tools/release/package.py", {"release_controls"}),
    (APP + "config/release_trust.json", {"release_controls", "security"}), ("something/new.bin", {"unsorted"})])
def test_every_file_gives_its_kind(path, want):
    assert kinds(path) == want


def test_several_kinds_add_up_and_nothing_is_a_kind_of_its_own_choice():
    assert kinds(APP + "core/priorities.py", APP + "connectors/heygen.py", APP + "core/privacy.py") == {"routine", "providers", "personal_data"}
    assert set(K.classify([], {})) == {"unsorted"}
    assert set(K.classify([["D", APP + "tests/test_rls.py"]], {})) == {"unsorted"}  # a test that disappears is looked at
    assert set(K.PERSON).isdisjoint(K.ALLOWED) and set(K.PERSON) | set(K.ALLOWED) == set(K.NAMES)


@pytest.mark.parametrize(("source", "lost"), [
    (ADDS, False), (ADDS.replace("CREATE TABLE x (id int)", "ALTER TABLE x ADD COLUMN y int"), False),
    (ADDS.replace("CREATE TABLE x (id int)", "DROP TABLE old"), True), (ADDS.replace("CREATE TABLE x (id int)", "ALTER TABLE x DROP COLUMN y"), True),
    (ADDS.replace("CREATE TABLE x (id int)", "UPDATE x SET y = 1"), True), (ADDS.replace("CREATE TABLE x (id int)", "DELETE FROM x"), True),
    (ADDS.replace("CREATE TABLE x (id int)", "ALTER TABLE x ALTER COLUMN y TYPE text"), True), ('def upgrade():\n    pass\n', True), ("not python (", True),
    ('T = "x"\ndef upgrade():\n    op.execute(f"UPDATE {T} SET a = 1")\ndef downgrade():\n    op.execute("x")\n', True),
    ('def upgrade():\n    op.drop_column("x", "y")\ndef downgrade():\n    op.add_column("x", "y")\n', True)])
def test_a_database_change_that_takes_something_away_is_found(source, lost):
    assert bool(K.loses_data(source)) is lost
    assert ("irreversible" in K.classify([["A", MIG]], {MIG: source})) is lost and "database" in K.classify([["A", MIG]], {MIG: source})


def test_an_old_migration_and_the_tables_of_the_release_controls():
    assert "irreversible" in K.classify([["M", MIG]], {MIG: ADDS}) and "irreversible" in K.classify([["A", MIG]], {})  # a text nobody gave
    assert "release_controls" in K.classify([["A", MIG]], {MIG: ADDS.replace("TABLE x", "TABLE release_policies")})


# ---- the fixed checks ----------------------------------------------------------------------------------------------------------------
def _jobs(name: str) -> set[str]:
    raw = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    return {m.strip().strip('"\'') for m in re.findall(r"^    name: (.+?)(?:\s+#.*)?$", raw, re.M)}


def test_every_check_is_a_job_that_exists_and_every_file_it_needs_is_there():
    ci, own = _jobs("ci.yml"), _jobs("release-images.yml")
    parts = {j for j in ci if "${{" in j}
    # every part that is rehearsed is a check, and every check of that kind is rehearsed
    rehearsed = re.search(r"matrix: \{ part: \[([^\]]+)\]", (ROOT / ".github/workflows/release-images.yml").read_text(encoding="utf-8"))[1].split(", ")
    assert sorted(G.REHEARSAL_JOB.format(x) for x in rehearsed) == sorted(j for _t, _ci, own_, _f in G.CHECKS.values() for j in own_ if j != G.IMAGES_JOB)
    for k, (_t, from_ci, from_own, files) in G.CHECKS.items():
        for j in from_ci:
            assert j in ci or any(re.fullmatch(re.sub(r"\\\$\\\{\\\{.*?\\\}\\\}", r".+", re.escape(p)), j) for p in parts), (k, j)
        for j in from_own:
            assert j in own or re.sub(r"\(.*\)", "(${{ matrix.part }})", j) in own, (k, j)
        for f in files:
            assert (ROOT / "apps/backend/src/brain_nexus/tests" / f).is_file(), (k, f)


def test_only_a_job_that_ran_and_passed_is_a_passed_check():
    every = {j: "success" for _t, a, b, _f in G.CHECKS.values() for j in (*a, *b)}
    good = G.results(every, every, lambda _f: True, "run 1")
    assert {x["result"] for x in good} == {"success"} and all(x["state"] == "ok" for x in G.judge_checks(good))
    job = G.CHECKS["secrets"][1][0]
    for said, want in (("failure", "failed"), ("cancelled", "failed"), ("skipped", "failed"), (None, "missing")):
        jobs = {k: v for k, v in every.items() if k != job} | ({job: said} if said else {})
        got = {x["id"]: x["state"] for x in G.judge_checks(G.results(jobs, every, lambda _f: True, "run 1"))}
        assert got["secrets"] == want and got["tests"] == "ok", said
    gone = {x["id"]: x["state"] for x in G.judge_checks(G.results(every, every, lambda f: "test_rls" not in f, "run 1"))}
    assert gone["clients"] == "missing" and gone["access"] == "ok"
    assert {x["state"] for x in G.judge_checks([])} == {"missing"}
    twice = {x["id"]: x["state"] for x in G.judge_checks([*good, {"id": "secrets", "result": "success", "source": "x"}])}
    assert twice["secrets"] == "failed"
    assert {x["id"]: x["state"] for x in G.judge_checks([{**good[0], "result": "SUCCESS "}])}[good[0]["id"]] == "failed"


# ---- the agents --------------------------------------------------------------------------------------------------------------------------
def review(role: str, **kw) -> Review:
    return Review(**{"role": role, "agent": f"agent:{role}", "verdict": "pass", "commit": "a" * 40, "package_sha256": "b" * 64, "evidence": ("ci run 1",),
                     "findings": "nothing against it", "uncertainty": "no load test", "at": NOW - timedelta(hours=1), "expires_at": NOW + timedelta(days=1), **kw})


def judged(*found: Review, makers=("agent:maker",)) -> dict[str, str]:
    return {x["id"]: x["state"] for x in G.judge_reviews(found, commit="a" * 40, package_sha256="b" * 64, makers=makers, now=NOW)}


def test_three_separate_agents_with_evidence_or_nothing():
    three = [review(r) for r in ("reviewer", "verifier", "security")]
    assert set(judged(*three).values()) == {"ok"}
    assert set(judged().values()) == {"missing"}
    for bad in ({"commit": "c" * 40}, {"package_sha256": "c" * 64}, {"evidence": ()}, {"evidence": (" ",)}, {"findings": " "}, {"uncertainty": ""}, {"simulated": True},
                {"expires_at": NOW}, {"at": NOW + timedelta(minutes=5)}):
        assert judged(review("reviewer", **bad), *three[1:])["review_reviewer"] == "missing", bad
    assert judged(*three, makers=("Agent:Reviewer",))["review_reviewer"] == "failed"
    assert judged(three[0], review("verifier", agent="agent:reviewer"), three[2])["review_separate"] == "failed"
    held = judged(three[0], review("verifier", verdict="hold"), three[2])
    assert held["review_verifier"] == "person" == held["review_agree"]
    assert judged(*three, review("security", verdict="block"))["review_security"] == "failed"
    assert judged(*three, review("security", verdict="hold", at=NOW - timedelta(hours=3)))["review_security"] == "person"  # asking again does not undo it
    assert judged(*three[:2], review("security", verdict="great"))["review_security"] == "failed"
