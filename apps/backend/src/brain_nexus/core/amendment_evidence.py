"""What this server itself can show for a part of the amendment (Mission 47, PROPOSED ADR-0080). Read only; it decides nothing.

A piece of evidence comes from one of three places:

* the recorded checks of exactly the installed release (``core.release_evidence`` of the release lane): the check ran for this commit and passed. Which test
  of this program proves the piece stands beside it; the check covers all tests of the commit, so also this one;
* a record this application already holds: a first real post that a person finished, an invoice of a supplier that was compared, the record of a country;
* something outside the software that no record holds: then a person says where it is.

Missing, failed, simulated or unreadable = the piece stays open. Nothing is assumed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import operator_tenant

ROUTES = ("youtube",)  # the platforms this program can publish to by itself; the others are posted by a person
_T = "tests/test_m47_"


@dataclass(frozen=True)
class Piece:
    title: str
    checks: tuple[str, ...] = ()      # fixed checks of a release that have to have passed
    tests: tuple[str, ...] = ()       # the single tests (file::name) that prove exactly this; while one of them is missing the piece stays open (``NOT_BUILT``)
    record: str | None = None         # the function below that looks for a record; also: a person may name the evidence


EVIDENCE: dict[int, dict[str, Piece]] = {
    1: {"SELF_REVIEW_REFUSED": Piece("Nobody and no agent could review the own work", ("tests",), (f"{_T}release_reviews_db.py::test_nobody_reviews_the_own_work_not_even_with_another_name",)),
        "DOUBT_HOLDS": Piece("Different answers and missing evidence stopped the release", ("tests",), (
            f"{_T}release_reviews_db.py::test_a_missing_or_doubtful_answer_and_a_disagreement_hold_the_release", f"{_T}release_reviews_db.py::test_a_pass_without_named_evidence_is_refused")),
        "FIXED_CHECKS_STAND": Piece("No agent could pass a failed fixed check", ("tests", "access"), (f"{_T}release_reviews_db.py::test_no_agent_passes_a_failed_fixed_check",))},
    2: {"GOOD_RELEASE_INSTALLS": Piece("On a separate machine a good release was installed", ("rehearsal_release", "rehearsal_update")),
        "FAULTY_RELEASE_RETURNS": Piece("A faulty release went back, and no data was lost", ("rehearsal_release", "rehearsal_restore")),
        "STOPPED_OR_CHANGED_NEVER_RUNS": Piece("A stopped release and a changed release did not start", ("rehearsal_release",))},
    3: {"EXACT_LIMIT": Piece("Orders at the same moment never passed the limit", ("spending", "tests"), (
            f"{_T}spending_budgets_db.py::test_every_scope_counts_to_the_last_microcredit", f"{_T}spending_budgets_db.py::test_two_starts_of_two_clients_never_share_the_last_cent")),
        "PRICE_CEILING_HOLDS_ONE": Piece("A price that is too high stopped only that supplier", ("spending", "tests"), (
            f"{_T}provider_money_db.py::test_a_price_above_its_maximum_or_a_new_one_holds_only_this_provider",)),
        "COSTS_AGREE": Piece("The costs here agree with the records of the suppliers", record="costs")},
    4: {"REAL_POST_ON_EACH_ROUTE": Piece("On each route one real post was published, with its receipt", record="posts"),
        "HOLD_STOP_CORRECT": Piece("Hold, stop and correction were tested", ("publishing", "tests"), (
            f"{_T}ai_review_db.py::test_a_checker_that_gives_no_answer_holds_the_piece", f"{_T}ai_review_db.py::test_a_person_can_still_refuse_the_piece_and_switch_the_whole_thing_off",
            f"{_T}routine_publishing.py::test_the_emergency_stop_holds_everything_on_the_channel_at_once", f"{_T}routine_publishing.py::test_what_changes_before_the_upload_stops_it")),
        "CLIENTS_APART": Piece("No client could reach the content of another", ("clients", "tests"), (
            f"{_T}ai_review_db.py::test_a_client_sees_and_changes_nothing_of_another_client", f"{_T}application_uploads.py::test_another_client_sees_and_changes_nothing"))},
    5: {"WITHDRAWAL": Piece("A withdrawn role stopped working at once", ("access", "tests"), (f"{_T}roles_db.py::test_a_withdrawn_role_stops_at_once",)),
        "SUSPENSION": Piece("A role was suspended after a failed check and after a long absence", ("access", "tests"), (
            f"{_T}roles_db.py::test_a_failed_check_and_a_long_absence_suspend_the_role",)),
        "ROLE_CONFLICT": Piece("Two roles that do not go together were refused", ("access", "tests"), (f"{_T}roles_db.py::test_two_roles_that_do_not_go_together_are_refused",))},
    6: {"COUNTRY_RECORD": Piece("The record of the country is complete", record="country"),
        "ADVISER_CONFIRMED": Piece("The qualified adviser confirmed it in writing", record="adviser"),
        "LICENSED_MARKET_DATA": Piece("The market data come from a licensed source", record="market_data"),
        "UNAUTHORIZED_OR_OLD_HOLDS": Piece("Countries without permission and old data were stopped", ("tests",), (
            f"{_T}finance_db.py::test_today_every_signal_is_held_and_says_why", f"{_T}signal_values.py::test_only_a_licensed_current_price_of_this_instrument_counts"))},
}


# Pieces whose tests do not exist in this program yet: a passed "all tests" would prove nothing about them. A test compares this list with the tests.
NOT_BUILT = frozenset({"SELF_REVIEW_REFUSED", "DOUBT_HOLDS", "FIXED_CHECKS_STAND", "EXACT_LIMIT", "PRICE_CEILING_HOLDS_ONE", "HOLD_STOP_CORRECT", "CLIENTS_APART",
                       "WITHDRAWAL", "SUSPENSION", "ROLE_CONFLICT", "UNAUTHORIZED_OR_OLD_HOLDS"})


def digest(v: Any) -> str:
    return hashlib.sha256((v if isinstance(v, str) else json.dumps(v, sort_keys=True, default=str, ensure_ascii=False)).encode()).hexdigest()


# ---- the installed release ---------------------------------------------------------------------------------------------------------------
def _release(conn: Connection) -> tuple[dict[str, Any], str | None]:
    """Every fixed check of the installed commit, and why there is none. ``core.release_evidence`` belongs to the release lane; until it is there: none."""
    from brain_nexus.core import release_manifest as RM

    commit = ((RM.installed() or {}).get("source") or {}).get("commit")
    if not commit:
        return {}, "this installation does not know its own release"
    try:
        from brain_nexus.core.release_evidence import release_evidence  # type: ignore[import-not-found,unused-ignore]
    except ModuleNotFoundError:
        return {}, "the checks of the installed release are not recorded here"
    got = {e.item: e for e in release_evidence(conn, commit)}
    return got, None if got else "the checks of the installed release are not recorded here"


def _proven(item: str, p: Piece, got: dict[str, Any], none: str | None) -> dict[str, Any]:
    from brain_nexus.core.release_manifest import RELEASE

    if item in NOT_BUILT:
        return {"why": "this program does not test this yet"}
    if none:
        return {"why": none}
    for k in p.checks:
        e = got.get(k)
        if e is None or e.result == "missing":
            return {"why": "this check did not run for the installed release"}
        if e.result != "success":
            return {"why": "this check failed for the installed release"}
        if e.simulated:
            return {"why": "only a rehearsal with a test signature shows it"}
    named = [got[k] for k in p.checks]
    where = "; ".join(dict.fromkeys(e.reference for e in named)) + (f"; {', '.join(p.tests)}" if p.tests else "")
    return {"source": "release", "reference": f"Release {RELEASE}: {where}"[:500], "digest": digest([e.digest for e in named]), "at": max(e.at for e in named)}


# ---- records of this application ----------------------------------------------------------------------------------------------------------
def _posts(conn: Connection) -> dict[str, Any]:
    """On each route the newest trial that ended was passed by a person who recorded what was seen."""
    found = []
    for route in ROUTES:
        r = conn.execute(text(
            "SELECT r.release_id, r.state, r.name, r.ended_at, e.detail->>'evidence' AS receipt FROM release_records r LEFT JOIN LATERAL (SELECT detail FROM release_events x"
            " WHERE x.tenant_id = r.tenant_id AND x.release_id = r.release_id AND x.event = 'observed' ORDER BY x.seq DESC LIMIT 1) e ON true"
            " WHERE r.tenant_id = :t AND r.platform = :p AND r.state IN ('passed', 'rolled_back') ORDER BY r.ended_at DESC LIMIT 1"),
            {"t": operator_tenant(), "p": route}).mappings().first()
        if r is None or r["state"] != "passed" or not r["receipt"]:
            return {"why": f"no first real post was finished on {route} yet"}
        found.append(dict(r))
    return {"source": "record", "reference": "; ".join(f"{r['name']}: {r['receipt']}" for r in found)[:500], "digest": digest(found), "at": max(r["ended_at"] for r in found)}


def _costs(conn: Connection) -> dict[str, Any]:
    """Of each supplier with a real invoice the newest comparison agrees, or a person accepted or explained the difference."""
    rows = [dict(r) for r in conn.execute(text(
        "SELECT DISTINCT ON (c.provider_id) c.provider_id, c.invoice_id, c.kind, c.invoice_state_sha256, c.opened_at, d.outcome FROM billing_cases c"
        " LEFT JOIN billing_case_decisions d ON d.case_id = c.case_id AND d.outcome <> 'ASKED_PROVIDER' WHERE c.tenant_id = :t AND EXISTS (SELECT 1 FROM"
        " usage_invoice_entries i WHERE i.tenant_id = c.tenant_id AND i.provider_id = c.provider_id AND i.invoice_id = c.invoice_id AND NOT i.synthetic)"
        " ORDER BY c.provider_id, c.opened_at DESC"), {"t": operator_tenant()}).mappings()]
    if not rows:
        return {"why": "no real invoice of a supplier was compared yet"}
    if any(r["kind"] != "MATCH" and r["outcome"] is None for r in rows):
        return {"why": "an invoice of a supplier differs and nobody decided about it yet"}
    return {"source": "record", "reference": "; ".join(f"{r['provider_id']}, invoice {r['invoice_id']}" for r in rows)[:500], "digest": digest([r["invoice_state_sha256"] for r in rows]),
            "at": max(r["opened_at"] for r in rows)}


def _finance(conn: Connection, kind: str, what: str, adviser: bool = False) -> dict[str, Any]:
    """``finance_records`` belongs to the finance lane (0130); until it is there, and without a record in force: nothing."""
    if conn.execute(text("SELECT to_regclass('finance_records')")).scalar() is None:
        return {"why": f"{what} is not recorded yet"}
    rows = [dict(r) for r in conn.execute(text(
        "SELECT DISTINCT ON (r.subject_key) r.subject_key, r.value_sha256, e.event, e.valid_until, e.adviser_name, e.adviser_confirmation, e.created_at FROM finance_records r"
        " JOIN finance_record_events e ON e.record_id = r.record_id AND e.tenant_id = r.tenant_id WHERE r.tenant_id = :t AND r.kind = :k ORDER BY r.subject_key, e.seq DESC"),
        {"t": operator_tenant(), "k": kind}).mappings()]
    from datetime import datetime, timezone

    good = [r for r in rows if r["event"] == "authorized" and (r["valid_until"] is None or r["valid_until"] > datetime.now(timezone.utc)) and (r["adviser_confirmation"] or not adviser)]
    if not good:
        return {"why": f"{what} is not recorded yet"}
    said = [f"{r['subject_key']}, confirmed by {r['adviser_name']}" if adviser else r["subject_key"] for r in good]
    return {"source": "record", "reference": "; ".join(said)[:500], "digest": digest([[r["subject_key"], r["value_sha256"], r["adviser_confirmation"] if adviser else None] for r in good]),
            "at": max(r["created_at"] for r in good)}


RECORDS: dict[str, Callable[[Connection], dict[str, Any]]] = {
    "posts": _posts, "costs": _costs, "country": lambda c: _finance(c, "jurisdiction", "a country"),
    "adviser": lambda c: _finance(c, "jurisdiction", "the confirmation of an adviser", True), "market_data": lambda c: _finance(c, "market_data", "a source of market data")}


def found(conn: Connection) -> dict[int, list[dict[str, Any]]]:
    """Every piece of every part, as this server can show it now. ``conn``: a transaction of the platform's own organization that claimed the platform."""
    got, none = _release(conn)
    out: dict[int, list[dict[str, Any]]] = {}
    for part, pieces in EVIDENCE.items():
        out[part] = []
        for item, p in pieces.items():
            r = RECORDS[p.record](conn) if p.record else _proven(item, p, got, none)
            out[part].append({"item": item, "title": p.title, "source": None, "reference": None, "digest": None, "at": None, "why": None, "by_person": p.record is not None, **r})
    return out


__all__ = ["EVIDENCE", "Piece", "ROUTES", "digest", "found"]
