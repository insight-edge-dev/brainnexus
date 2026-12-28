"""Mission 44 (operator OP-08, OP-09, OP-15; beyond RC4; sandbox, pre-T00): what a brand has learned, as the next run uses it.

Two sources, both decided by a person before they count, both read under the brand's own (tenant, brand) scope:

* ``active``: the brand's ACTIVE Learning Center strategies (proposed, evaluated, approved by someone else, activated).
  They carry topic shares and preferences, format shares, a hook style and short writing guidance. A payload that fails
  its hash is ignored. Writing guidance that says something else than the brand's own tone, voice or words is not given to any
  step; it is kept under ``against_brand`` (``brand_voice.beside_brand``). The basis of each version is kept: a version that rests on synthetic numbers says so wherever it
  is used.
* ``measured``: what earlier pieces of the brand really reached. Only a W16 report with its independent GO counts, and
  of it only usable, recorded facts. Synthetic numbers are counted and reported, never scored.

Nothing here calls a model, writes a row or reads another client's or brand's data.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import text

from brain_nexus.core import content_strategy

HOOK_STYLES = ("lesson", "question", "key_fact")
MAX_GUIDANCE = 6
# metrics where more is better; anything else (cost, bounce, skips ...) is not turned into a score by a guess
HIGHER_IS_BETTER = frozenset({
    "views", "impressions", "reach", "likes", "comments", "shares", "saves", "clicks", "subscribers_gained",
    "watch_time_minutes", "estimated_minutes_watched", "average_view_duration", "average_view_percentage",
    "engagement_rate", "click_through_rate", "ctr", "completion_rate", "followers_gained", "read_rate", "replies",
    "watch_time", "retention_rate", "reactions", "forwards"})
BASIS = {
    "synthetic_observations": "rests on synthetic numbers (sandbox): shown as such, never evidence",
    "recorded_observations": "rests on recorded observations of an approved report",
    "results_seen": "rests on visits and results of published pieces that were seen together, not on a comparison",
    "people_feedback": "rests on what people said about earlier pieces of this brand",
    "practice_feedback": "rests on what people said about practice pieces only",
    "planned_comparison": "rests on a planned comparison of published pieces of this brand",
    "human_judgement": "a person's proposal, approved by another person; no measurement cited"}


def payload_sha256(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _basis(payload: dict[str, Any]) -> str:
    src = payload.get("source") or {}
    if not src:
        return "human_judgement"
    if src.get("kind") == "results" and not src.get("evidence_synthetic_only", True):  # Mission 45
        return "results_seen"
    if src.get("kind") == "feedback":  # Mission 45: a correction, a wish or a rejection with its reason
        return "practice_feedback" if src.get("evidence_synthetic_only") else "people_feedback"
    if src.get("kind") == "experiment":
        return "planned_comparison"
    return "synthetic_observations" if src.get("evidence_synthetic_only", True) else "recorded_observations"


def active(db: Any, tenant: str, brand: str, language: str | None = None) -> dict[str, Any] | None:
    """The brand's ACTIVE strategies in one view, or None. The newest activated version wins where two targets set the
    same single value (the hook style). A learning that names the language it was found in teaches only runs in that
    language (RC4 T061: a finding stays in its tested cohort)."""
    from brain_nexus.agents.central_brain import brand_voice

    lang = (language or "").split("-")[0].lower()
    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT proposal_id, version, target_key, payload, payload_sha256, rationale, approved_by, activated_at"
            " FROM learning_proposals WHERE tenant_id=:t AND brand_id=:b AND scope_level='brand' AND kind='strategy'"
            " AND status='ACTIVE' ORDER BY activated_at DESC NULLS LAST, target_key"),
            {"t": tenant, "b": brand}).mappings().all()
        approved = content_strategy.in_force(conn, tenant, brand)
        own, client = brand_voice.settings_of(conn, tenant, brand)
    out: dict[str, Any] = {"source": [], "records": [], "mix": {}, "reinforce": [], "avoid": [], "formats": {},
                           "hook_style": None, "guidance": [], "against_brand": [], "content_strategy": approved}
    if approved:  # Mission 44, D-11: the strategy the client approved goes first; learning adds what it leaves open
        s = content_strategy.as_learning(approved)
        out.update({k: s[k] for k in ("mix", "formats", "avoid", "guidance")}, source=[s["ref"]], records=[s["record"]])
    fixed = {k: set(out[k]) for k in ("mix", "formats")}
    for r in rows:
        body = r["payload"]
        if payload_sha256(body) != r["payload_sha256"]:
            continue
        if lang and body.get("language") and body["language"] != lang:
            continue
        ref, basis, uses = f"learning:brand:{r['proposal_id']}:v{r['version']}", _basis(body), []
        for k, v in (body.get("topic_mix") or {}).items():
            if k != "other" and isinstance(v, int | float) and not isinstance(v, bool):
                if k not in fixed["mix"]:
                    out["mix"][k] = max(out["mix"].get(k, 0.0), float(v))
                uses.append("topic")
        prefs = body.get("topic_preferences") or {}
        for k in ("reinforce", "avoid"):
            out[k] += [str(x) for x in prefs.get(k) or []]
            uses += ["topic"] if prefs.get(k) else []
        for k, v in (body.get("format_mix") or {}).items():
            if not fixed["formats"]:
                out["formats"][k] = max(out["formats"].get(k, 0.0), float(v))
            uses.append("format")
        if body.get("hook_style") and out["hook_style"] is None:
            out["hook_style"] = {"style": body["hook_style"], "ref": ref}
            uses.append("hook")
        for g in body.get("brief_guidance") or []:
            kept, against = brand_voice.beside_brand(own, client, str(g))
            out["against_brand"] += [{"ref": ref, "text": s} for s in against]
            if kept:
                out["guidance"].append({"ref": ref, "text": kept})
                uses.append("brief")
        out["source"].append(ref)
        out["records"].append({
            "ref": ref, "proposal_id": str(r["proposal_id"]), "version": r["version"], "target_key": r["target_key"],
            "language": body.get("language"), "uses": list(dict.fromkeys(uses)), "basis": basis, "basis_label": BASIS[basis],
            "synthetic": basis in ("synthetic_observations", "practice_feedback"), "approved_by": r["approved_by"],
            "rationale": (r["rationale"] or "")[:300]})
    return out if out["source"] else None


def measured(db: Any, tenant: str, brand: str, *, exclude_run: str | None = None) -> dict[str, Any]:
    """``pieces``: earlier pieces of this brand with real, approved numbers and a 0..1 score per piece (the mean of each
    metric's share of the brand's own best). Fewer than two measured pieces compare nothing: every score is None."""
    from brain_nexus.agents.central_brain.skills_analytics import beyond_reporting

    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT p.execution_id AS run_id, coalesce(p.result->'state'->>'selected_topic', p.objective->>'topic') AS"
            " topic, p.objective->>'pipeline' AS pipeline, p.result->'state'->'topic_choice'->>'item_ref' AS item_ref,"
            " w.execution_id AS report_id, w.result->'facts' AS facts, w.result->>'window_end_at' AS window_end_at"
            " FROM brain_executions p JOIN brain_executions w ON w.tenant_id = p.tenant_id AND w.brand_id = p.brand_id"
            " AND w.execution_id::text = p.result->'state'->'w16'->>'execution_id'"
            " JOIN approvals a ON a.approval_id = w.approval_id AND a.decision = 'GO'"
            " WHERE p.tenant_id=:t AND p.brand_id=:b AND p.objective->>'kind' = 'production_run_b9c'"
            " AND NOT (p.objective ? 'test') AND w.spec_workflow_id = 'W16'"
            " AND (CAST(:x AS uuid) IS NULL OR p.execution_id <> CAST(:x AS uuid))"
            " ORDER BY p.created_at DESC LIMIT 200"), {"t": tenant, "b": brand, "x": exclude_run}).mappings().all()
    pieces, synthetic = [], 0
    for r in rows:
        values: dict[str, list[float]] = {}
        for f in beyond_reporting(r["facts"] or []):
            name = str(f.get("metric") or "").lower()
            if f.get("value") is None or not f.get("usable") or name not in HIGHER_IS_BETTER:
                continue
            if f.get("synthetic", True) or f.get("evidence_class") == "synthetic":
                synthetic += 1
                continue
            values.setdefault(name, []).append(float(f["value"]))
        if values and r["topic"]:
            pieces.append({"run_id": str(r["run_id"]), "report_id": str(r["report_id"]), "topic": r["topic"],
                           "pipeline": r["pipeline"], "item_ref": r["item_ref"], "window_end_at": r["window_end_at"],
                           "metrics": {k: sum(v) / len(v) for k, v in sorted(values.items())}})
    best: dict[str, float] = {}
    for p in pieces:
        for k, v in p["metrics"].items():
            best[k] = max(best.get(k, 0.0), v)
    for p in pieces:
        shares = [v / best[k] for k, v in p["metrics"].items() if best[k] > 0]
        p["score"] = round(sum(shares) / len(shares), 4) if shares and len(pieces) > 1 else None
    return {"pieces": pieces, "synthetic_numbers_ignored": synthetic,
            "note": "recorded numbers of independently approved reports only; not reported is never zero"}


def title_of(r: dict[str, Any]) -> str:
    own = r.get("source_kind") == "content_strategies"
    return f"{'' if own else 'approved learning '}{r['target_key']} v{r['version']}"


def pick_format(formats: dict[str, float], possible: set[str], produced: dict[str, int]) -> dict[str, Any] | None:
    """The possible format furthest behind its learned share, counting what the automation already produced."""
    shares = {k: float(v) for k, v in formats.items() if k in possible and v > 0}
    if not shares:
        return None
    total, n = sum(shares.values()), sum(produced.get(k, 0) for k in shares) + 1
    behind = {k: v / total * n - produced.get(k, 0) for k, v in shares.items()}
    best = min(shares, key=lambda k: (-round(behind[k], 6), k))
    return {"content_format": best, "share": round(shares[best] / total, 4), "produced": produced.get(best, 0),
            "not_possible": sorted(set(formats) - possible)}


def used_rows(learned: dict[str, Any], step_id: str, usage: str, purpose: str, uses: set[str] | None = None,
              **extra: Any) -> list[dict[str, Any]]:
    """Knowledge-reference rows for the learning records a step used (append-only trail of the run)."""
    return [{"step_id": step_id, "usage": usage, "purpose": purpose, "level": "brand", "item_ref": r["ref"],
             "item_id": r["proposal_id"], "title": title_of(r),
             "source_label": r["basis_label"][:200], "source_kind": r.get("source_kind", "learning_proposals"),
             "permission_basis": "brand_owned", "claim_support": False, "synthetic": r["synthetic"], **extra}
            for r in learned["records"] if uses is None or uses & set(r["uses"])]


__all__ = ["BASIS", "HIGHER_IS_BETTER", "HOOK_STYLES", "MAX_GUIDANCE", "active", "measured", "payload_sha256",
           "pick_format", "title_of", "used_rows"]
