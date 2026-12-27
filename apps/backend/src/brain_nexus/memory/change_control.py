"""Mission 41 lane H: change control for post-launch mutation and recovery proposals (RC4 QA501-Q07-05
challenge/replay, QA501-Q09-02 self-heal isolation, task T18; sandbox, pre-T00). Migration ``0045_rc4_governance``.

One path, on the Learning Center versions (the single authority for ACTIVE retrieval weighting, prompt-template and
strategy versions; no second authority is created):

proposal (``base_proposal_id`` = the ACTIVE version it was made against, ``lineage`` = its inputs)
-> sandbox replay (``evaluate``): the synthetic benchmark, the stale check and the lineage check. The replay writes no
   live state, version, authority or trust setting. That is enforced by this transaction's own write counters on the
   live-state tables (``own_writes``; another session's writes never count), and it is recorded with a digest of the
   live state (ACTIVE versions and trust settings of the scope) taken before and after, all bound by
   ``replay_sha256``. A digest that moved while the replay wrote nothing is another session's change: recorded as
   ``concurrent_change``, never blamed on the replay, and caught by the recheck and promotion checks that follow
-> independent recheck record (``approve``): a human who is neither the proposer nor (for a self-heal repair) the
   human who triggered the detection, never an AI or a ``system:`` actor; bound to the replay digest; the stale and
   lineage checks run again
-> promotion (``activate``): atomic (supersede + activate + audit in one transaction), refused unless the recheck is
   bound to the replay it approved, and HELD when the base went stale or an input lost its trust in the meantime
-> rollback: restores the exact prior version (the same row, the same payload sha256).

A STALE proposal (its base is no longer the ACTIVE version) or a POISONED one (its lineage contains a quarantined,
revoked, rejected or unreviewed collected input, or an input that cannot be resolved inside the scope) is HELD with
the reasons and the lineage recorded. HELD is final; it is corrected only by a NEW proposal that references it
(``corrects_proposal_id``), whose own lineage is checked again. Nothing ever rewrites a trust setting.

Self-heal: ``LearningCenter.health_check`` runs deterministic health checks on the ACTIVE version (payload integrity
against the stored sha256, schema, the synthetic benchmark). On a fault it opens one bounded repair proposal: origin
``self_heal``, proposed by ``system:self-heal`` (no human identity), payload = the newest earlier version that still
passes every check (or the code defaults), never new content and never authority, permissions or caps (the kinds are
data only, and the repair path writes one learning proposal row and its audit row, nothing else: enforced by the same
own write counters, on the live-state and authority tables). It goes through the same replay -> independent recheck
-> promotion path; the incident is CLOSED only when an independently rechecked repair is ACTIVE and healthy.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.contracts import format_utc
from brain_nexus.memory import revocation

SELF_HEAL_ACTOR = "system:self-heal"
STALE = "STALE_BASE"
POISONED = "POISONED_LINEAGE"
UNRESOLVED = "LINEAGE_UNRESOLVED"
# input references a proposer may declare; the system kinds are written only by this module
INPUT_KINDS = ("memory_item", "client_intelligence_item", "memory_proposal", "learning_proposal")
SYSTEM_KINDS = ("self_heal_fault", "known_good_version", "code_defaults", "held_proposal")


def sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def now_utc() -> str:
    return format_utc(datetime.now(timezone.utc))


def check_lineage_input(lineage: Any) -> list[dict[str, str]]:
    """Validate the lineage a proposer declares: a list of ``{"kind", "id"}`` input references (at most 20)."""
    if lineage is None:
        return []
    if not isinstance(lineage, list) or len(lineage) > 20:
        raise ValueError("lineage is a list of at most 20 input references")
    out = []
    for ref in lineage:
        if not isinstance(ref, dict) or set(ref) != {"kind", "id"} or ref["kind"] not in INPUT_KINDS:
            raise ValueError("each lineage reference is {kind, id} with kind one of " + ", ".join(INPUT_KINDS))
        try:
            out.append({"kind": ref["kind"], "id": str(uuid.UUID(str(ref["id"])))})
        except ValueError:
            raise ValueError("a lineage reference id is a UUID") from None
    return out


def current_active(conn: Any, tenant: str, brand: str | None, kind: str, target: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT proposal_id, version, payload, payload_sha256, previous_proposal_id, origin FROM learning_proposals"
        " WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b AND kind=:k AND target_key=:tk AND status='ACTIVE'"),
        {"t": tenant, "b": brand, "k": kind, "tk": target}).mappings().first()
    return dict(r) if r else None


def stale_problem(conn: Any, cur: dict[str, Any], tenant: str, brand: str | None) -> dict[str, Any] | None:
    act = current_active(conn, tenant, brand, cur["kind"], cur["target_key"])
    now = str(act["proposal_id"]) if act else None
    base = str(cur["base_proposal_id"]) if cur.get("base_proposal_id") else None
    if now == base:
        return None
    return {"code": STALE, "base_proposal_id": base, "current_active_proposal_id": now,
            "detail": "the proposal was made against a version that is no longer ACTIVE; a new proposal against the "
                      "current version is required (it may reference this one as its correction)"}


def lineage_checks(conn: Any, tenant: str, brand: str | None, lineage: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One verdict per lineage reference: ``trusted`` or a HOLD code with the reason. Resolved inside the caller's
    scope (forced RLS): another client's or brand's input is simply unresolvable."""
    out = []
    for ref in lineage or []:
        kind, rid = ref.get("kind"), ref.get("id")
        verdict: dict[str, Any] = {"kind": kind, "id": rid, "verdict": "trusted", "code": None, "reason": None}

        def hold(code: str, reason: str) -> None:
            verdict.update(verdict="held", code=code, reason=reason)

        if kind in ("known_good_version", "held_proposal"):  # system references to versions of this scope
            r = conn.execute(text("SELECT status FROM learning_proposals WHERE proposal_id=:p AND tenant_id=:t AND"
                                  " brand_id IS NOT DISTINCT FROM :b"), {"p": rid, "t": tenant, "b": brand}).first()
            if r is None:
                hold(UNRESOLVED, "referenced version not found in this scope")
            elif kind == "held_proposal" and r[0] != "HELD":
                hold(UNRESOLVED, f"the corrected proposal is {r[0]}, not HELD")
            else:
                verdict["reason"] = ("the HELD proposal this one corrects" if kind == "held_proposal" else
                                     "an earlier version of this target (system record)")
        elif kind in SYSTEM_KINDS:
            verdict["reason"] = "system record (no external input)"
        elif kind == "memory_item":
            r = conn.execute(text(f"SELECT m.trust, {revocation.item_not_tombstoned('m')} FROM memory_items m WHERE m.item_id=:i AND"
                                  " m.tenant_id=:t AND m.brand_id IS NOT DISTINCT FROM :b"), {"i": rid, "t": tenant, "b": brand}).first()
            if r is None:
                hold(UNRESOLVED, "memory item not found in this scope")
            elif r[0] != "trusted":
                hold(POISONED, f"memory item is {r[0]}")
            elif not r[1]:
                hold(POISONED, "memory item was withdrawn")
        elif kind == "client_intelligence_item":
            r = conn.execute(text("SELECT status, review_state, origin FROM client_intelligence_items WHERE item_id=:i"
                                  " AND tenant_id=:t"), {"i": rid, "t": tenant}).first()
            if r is None:
                hold(UNRESOLVED, "client intelligence item not found in this scope")
            elif r[0] in ("quarantined", "revoked") or r[1] == "rejected":
                hold(POISONED, f"client intelligence item is {r[0]} / {r[1]}")
            elif brand and str(rid) in revocation.withdrawn_items(conn, brand):
                hold(POISONED, "client intelligence item was withdrawn")
            elif r[2] == "collected" and r[1] != "approved":
                hold(POISONED, "collected input that no human has reviewed (untrusted)")
        elif kind == "memory_proposal":
            r = conn.execute(text("SELECT status FROM memory_proposals WHERE proposal_id=:p AND tenant_id=:t AND"
                                  " brand_id IS NOT DISTINCT FROM :b"), {"p": rid, "t": tenant, "b": brand}).first()
            if r is None:
                hold(UNRESOLVED, "memory proposal not found in this scope")
        elif kind == "learning_proposal":
            r = conn.execute(text("SELECT status FROM learning_proposals WHERE proposal_id=:p AND tenant_id=:t AND"
                                  " brand_id IS NOT DISTINCT FROM :b"), {"p": rid, "t": tenant, "b": brand}).first()
            if r is None:
                hold(UNRESOLVED, "learning proposal not found in this scope")
            elif r[0] in ("HELD", "REJECTED"):
                hold(POISONED, f"input learning proposal is {r[0]}")
        else:
            hold(UNRESOLVED, "unknown lineage kind")
        out.append(verdict)
    return out


def live_digest(conn: Any, tenant: str, brand: str | None) -> dict[str, Any]:
    """The live state a replay must never touch, as sha256 digests: every ACTIVE Learning Center version of the scope
    and the scope's trust settings (memory item trust, client intelligence item status and review)."""
    active = [dict(r) for r in conn.execute(text(
        "SELECT CAST(proposal_id AS text) AS proposal_id, kind, target_key, version, payload_sha256 FROM"
        " learning_proposals WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b AND status='ACTIVE'"
        " ORDER BY kind, target_key"), {"t": tenant, "b": brand}).mappings()]
    trust = [list(r) for r in conn.execute(text(
        "SELECT CAST(item_id AS text), trust FROM memory_items WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b"
        " ORDER BY item_id"), {"t": tenant, "b": brand})]
    intel = [list(r) for r in conn.execute(text(
        "SELECT CAST(item_id AS text), status, review_state FROM client_intelligence_items WHERE tenant_id=:t"
        " ORDER BY item_id"), {"t": tenant})]
    a, t = sha(active), sha({"memory_items": trust, "client_intelligence_items": intel})
    return {"active_versions_sha256": a, "trust_settings_sha256": t, "digest": sha([a, t]),
            "active_versions": [x["proposal_id"] for x in active]}


def authority_digest(conn: Any, tenant: str) -> str:
    """Authority, permissions and caps of the client (what a repair must never change), as one sha256."""
    parts = {
        "tenant": [list(r) for r in conn.execute(text("SELECT tenant_id, status FROM tenants WHERE tenant_id=:t"),
                                                 {"t": tenant})],
        "entitlements": [list(map(str, r)) for r in conn.execute(text(
            "SELECT * FROM client_entitlements WHERE tenant_id=:t"), {"t": tenant})],
        "spend_caps": [list(map(str, r)) for r in conn.execute(text(
            "SELECT provider_id, synthetic, cap_microcredits FROM spend_accounts WHERE tenant_id=:t"
            " ORDER BY provider_id, synthetic"), {"t": tenant})],
        "activation_records": [r[0] for r in conn.execute(text(
            "SELECT seq FROM provider_activation_records WHERE tenant_id=:t ORDER BY seq"), {"t": tenant})],
        "kill_switches": [list(map(str, r)) for r in conn.execute(text(
            "SELECT level, key, enabled FROM kill_switches ORDER BY level, key"))],
        "owner_toggles": [str(r[0]) for r in conn.execute(text(
            "SELECT event_id FROM owner_toggle_events WHERE tenant_id=:t ORDER BY seq"), {"t": tenant})],
    }
    return sha(parts)


# The tables a replay must never write (the live state) and a repair must never write (authority, permissions, caps)
LIVE_TABLES = ("learning_proposals", "memory_items", "client_intelligence_items")
AUTHORITY_TABLES = ("tenants", "brands", "client_entitlements", "spend_accounts", "provider_activation_records",
                    "kill_switches", "owner_toggle_events")


def own_writes(conn: Any, tables: tuple[str, ...]) -> dict[str, tuple[int, int, int]] | None:
    """Rows THIS transaction has inserted, updated and deleted so far in ``tables``. ``pg_stat_xact_user_tables``
    counts the current transaction only, never another session's work, so a concurrent unrelated write (a new
    collected item, another brand's ingestion) is never mistaken for the replay's. None when the counters are off
    (``track_counts``): the caller then falls back to the strict digest comparison (fail closed)."""
    if conn.execute(text("SELECT current_setting('track_counts', true)")).scalar() != "on":
        return None
    got = {r[0]: (int(r[1]), int(r[2]), int(r[3])) for r in conn.execute(text(
        "SELECT relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_xact_user_tables"
        " WHERE schemaname = current_schema() AND relname = ANY(:t)"), {"t": list(tables)})}
    return {t: got.get(t, (0, 0, 0)) for t in tables}


def writes_between(before: dict[str, tuple[int, int, int]] | None,
                   after: dict[str, tuple[int, int, int]] | None) -> dict[str, dict[str, int]] | None:
    """This transaction's writes between two ``own_writes`` readings, per table (empty = none); None when the
    counters are unavailable."""
    if before is None or after is None:
        return None
    out: dict[str, dict[str, int]] = {}
    for t, b in before.items():
        d = [x - y for x, y in zip(after[t], b)]
        if any(d):
            out[t] = {"inserted": d[0], "updated": d[1], "deleted": d[2]}
    return out


def health_problems(kind: str, row: dict[str, Any], baseline: dict[str, float]) -> list[dict[str, str]]:
    """Deterministic health of one stored version: integrity (payload vs stored sha256), schema, the benchmark."""
    from brain_nexus.memory.learning_center import _sha, evaluate_payload, validate_payload

    probs: list[dict[str, str]] = []
    payload = row.get("payload")
    if _sha(payload) != row.get("payload_sha256"):
        probs.append({"code": "INTEGRITY_MISMATCH", "detail": "the stored payload no longer matches its sha256"})
    try:
        validate_payload(kind, payload)
    except Exception as e:  # noqa: BLE001 - every validation failure is a health problem, reported by code
        probs.append({"code": "PAYLOAD_INVALID", "detail": getattr(e, "message", str(e))[:300]})
        return probs
    if not evaluate_payload(kind, payload, baseline).get("passed"):
        probs.append({"code": "BENCHMARK_REGRESSION", "detail": "the synthetic benchmark no longer passes"})
    return probs


@dataclass(frozen=True)
class RepairPlan:
    payload: dict[str, Any] | None
    source: dict[str, Any]


def plan_repair(conn: Any, kind: str, active: dict[str, Any], baseline: dict[str, float]) -> RepairPlan:
    """The bounded repair: the newest earlier version that still passes every check, else the code defaults (only
    retrieval weighting has defaults). Never new content."""
    from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS

    prev, seen = active.get("previous_proposal_id"), set()
    while prev and prev not in seen and len(seen) < 50:
        seen.add(prev)
        r = conn.execute(text("SELECT proposal_id, version, payload, payload_sha256, previous_proposal_id FROM"
                              " learning_proposals WHERE proposal_id=:p"), {"p": prev}).mappings().first()
        if r is None:
            break
        if not health_problems(kind, dict(r), baseline):
            return RepairPlan(dict(r["payload"]), {"kind": "known_good_version", "id": str(r["proposal_id"]),
                                                   "version": int(r["version"])})
        prev = r["previous_proposal_id"]
    if kind == "retrieval_weighting":
        return RepairPlan({"weights": dict(DEFAULT_WEIGHTS)}, {"kind": "code_defaults", "id": None})
    return RepairPlan(None, {"kind": "none", "id": None})


__all__ = ["INPUT_KINDS", "POISONED", "SELF_HEAL_ACTOR", "STALE", "SYSTEM_KINDS", "UNRESOLVED", "RepairPlan",
           "authority_digest", "check_lineage_input", "current_active", "health_problems", "lineage_checks",
           "live_digest", "now_utc", "plan_repair", "sha", "stale_problem"]
