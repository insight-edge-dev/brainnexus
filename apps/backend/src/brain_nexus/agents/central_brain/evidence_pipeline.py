"""W04 permitted manual data fallback: context facts, step inputs, finalizer and approval hook.

Context (prepare): the manual evidence request, with its free text (source description, notes)
sanitized and treated as untrusted data, and the time the run was assembled (``as_of``, UTC). The
channel and the brand policy come from the standard context, so a channel outside the planning scope
or a platform disabled by policy is refused before any step runs.

Finalize: checks the permission -> evidence -> coverage -> snapshot hash chain, then writes one PENDING
approval of the snapshot for a human (author = the person who filed the evidence, so the creator cannot
approve it). No table is added: the snapshot lives in the execution result and its approval. Nothing is
written to brand memory (the AI index), fetched, scraped or published.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_evidence import definitions
from brain_nexus.core.authz import Principal

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean(s: str, limit: int) -> str:
    return sanitize(s)[0][:limit] if s else ""


def evidence_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest,
                     as_of: str | None = None) -> tuple[ContextItem, ...]:
    ev = req.manual_evidence
    assert ev is not None
    value = {"access_reason": ev.access_reason, "method": ev.method, "collector_role": ev.collector_role,
             "purposes": list(ev.purposes), "restricted": ev.restricted, "ai_permission": ev.ai_permission,
             "source_description": _clean(ev.source_description, 300), "window_start": ev.window_start,
             "window_end": ev.window_end,
             "observations": [{"obs_id": f"o{i}", "metric": o.metric, "value": o.value,
                               "window_start": o.window_start, "window_end": o.window_end,
                               "observed_at": o.observed_at, "note": _clean(o.note, 200)}
                              for i, o in enumerate(ev.observations, start=1)]}
    return (ContextItem(key="manual_evidence_request", status=ContextStatus.AVAILABLE, value=value,
                        source="request:manual_evidence", trust=Trust.UNTRUSTED),
            ContextItem(key="as_of", status=ContextStatus.AVAILABLE, value={"utc": as_of or _now()},
                        source="system:clock", trust=Trust.SYSTEM))


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def w04_inputs(plan: ExecutionPlan, key: tuple[str, str | None], ctx: ExecutionContext,
               by_role: dict[str, Any], brand_id: str) -> dict[str, Any]:
    req = _val(ctx, "manual_evidence_request", {})
    as_of = _val(ctx, "as_of", {}).get("utc", "")
    channel = _val(ctx, "channel", {})
    perm, ev, cov = by_role.get("A42") or {}, by_role.get("A09") or {}, by_role.get("A38") or {}
    if key == ("A42", "C046"):
        pol = _val(ctx, "brand_policy", {"version": 0, "rules": []})
        return {"platform": channel.get("platform", ""), "channel_id": channel.get("channel_id", ""),
                "channel_state": channel, "access_reason": req["access_reason"], "method": req["method"],
                "collector_role": req["collector_role"], "purposes": req["purposes"],
                "restricted": req["restricted"], "ai_permission": req.get("ai_permission", "unknown"),
                "requested_metrics": list(dict.fromkeys(o["metric"] for o in req["observations"])),
                "window_start": req["window_start"], "window_end": req["window_end"],
                "policy_rules": list(pol.get("rules") or []), "policy_version": pol.get("version"), "as_of": as_of}
    if key == ("A09", "C047"):
        return {"permission": perm, "observations": req["observations"],
                "source_description": req["source_description"], "window_start": req["window_start"],
                "window_end": req["window_end"], "as_of": as_of}
    if key == ("A38", "C048"):
        return {"permission": perm, "evidence": ev, "window_start": req["window_start"],
                "window_end": req["window_end"]}
    if key == ("A48", "C035"):
        return {"permission": perm, "evidence": ev, "coverage": cov, "brand_id": brand_id,
                "channel_id": channel.get("channel_id", "")}
    raise KeyError(key)


def _fail(message: str, failure_class: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": failure_class, "message": message}}, {}


def _fmt(v: float | None, unit: str) -> str:
    if v is None:
        return "MISSING (not zero)"
    return f"{int(v)}" if unit == "count" else f"{v:g} {unit}"


def finalize_w04(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    perm, ev, cov, snap = (role_out.get(r) or {} for r in ("A42", "A09", "A38", "A48"))
    h = snap.get("hashes") or {}
    if (perm.get("decision") != "ALLOW" or not snap.get("snapshot_sha256")
            or h.get("permission") != perm.get("permission_sha256") or h.get("evidence") != ev.get("evidence_sha256")
            or h.get("coverage") != cov.get("coverage_sha256") or ev.get("permission_sha256") != h.get("permission")
            or cov.get("evidence_sha256") != h.get("evidence") or snap.get("decision") != "HOLD_FOR_HUMAN_APPROVAL"):
        return _fail("final validation failed: manual evidence hash chain or decision mismatch")
    defs = definitions(perm["platform"])
    w0, w1 = snap["window"]
    lines = [f"Manual evidence snapshot {snap['snapshot_id']} for {perm['channel_id']} ({perm['platform']}), "
             f"window {w0} to {w1}.",
             f"Method: {perm['method_description']} ({perm['method']}); collector role {perm['collector_role']}; "
             f"reason: {perm['access_reason']}.",
             "Manual observation: not live API data, not full-market data. "
             f"{perm['platform']} native definitions only: not comparable with other platforms.",
             f"Coverage {round(float(cov['coverage_ratio']) * 100)}% of the requested metrics:"]
    lines += [f"- {defs[e['metric']]['label']}: {_fmt(e['value'], defs[e['metric']]['unit'])}"
              for e in snap["entries"]]
    counts = ev.get("counts") or {}
    lines.append(f"Observations: {counts.get('ACCEPTED', 0)} accepted, {counts.get('MISSING', 0)} missing, "
                 f"{counts.get('STALE', 0)} stale (refresh tickets), {counts.get('REJECTED', 0)} rejected, "
                 f"{counts.get('CONFLICT', 0)} in conflict.")
    lines.append(f"AI index: {snap['ai_index']['reason']}.")
    lines.append("Approve to keep this snapshot as the channel's manual evidence for the window; reject to discard it. "
                 "Nothing was fetched, scraped or published.")
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Manual evidence {perm['channel_id']} {w0}..{w1}"[:500], "h": psha,
             "au": row["actor_id"]})
    result = {"kind": "manual_evidence", "title": f"Manual evidence {perm['channel_id']} {w0} to {w1}",
              "payload": payload, "payload_sha256": psha, "snapshot_id": snap["snapshot_id"],
              "snapshot_sha256": snap["snapshot_sha256"], "version_name": snap["version_name"],
              "channel_id": perm["channel_id"], "platform": perm["platform"], "window": [w0, w1],
              "entries": list(snap["entries"]), "coverage_ratio": cov["coverage_ratio"],
              "counts": counts, "refresh_tickets": list(ev.get("refresh_tickets") or []),
              "conflict_tickets": list(ev.get("conflict_tickets") or []), "ai_index": snap["ai_index"],
              "retention": snap["retention"], "permission": {k: perm.get(k) for k in (
                  "permission_id", "method", "allowed_purposes", "denied_purposes", "fields", "denied_fields",
                  "transformation", "restricted", "ai_use_permitted", "instruction")},
              "approval_level": "sandbox_review", "approver_role": "sandbox_approver", "findings": [],
              "claims": [], "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "snapshot_id": snap["snapshot_id"]}


def on_evidence_decision(row: dict[str, Any], decision: str) -> dict[str, Any]:
    """Recorded on the execution only: an approved snapshot is still not written to the AI index."""
    res = row["result"]
    return {"snapshot_id": res["snapshot_id"], "approved": decision == "GO", "ai_index_written": False}


__all__ = ["evidence_context", "w04_inputs", "finalize_w04", "on_evidence_decision"]
