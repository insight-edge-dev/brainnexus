"""May this release be installed? Fixed rules that no agent and no text can overrule (Mission 47, PROPOSED ADR-0082). Pure: no database, no network.

``CHECKS``: the fixed checks every release needs, and which jobs of GitHub prove each of them. ``results`` turns the jobs of the exact commit into results
(the workflow does it and signs them); ``judge_checks`` reads them on the server. A check that is not there is not passed. ``judge_reviews`` weighs what the
agents said. An item is ``ok``, ``missing``, ``failed``, ``waiting`` or ``person``; one that is not ``ok`` holds the release.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Any

from brain_nexus.core.release_reviews import ROLES, Review

TESTS = "backend tests, part {} of 10"
_ALL = (*(TESTS.format(n) for n in range(1, 11)), "backend tests, migration validation (disposable Postgres + Temporal dev server)")
IMAGES_JOB, REHEARSAL_JOB = "release images", "release rehearsal ({})"
_T = "apps/backend/src/brain_nexus/tests/"
# id -> (title, jobs of CI, jobs of this workflow, test files that must exist in the commit)
CHECKS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    "secrets": ("No secret in the code", ("secret scan and ignore rules",), (), ()),
    "weaknesses": ("No known weakness in packages and programs", ("dependency security audit",), (IMAGES_JOB,), ()),
    "access": ("Access rights", _ALL, (), ("test_separation.py", "test_m45_role_changes.py", "test_m45_platform_only.py", "test_m45_production_signin.py")),
    "clients": ("Separation of the clients", _ALL, (), ("test_rls.py", "test_b96_rls_catalog.py", "test_m41_isolation_matrix.py")),
    "spending": ("Spending limits", _ALL, (), ("test_m45_client_spending_db.py", "test_m45_generation_activation_db.py", "test_gateway_db.py")),
    "publishing": ("Publishing stays closed without approval", _ALL, (), ("test_m44_manual_release.py", "test_m45_releases.py")),
    "tests": ("All tests of the server", _ALL, (), ()),
    "pages": ("All tests of the pages", ("frontend typecheck, lint, build, offline e2e, contract validation",), (), ()),
    "gateway": ("Tests of the message gateway", ("whatsapp gateway typecheck and tests (fake engines only, no network)",), (), ()),
    "programs": ("The three programs are built and checked", ("container build verification (no push) and deploy template validation",), (IMAGES_JOB,), ()),
    "rehearsal_update": ("Installation, update and way back on a separate machine", (), (REHEARSAL_JOB.format("operate"),), ()),
    "rehearsal_restore": ("Backup and restore on a separate machine", (), (REHEARSAL_JOB.format("recover"),), ()),
    "rehearsal_content": ("Opening and closing real content on a separate machine", (), (REHEARSAL_JOB.format("live"),), ()),
    "rehearsal_promote": ("The switch to production rules and the way back on a separate machine", (), (REHEARSAL_JOB.format("promote"),), ()),
    "rehearsal_release": ("Automatic release and automatic return on a separate machine", (), (REHEARSAL_JOB.format("release"),), ())}


def item(iid: str, group: str, title: str, state: str, words: str) -> dict[str, str]:
    return {"id": iid, "group": group, "title": title, "state": state, "text": words[:500]}


def results(ci: Mapping[str, str], own: Mapping[str, str], exists: Callable[[str], bool], where: str) -> list[dict[str, str]]:
    """``ci`` and ``own``: name of the job -> its conclusion, for exactly this commit. ``where``: the two runs, for the page."""
    out = []
    for k, (_title, from_ci, from_own, files) in CHECKS.items():
        said = [(n, ci.get(n)) for n in from_ci] + [(n, own.get(n)) for n in from_own]
        gone = [f for f in files if not exists(_T + f)]
        bad = [f"{n}: {c or 'did not run'}" for n, c in said if c != "success"] + [f"{f} is not there" for f in gone]
        out.append({"id": k, "result": "success" if said and not bad else "failure" if any(c for _n, c in said if c != "success") else "missing",
                    "source": (f"{where}: " + ("; ".join(bad) if bad else f"{len(said)} jobs" if len(said) > 1 else said[0][0]))[:400]})
    return out


def judge_checks(checks: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Every fixed check once. Two answers for one check, an unknown word or no answer: not passed."""
    said: dict[str, list[Mapping[str, Any]]] = {}
    for c in checks:
        said.setdefault(str(c.get("id")), []).append(c)
    out = []
    for k, (title, *_rest) in CHECKS.items():
        got = said.get(k, [])
        ok = len(got) == 1 and got[0].get("result") == "success"
        out.append(item(k, "checks", title, "ok" if ok else "missing" if not got or got[0].get("result") == "missing" else "failed",
                        str(got[0].get("source") or "") if got else "This check did not run for this release."))
    return out


def _worth(r: Review, commit: str, sha: str, now: datetime) -> str | None:
    """Why this review counts as missing."""
    if r.commit != commit or r.package_sha256 != sha:
        return "It is about another release."
    if r.simulated:
        return "It was made by a simulated model."
    if not [e for e in r.evidence if str(e).strip()] or not r.findings.strip() or not r.uncertainty.strip():
        return "It names no evidence, no findings or no remaining doubt."
    if r.at > now:
        return "Its time is in the future."
    return "It is too old." if r.expires_at <= now else None


def judge_reviews(found: Iterable[Review], *, commit: str, package_sha256: str, makers: Iterable[str], now: datetime) -> list[dict[str, str]]:
    """Three different agents, none of them a maker, each with evidence, all of the same opinion. A ``hold`` is not undone by asking again: it stays for
    this release, and a person decides. A ``block`` is final for this release."""
    made, everything = {m.strip().lower() for m in makers}, list(found)
    out, agents, words = [], {}, set()
    for role, title in ROLES.items():
        mine = [r for r in everything if r.role == role]
        why = {id(r): _worth(r, commit, package_sha256, now) for r in mine}
        good = [r for r in mine if why[id(r)] is None]
        against = [r for r in good if r.verdict != "pass"]
        if not good:
            out.append(item(f"review_{role}", "reviews", title, "missing", next((w for w in why.values() if w), "There is no review of exactly this release.")))
            continue
        agents[role] = {r.agent.strip().lower() for r in good}
        r = max(against or good, key=lambda x: x.at)
        words.add("pass" if not against else "against")
        if agents[role] & made:
            out.append(item(f"review_{role}", "reviews", title, "failed", f"{r.agent} worked on this release itself. Nobody checks their own work."))
        elif against:
            block = any(x.verdict != "hold" for x in against)
            out.append(item(f"review_{role}", "reviews", title, "failed" if block else "person", f"{r.agent}: {r.findings}"))
        else:
            out.append(item(f"review_{role}", "reviews", title, "ok", f"{r.agent}: {r.findings} Remaining doubt: {r.uncertainty}"))
    several = [a for x in agents.values() for a in x]
    if len(several) != len(set(several)):
        out.append(item("review_separate", "reviews", "Separate agents", "failed", "The same agent did more than one of these reviews."))
    elif len(words) > 1:
        out.append(item("review_agree", "reviews", "The agents agree", "person", "The agents do not agree. A person looks at it."))
    elif len(agents) == len(ROLES):
        out.append(item("review_agree", "reviews", "The agents agree", "ok", "Three separate agents came to the same result."))
    return out


__all__ = ["CHECKS", "IMAGES_JOB", "REHEARSAL_JOB", "item", "judge_checks", "judge_reviews", "results"]
