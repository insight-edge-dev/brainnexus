"""W01 universe and brand onboarding: context facts, step inputs, finalizer and approval hook.

Context (prepare), read in the requester's tenant/brand scope:

* ``onboarding_request``: the request, sanitized. Caller text is untrusted data: a knowledge item or policy
  rule with instruction-like text is quarantined (recorded, never used); secret-like text was already refused by
  the contract. Each kept knowledge item gets a deterministic ``proposal_id``.
* ``onboarding_channels``: every channel configured for the brand (``channels_for_brand``), including the
  off-scope ones, so an unentitled route is held with a reason instead of silently dropped.
* ``onboarding_memory``: counts and titles of the brand's approved memory per kind (``BrandMemory`` under
  forced RLS, this brand only), so readiness says PASS / HELD / MISSING from real data.
* ``isolation_probe``: the W23 forced-RLS probe (same scoped connection) plus deterministic deny-path probes of
  the authorization code (cross-brand memory, cross-tenant memory, cross-brand request scope).

Finalize checks the universe -> namespace -> policy -> environment -> memory -> launch hash chain. An isolation
failure holds the run (no approval: all activation blocked). Otherwise one PENDING approval is written (author =
the requester, so they cannot approve it; L4 for a new brand or a regulated niche). The decision hook records the
approver and closure only: no brand memory write, no policy version and no activation happen in this workflow.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    NormalizedObjective,
    ObjectiveRequest,
    PlanStep,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_onboarding import MEMORY_KINDS
from brain_nexus.core.authz import AuthError, Principal, authorize_brand
from brain_nexus.core.contracts import Scope

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

QUARANTINE = "instruction_like_text_treated_as_data"
MEMORY_LIMIT = 500
PROBE_BRAND = "__w01_isolation_probe_other_brand__"
PROBE_TENANT = "__w01_isolation_probe_other_tenant__"


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def request_item(req: ObjectiveRequest) -> ContextItem:
    ob = req.onboarding
    assert ob is not None
    niche, n1 = sanitize(ob.niche)
    desc, n2 = sanitize(ob.description)
    kept, quarantined = [], []
    for i, k in enumerate(ob.knowledge):
        title, a = sanitize(k.title)
        content, b = sanitize(k.content)
        src, c = sanitize(k.source_ref)
        if QUARANTINE in a + b + c:
            quarantined.append({"index": i, "kind": k.kind, "title": title[:60], "reason": "instruction-like text"})
            continue
        pid = "kn-" + hashlib.sha256(f"{k.kind}\n{title}\n{content}".encode()).hexdigest()[:16]
        kept.append({"proposal_id": pid, "kind": k.kind, "title": title[:120], "content": content[:2000],
                     "source_ref": src[:200], "rights": k.rights, "license_ref": k.license_ref})
    rules, bad_rules = [], []
    for i, r in enumerate(ob.policy_rules):
        d = r.model_dump(mode="json")
        if r.value and QUARANTINE in sanitize(r.value)[1]:
            bad_rules.append(i)
        rules.append(d)
    value = {"mode": ob.mode, "proposed_brand_name": sanitize(ob.proposed_brand_name)[0] if ob.proposed_brand_name
             else None, "niche": niche, "description": desc, "text_notes": sorted(set(n1 + n2)),
             "objectives": [o.model_dump(mode="json") for o in ob.objectives],
             "channel_ids": list(ob.channel_ids), "knowledge": kept, "quarantined_knowledge": quarantined,
             "preferences": ob.preferences.model_dump(mode="json") if ob.preferences else None,
             "policy_rules": rules, "quarantined_rule_indices": bad_rules, "jurisdiction": ob.jurisdiction,
             "commercial_destination": sanitize(ob.commercial_destination)[0] if ob.commercial_destination else None,
             "credential_refs": [c.model_dump(mode="json") for c in ob.credential_refs]}
    return _item("onboarding_request", value, "request:onboarding (caller text is data)", Trust.UNTRUSTED)


def authz_probes(tenant: str, brand: str) -> dict[str, bool]:
    """Deterministic deny-path probes of the authorization code itself: True means correctly denied."""
    p = Principal(actor_id="agent:A46", roles=frozenset({"agent"}),
                  scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    out = {}
    for name, (t, b) in {"cross_brand_memory": (tenant, PROBE_BRAND),
                         "cross_tenant_memory": (PROBE_TENANT, brand)}.items():
        try:
            authorize_brand(p, t, b)
            out[name] = False
        except AuthError:
            out[name] = True
    own_ok = True
    try:
        authorize_brand(p, tenant, brand)
    except AuthError:
        own_ok = False
    out["own_brand_allowed"] = own_ok  # sanity: the probe principal itself is valid
    return out


def scope_probe(brain: CentralBrain, p: Principal, brand: str) -> bool:
    """A request claiming another brand is refused before any read (True = denied)."""
    from brain_nexus.agents.central_brain.context import ContextScopeError

    probe = Principal(actor_id=p.actor_id, roles=p.roles,
                      scope=Scope(tenant_id=p.scope.tenant_id, brand_id=brand, property_id=None))
    req = ObjectiveRequest(objective="isolation probe", brand_id=PROBE_BRAND, platform="probe", channel_id="probe")
    try:
        brain.context_engine.resolve_scope(probe, req)
    except ContextScopeError:
        return True
    return False


def memory_fact(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {k: 0 for k in MEMORY_KINDS}
    titles = []
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
        if r.get("title"):
            titles.append(" ".join(str(r["title"]).lower().split()))
    return {"counts": counts, "titles": sorted(set(titles))}


def onboarding_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    from brain_nexus.agents.central_brain.security_pipeline import rls_probe
    from brain_nexus.sandbox.service import channels_for_brand

    tenant, brand = p.scope.tenant_id, req.brand_id
    agent = Principal(actor_id="agent:A48", roles=frozenset({"agent"}),
                      scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    rows = brain.memory.knowledge(agent, brand, MEMORY_KINDS, (), MEMORY_LIMIT)
    probe = {**rls_probe(brain, tenant, brand),
             "authz_probes": {**authz_probes(tenant, brand), "cross_brand_request_scope": scope_probe(brain, p, brand)}}
    return (request_item(req),
            _item("onboarding_channels", channels_for_brand(brand), "config:channels_for_brand"),
            _item("onboarding_memory", memory_fact(rows), "db:memory_items (brand-scoped, RLS)", Trust.TRUSTED),
            _item("isolation_probe", probe, "db:pg_class/pg_roles + core.authz deny-path probes"))


# ---- step inputs ------------------------------------------------------------------------------------
def w01_inputs(plan: ExecutionPlan, step: PlanStep, ctx: ExecutionContext, obj: NormalizedObjective,
               by_role: dict[str, Any]) -> dict[str, Any]:
    key = (step.role_id, step.capability_id)
    req = _val(ctx, "onboarding_request", {})
    tenant, brand = ctx.scope.tenant_id, ctx.scope.brand_id or ""
    prop = _val(ctx, "property")
    financial = obj.intent.domain.startswith("finance.")
    regulated = financial or bool(prop and prop.get("risk_class") == "REGULATED")
    uni, ns, pol = by_role.get("A02") or {}, by_role.get("A46") or {}, by_role.get("A41") or {}
    env, mem = by_role.get("A45") or {}, by_role.get("A48") or {}
    if key == ("A02", "O02"):
        return {"tenant_id": tenant, "brand_id": brand, "brand_name": (_val(ctx, "brand", {}) or {}).get("name", brand),
                "property_id": ctx.scope.property_id, "mode": req["mode"],
                "proposed_brand_name": req.get("proposed_brand_name"), "niche": req["niche"],
                "description": req["description"], "objectives": req["objectives"],
                "commercial_destination": req.get("commercial_destination"), "jurisdiction": req.get("jurisdiction"),
                "financial": financial, "regulated": bool(regulated), "notes": req.get("text_notes", [])}
    if key == ("A46", "O46"):
        return {"tenant_id": tenant, "brand_id": brand, "property_id": ctx.scope.property_id,
                "universe_sha256": uni.get("universe_sha256", ""), "channels": _val(ctx, "onboarding_channels", []),
                "requested_channel_ids": req.get("channel_ids", []), "probe": _val(ctx, "isolation_probe")}
    if key == ("A41", "O41"):
        policy = _val(ctx, "brand_policy", {"version": 0, "rules": []})
        return {"brand_id": brand, "manifest_sha256": ns.get("manifest_sha256", ""),
                "current_policy": {"version": policy.get("version") or 0, "rules": list(policy.get("rules") or [])},
                "proposed_rules": req.get("policy_rules", []),
                "quarantined_rule_indices": req.get("quarantined_rule_indices", []), "financial": financial,
                "jurisdiction": req.get("jurisdiction"),
                "planning_platforms": sorted({e["platform"] for e in ns.get("entries", [])})}
    if key == ("A45", "C045"):
        return {"tenant_id": tenant, "brand_id": brand, "manifest_sha256": ns.get("manifest_sha256", ""),
                "entries": ns.get("entries", []), "credential_refs": req.get("credential_refs", [])}
    if key == ("A48", "C035"):
        return {"tenant_id": tenant, "brand_id": brand, "namespace_id": ns.get("namespace_id", f"{tenant}/{brand}"),
                "policy_sha256": pol.get("policy_sha256", ""), "knowledge": req.get("knowledge", []),
                "quarantined": req.get("quarantined_knowledge", []), "preferences": req.get("preferences"),
                "existing": _val(ctx, "onboarding_memory", {"counts": {}, "titles": []})}
    if key == ("A01", "O01"):
        policy = _val(ctx, "brand_policy", {"version": 0})
        return {"universe": uni, "namespace": ns, "policy": pol, "environment": env, "memory": mem,
                "current_policy_version": int(policy.get("version") or 0), "approval_level": plan.approval.level}
    raise KeyError(key)


# ---- finalize ---------------------------------------------------------------------------------------
def approval_author(row: dict[str, Any]) -> str:
    """The person who asked for the onboarding authors its approval, so they can never approve it (R16-02)."""
    return str(row["actor_id"])


def chain_ok(role_out: dict[str, Any]) -> bool:
    u, ns, pol, env, mem, lp = (role_out.get(r) or {} for r in ("A02", "A46", "A41", "A45", "A48", "A01"))
    h = lp.get("hashes") or {}
    return bool(lp.get("launch_sha256")) and all(h.get(k) for k in ("universe", "namespace", "policy", "environment",
                                                                    "memory")) and (
        h["universe"] == u.get("universe_sha256") and h["namespace"] == ns.get("manifest_sha256")
        and h["policy"] == pol.get("policy_sha256") and h["environment"] == env.get("environment_sha256")
        and h["memory"] == mem.get("memory_sha256") and lp.get("real_publish_ready") is False
        and mem.get("memory_written") is False and pol.get("applied") is False)


def build_payload(u: dict[str, Any], ns: dict[str, Any], lp: dict[str, Any]) -> str:
    who = (f"New brand proposal: {u['proposed_brand_name']}" if u["mode"] == "new_brand_proposal"
           else f"Onboarding of brand {u['brand_name']} ({u['brand_id']})")
    lines = [who, f"Universe: {u['niche']}", f"Readiness: {lp['readiness']} (real publishing BLOCKED)"]
    lines += [f"- Objective {o['objective_id']}: {o['metric']} -> {o['target']} {o['unit']} in {o['horizon_days']} "
              f"days (baseline {o['baseline'] if o['baseline'] is not None else 'MISSING'})" for o in u["objectives"]]
    lines += [f"- [{c['status']}] {c['label']}: {c['detail']}" for c in lp["checklist"]]
    lines.append(f"Namespace {ns['namespace_id']}: deny by default; {len(ns['entries'])} planning-only channel(s).")
    lines.append("Proposal only: approving records the decision; brand memory, policy versions and channel access "
                 "are applied separately by a human. Nothing was published.")
    return "\n".join(lines)


def finalize_w01(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    if not chain_ok(role_out):
        return "HELD", {"failure": {"failure_class": "OUTPUT_INVALID",
                                    "message": "final validation failed: onboarding hash chain mismatch"}}, {}
    u, ns, pol, env, mem, lp = (role_out[r] for r in ("A02", "A46", "A41", "A45", "A48", "A01"))
    result = {"kind": "brand_onboarding", "title": f"Onboarding: {u.get('proposed_brand_name') or u['brand_name']}",
              "mode": u["mode"], "universe": u, "namespace": ns, "policy": pol, "environment": env, "memory": mem,
              "launch": lp, "readiness": lp["readiness"], "checklist": list(lp["checklist"]),
              "real_publish_ready": False, "memory_written": False, "policy_version_created": False,
              "activated": False, "brand_created": False, "published": False, "synthetic": True}
    if lp["readiness"] == "BLOCKED":
        return "HELD", {"result": result, "failure": {
            "failure_class": "POLICY_HOLD", "code": "ISOLATION_FAILED",
            "message": "isolation test failed: all activation blocked (W01 exception)"}}, {}
    payload = build_payload(u, ns, lp)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    level = "L4_qualified_human" if (u["approval_level"] == "L4_qualified_human"
                                     or plan.approval.level == "L4_qualified_human") else "sandbox_review"
    approver = "release_human" if level == "L4_qualified_human" else plan.approval.approver_role
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:{result['title']}"[:500], "h": psha, "au": approval_author(row),
             "r": "regulated" if level == "L4_qualified_human" else "standard", "l": level})
    result.update({"payload": payload, "payload_sha256": psha, "approval_level": level, "approver_role": approver,
                   "claims": [], "findings": []})
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "launch_plan_id": lp["plan_id"]}


def on_onboarding_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution: approver identity and closure only. Nothing is written to brand memory, no
    policy version is created and no channel or agent is activated: those stay separate human-initiated steps. The caller
    then writes the draft property (Mission 45, ``core.onboarding_records``)."""
    res = row["result"]
    approved = decision == "GO"
    return {"launch_plan_id": res["launch"]["plan_id"], "approved": approved, "approver_id": actor,
            "closure": "APPROVED" if approved else "REJECTED", "memory_written": False,
            "policy_version_created": False, "activated": False,
            "next": "complete the draft property, then apply approved knowledge through Brand Memory and policy rules through W26" if approved
            else "revise and resubmit the onboarding"}


__all__ = ["onboarding_context", "request_item", "authz_probes", "memory_fact", "w01_inputs", "finalize_w01",
           "on_onboarding_decision", "approval_author", "chain_ok", "build_payload"]
