"""W23 security isolation and credentials lifecycle: context facts, step inputs, finalizer, approval hook.

Context (prepare), all read in the requester's tenant/brand scope:

* ``credential_request``: the request (credential *reference* and metadata only; the free-text description
  sanitized, redacted and treated as untrusted data). A raw secret never gets this far: the contract
  refuses it before anything is stored.
* ``credential_connector``: the connector (the brand's channel configuration, including off-scope
  channels, so a suspected leak on any connector can be contained).
* ``credential_grantee``: the grantee role and its tool allowlist, from the pinned registry.
* ``credential_registry``: this connector's earlier W23 records and their human decisions (the current
  approved grant, revoked references, references of the brand's other connectors). No new table: the
  records live in the brain execution store and the approvals.
* ``isolation_probe``: forced-RLS deny-path probe against the database (RLS enabled and forced on the
  core tables, rows of other tenants/brands visible through the scoped connection, role bypass flags).
* ``kill_switches``: whether the connector's platform (or the tenant, or everything) is already stopped.

Finalize checks the grant -> credential -> verdict -> containment -> recovery hash chain, scans the result
for secret-like text, then writes one PENDING approval (author = the requester, so it cannot approve its
own request: an independent human approves privilege expansion, revocation and recovery). Nothing is
applied to a vault, provider or connector.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.compliance import disabled_platforms
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_security import RLS_TABLES, credential_state, fingerprint
from brain_nexus.core.redaction import redact, scan

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_HISTORY = 100


def _now() -> str:
    d = datetime.now(timezone.utc)  # ms-Z wire form: it reaches observed_at/opened_at in the step outputs
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    c = req.credential_lifecycle
    assert c is not None
    desc, notes = sanitize(c.description)
    return {"event": c.event, "connector_id": c.connector_id, "credential_ref": c.credential_ref,
            "grantee_role_id": c.grantee_role_id, "operations": list(c.operations), "tools": list(c.tools),
            "issued_at": c.issued_at, "expires_at": c.expires_at, "retention_days": c.retention_days,
            "rotation_method": c.rotation_method,
            "exposure_surfaces": list(c.exposure_surfaces), "description": redact(desc)[:500],
            "description_notes": notes, "availability_overrides": list(c.availability_overrides)}


def history_from_rows(rows: list[dict[str, Any]], decisions: dict[str, str]) -> list[dict[str, Any]]:
    """W23 records of the brand (any connector) with their approval decision (PENDING when undecided)."""
    out = []
    for r in rows:
        res = r.get("result") or {}
        if res.get("kind") != "credential_lifecycle":
            continue
        g = res.get("grant") or {}
        aid = str(r["approval_id"]) if r.get("approval_id") else None
        out.append({"execution_id": str(r["execution_id"]), "event": res.get("event"),
                    "connector_id": res.get("connector_id"), "credential_ref": g.get("credential_ref"),
                    "operations": list(g.get("operations") or []), "tools": list(g.get("tools") or []),
                    "grantee_role_id": g.get("grantee_role_id"), "issued_at": g.get("issued_at"),
                    "expires_at": g.get("expires_at"), "retention_rule": g.get("retention_rule"), "decision": decisions.get(aid or "", "PENDING"),
                    "approval_id": aid, "created_at": str(r.get("created_at") or "")})
    return out


def brand_history(brain: CentralBrain, tenant: str, brand: str) -> list[dict[str, Any]]:
    rows = brain.store.list(tenant, brand, limit=MAX_HISTORY, workflow_id="W23")
    ids = [x["approval_id"] for x in rows if x.get("approval_id")]
    decisions: dict[str, str] = {}
    if ids:
        with brain.db.scoped(tenant, brand) as conn:
            decisions = {str(a): d for a, d in conn.execute(
                text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}
    return history_from_rows(rows, decisions)


def registry_fact(history: list[dict[str, Any]], connector_id: str) -> dict[str, Any]:
    mine = [h for h in history if h["connector_id"] == connector_id]
    state = credential_state(mine)
    others = sorted({h["credential_ref"] for h in history if h["connector_id"] != connector_id and
                     h.get("credential_ref") and h["decision"] in ("GO", "PENDING")})
    return {"current": state["current"], "revoked_refs": state["revoked_refs"],
            "pending_execution_ids": state["pending_execution_ids"], "other_connector_refs": others,
            "records": len(mine)}


def rls_probe(brain: CentralBrain, tenant: str, brand: str) -> dict[str, Any]:
    """Deny-path probe through the same scoped connection every request uses (read-only)."""
    with brain.db.scoped(tenant, brand) as conn:
        rels = conn.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c"
            " JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = ANY(:names)"),
            {"names": list(RLS_TABLES)}).all()
        foreign = conn.execute(text(
            "SELECT (SELECT count(*) FROM brain_executions WHERE tenant_id <> :t) AS executions,"
            " (SELECT count(*) FROM approvals WHERE tenant_id <> :t) AS approvals,"
            " (SELECT count(*) FROM memory_items WHERE tenant_id <> :t OR brand_id <> :b) AS memory_items,"
            " (SELECT count(*) FROM brands WHERE tenant_id <> :t) AS brands"), {"t": tenant, "b": brand}).mappings().one()
        role = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).first()
    return {"tables": {r[0]: {"enabled": bool(r[1]), "forced": bool(r[2])} for r in rels},
            "foreign_rows_visible": {k: int(v) for k, v in dict(foreign).items()},
            "role_bypasses_rls": bool(role and (role[0] or role[1])), "probed_at": _now()}


def kill_switch_fact(brain: CentralBrain, tenant: str, platform: str | None) -> dict[str, Any]:
    with brain.db.scoped(tenant) as conn:
        rows = conn.execute(text(
            "SELECT level, key FROM kill_switches WHERE enabled = false AND ((level = 'global' AND key = '*')"
            " OR (level = 'tenant' AND key = :t) OR (level = 'platform' AND key = :p))"),
            {"t": tenant, "p": platform or ""}).all()
    return {"engaged": [f"{r[0]}:{r[1]}" for r in rows], "platform": platform,
            "platform_engaged": any(r[0] in ("global", "platform", "tenant") for r in rows)}


def security_context(brain: CentralBrain, p: Any, req: ObjectiveRequest,
                     as_of: str | None = None) -> tuple[ContextItem, ...]:
    from brain_nexus.sandbox.service import channels_for_brand  # single source of channel config

    tenant, brand = p.scope.tenant_id, req.brand_id
    fact = request_fact(req)
    ch = next((c for c in channels_for_brand(brand) if c["channel_id"] == fact["connector_id"]), None)
    connector = ({"connector_id": ch["channel_id"], "found": True, "platform": ch["platform"],
                  "planning_scope": bool(ch["planning_scope"]), "live_enabled": bool(ch["live_enabled"]),
                  "state": ch["state"]} if ch else {"connector_id": fact["connector_id"], "found": False})
    agent = brain.registry.agents.get(fact["grantee_role_id"])
    grantee = ({"role_id": agent.id, "found": True, "name": agent.name, "allowed_tools": list(agent.allowed_tools)}
               if agent else {"role_id": fact["grantee_role_id"], "found": False})
    return (
        _item("credential_request", fact, "request:credential_lifecycle (references only; text is data)",
              Trust.UNTRUSTED),
        _item("as_of", {"utc": as_of or _now()}, "system:clock"),
        _item("credential_connector", connector, "config:channels_for_brand", ok=bool(ch)),
        _item("credential_grantee", grantee, "registry:pinned_snapshot", ok=agent is not None),
        _item("credential_registry", registry_fact(brand_history(brain, tenant, brand), fact["connector_id"]),
              "db:brain_executions+approvals (W23 records)"),
        _item("isolation_probe", rls_probe(brain, tenant, brand), "db:pg_class+scoped reads (deny-path probe)"),
        _item("kill_switches", kill_switch_fact(brain, tenant, connector.get("platform")), "db:kill_switches"),
    )


# ---- step inputs (by step index: A46 owns steps 1 and 5) ---------------------------------------------
def w23_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = dict(_val(ctx, "credential_request", {}))
    request = {k: req.get(k) for k in ("event", "connector_id", "credential_ref", "grantee_role_id", "operations",
                                       "tools", "issued_at", "expires_at", "retention_days", "rotation_method", "exposure_surfaces",
                                       "description", "availability_overrides")}
    as_of = _val(ctx, "as_of", {}).get("utc", "")
    scope = {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or ""}
    reg = _val(ctx, "credential_registry", {})
    by_index = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    grant = (by_index.get(1) or {}).get("grant")
    cred, verdict, cont = by_index.get(2) or None, by_index.get(3) or None, by_index.get(4) or None
    idx = step.workflow_step_index
    if idx == 1:
        pol = _val(ctx, "brand_policy", {"version": 0, "rules": []})
        return {"stage": "grant", "scope": scope, "requester": ctx.actor_id, "as_of": as_of, "request": request,
                "connector": _val(ctx, "credential_connector"), "grantee": _val(ctx, "credential_grantee"),
                "current": reg.get("current"), "revoked_refs": list(reg.get("revoked_refs") or []),
                "other_connector_refs": list(reg.get("other_connector_refs") or []),
                "disabled_platforms": sorted(disabled_platforms(pol.get("rules") or []))}
    if idx == 2:
        return {"scope": scope, "as_of": as_of, "grant": grant, "current": reg.get("current"),
                "other_connector_refs": list(reg.get("other_connector_refs") or []),
                "rotation_method": request.get("rotation_method")}
    if idx == 3:
        return {"scope": scope, "grant": grant, "credential": cred, "request": request,
                "trace": {"s1": by_index.get(1) or {}, "s2": cred or {}}, "rls_probe": _val(ctx, "isolation_probe"),
                "plan_model_units": sum(s.max_units for s in plan.steps)}
    if idx == 4:
        return {"scope": scope, "as_of": as_of, "request": request, "grant": grant, "credential": cred,
                "verdict": verdict,
                "platform_kill_switch_engaged": bool(_val(ctx, "kill_switches", {}).get("platform_engaged"))}
    if idx == 5:
        return {"stage": "recovery", "scope": scope, "requester": ctx.actor_id, "as_of": as_of, "request": request,
                "grant": grant, "credential": cred, "verdict": verdict, "containment": cont}
    raise KeyError((step.role_id, step.capability_id))


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": cls, "message": message}}, {}


def finalize_w23(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    by_index = {s.workflow_step_index: outputs.get(s.step_id) or {} for s in plan.steps}
    s1, cs, v, c, s5 = (by_index.get(i) or {} for i in (1, 2, 3, 4, 5))
    g, audit, rec = s1.get("grant") or {}, s1.get("audit") or {}, s5.get("recovery") or {}
    gsha = g.get("grant_sha256")
    h = rec.get("hashes") or {}
    if (not gsha or g.get("decision") != "PROPOSED" or cs.get("grant_sha256") != gsha or v.get("grant_sha256") != gsha
            or (c.get("hashes") or {}).get("grant") != gsha or h.get("grant") != gsha
            or h.get("credential") != cs.get("credential_sha256") or v.get("credential_sha256") != h.get("credential")
            or h.get("verdict") != v.get("verdict_sha256") or (c.get("hashes") or {}).get("verdict") != h.get("verdict")
            or h.get("containment") != c.get("containment_sha256") or rec.get("decision") != "HOLD_FOR_HUMAN_APPROVAL"):
        return _fail("final validation failed: grant/credential/verdict/containment/recovery hash chain mismatch")
    inc = c.get("incident") or None
    lines = [f"Credential lifecycle: {g['event']} for connector {g['connector_id']} ({g.get('platform') or '-'}), "
             f"grantee {g['grantee_role_id']}.",
             f"Grant {g['grant_id']} ({g['action']}): operations {', '.join(g['operations']) or 'none'}; tools "
             f"{', '.join(g['tools']) or 'none'}; reference {g.get('ref_fingerprint') or 'none'}.",
             ("Privilege expansion: added " + ", ".join(list(g["added"]["operations"]) + list(g["added"]["tools"]))
              + ". The requester cannot approve it; an independent human must.")
             if g.get("privilege_expansion") else "No privilege expansion.",
             f"Credential status {cs['status']}" + (f" ({', '.join(cs['flags'])})" if cs.get("flags") else "")
             + f"; connector action {cs['connector_action']}.",
             f"Isolation verdict {v['verdict']}: {v['reason']}.",
             (f"Incident {inc['incident_id']} ({inc['severity']}), escalated to {', '.join(inc['escalated_to'])}; "
              f"{len(c.get('actions') or [])} containment action(s) planned.") if inc else
             f"No incident; {len(c.get('actions') or [])} containment action(s).",
             f"Recovery: {rec['restore_state']}; {len(rec.get('refused_overrides') or [])} availability override(s) "
             "refused; security controls kept.",
             "Approve to record this plan as the connector's credential state; reject to discard it. Nothing was "
             "applied: no vault, provider or connector was contacted, and nothing was published."]
    payload = "\n".join(lines)
    result = {"kind": "credential_lifecycle", "title": f"Credential {g['event']} {g['connector_id']}",
              "payload": payload, "payload_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
              "event": g["event"], "connector_id": g["connector_id"], "platform": g.get("platform"), "grant": g,
              "audit": audit, "credential": cs, "isolation": v, "containment": c, "recovery": rec,
              "privilege_expansion": bool(g.get("privilege_expansion")), "approval_level": "sandbox_review",
              "approver_role": "sandbox_approver", "independent_approval_required": True, "findings": [],
              "claims": [], "applied_to_real_system": False, "published": False, "synthetic": True}
    # the credential reference itself is a reference (allowed); anything secret-like is not
    leaks = scan(result)
    if leaks:
        return _fail("secret-like content found in the result: withheld (" + ", ".join(
            sorted({f["kind"] for f in leaks})) + ")", "POLICY_HOLD")
    psha = result["payload_sha256"]
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Credential {g['event']} {g['connector_id']} ({fingerprint(g.get('credential_ref')) or '-'})"
                  [:500], "h": psha, "au": row["actor_id"]})
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "grant_id": g["grant_id"],
        "incident_id": (inc or {}).get("incident_id")}


# ---- approval hook ----------------------------------------------------------------------------------
def on_security_decision(row: dict[str, Any], decision: str) -> dict[str, Any]:
    """Recorded on the execution; the connector's credential state is derived from these decisions.
    Nothing is applied to a real vault, provider or connector."""
    res = row["result"]
    g = res.get("grant") or {}
    state = {"suspected_leak": "REVOKED_RECORDED", "access_change": "ACCESS_CHANGED_RECORDED"}.get(
        res.get("event"), "ACTIVE_RECORDED") if decision == "GO" else "UNCHANGED"
    return {"grant_id": g.get("grant_id"), "connector_id": res.get("connector_id"), "approved": decision == "GO",
            "credential_state": state, "applied_to_real_system": False}


__all__ = ["security_context", "w23_inputs", "finalize_w23", "on_security_decision", "history_from_rows",
           "registry_fact", "request_fact", "brand_history", "rls_probe"]
