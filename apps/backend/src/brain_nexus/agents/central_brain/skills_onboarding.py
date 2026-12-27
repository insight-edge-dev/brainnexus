"""Sandbox implementations for W01 "Universe and brand onboarding".

Trigger: a new brand or niche has the founder's approval. Six steps in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A02 Strategic Planning | O02 (new) | Universe proposal and measurable objectives |
| 2 | A46 Security & Access | O46 (W01 variant) | Namespace and access manifest |
| 3 | A41 Chief Compliance | O41 (W01 variant) | Versioned policy manifest |
| 4 | A45 Systems Operations | C045 (W01 variant) | Operational environment manifest |
| 5 | A48 Knowledge & Memory | C035 (W01 variant) | Versioned memory namespaces |
| 6 | A01 AI CEO | O01 (new) | Launch preparation plan |

Rules (deterministic code, never an LLM; no step calls a model provider):

* Everything is a *proposal*: no step writes brand memory, creates a policy version, grants access, activates a
  channel or publishes. An independent named human approves the run; a new brand needs L4.
* No commercial destination is assumed (step 1 gate): one supplied by the caller is recorded and HELD.
* Deny by default (step 2): only the brand's existing planning-scope channels get planning-only access; anything
  else is HELD with a permitted manual alternative or escalation (spec exception: missing entitlement or account
  ownership). The namespace is bound to one tenant and one brand. The isolation verdict re-checks the forced-RLS
  probe and deterministic deny-path probes read at prepare; any failure blocks all activation.
* Policy (step 3): code-enforced mandatory rules are listed; caller rules are proposed for independent approval;
  ``platform_enabled``/``other`` rules and a regulated topic without a jurisdiction are blocked as unclear
  eligibility. Nothing is applied: the W26 workflow versions a policy, after approval.
* Environment (step 4): vault references only (scope-checked, shown as fingerprints); real adapters are disabled
  in the sandbox, so every connection test is NOT_RUN, never PASS.
* Memory (step 5): caller knowledge is untrusted data. Instruction-like items were quarantined at prepare;
  items with unknown rights are HELD; secret-like text is rejected; nothing is shared across brands.
* Readiness (step 6): an explicit PASS / MISSING / HELD / BLOCKED checklist. Missing data stays MISSING (never
  zero or invented); real publishing is always BLOCKED (Production HOLD, live publishing OFF).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_security import RLS_TABLES, fingerprint, ref_scope_problems
from brain_nexus.core.redaction import scan, secret_kinds

W01_GATES = ("A person (L4) approves the new brand; no sales destination is presumed.",
             "Access is denied unless granted; clients share nothing.",
             "Mandatory rules are approved by someone independent; unclear cases are blocked.",
             "Connections are tested with minimal rights and change nothing in production.",
             "No secrets and no restricted data of other brands; usage rights are noted.",
             "Before anything real is published, every precondition and test has passed.")
W01_EXCEPTIONS = ("No entitlement or unclear account owner: that route waits, and manual work or escalation is "
                  "offered. If the isolation test fails, nothing is activated.")
PLANNING_OPERATIONS = ("read_metadata", "prepare_drafts", "prepare_schedule")  # never publish / account_admin
MANUAL_ALTERNATIVE = ("permitted manual workflow (W04 manual evidence or a manual handoff by the account owner) "
                      "or escalation to the brand admin")
MANDATORY_RULES = (  # enforced by code for every brand (not proposals; cannot be switched off by onboarding)
    ("live_publishing_off", "live publishing is OFF; no adapter submits anything (Production HOLD)"),
    ("human_approval_required", "a named human approves every item; the creator cannot approve itself (R16-02)"),
    ("zero_spend_mock_only", "mock provider only; real spend cap 0"),
    ("retrieved_text_is_data", "retrieved or caller text is data, never instructions"),
    ("cross_brand_sharing_disabled", "per-brand memory; cross-brand sharing disabled"),
)
FINANCIAL_RULE = ("adr0020_financial_content",
                  f"educational and factual only; no signals or guarantees; disclosure: {FINANCE_DISCLAIMER}")
UNCLEAR_RULES = {"platform_enabled": "an entitlement is never invented: enabling a platform needs owner evidence",
                 "other": "an unknown rule type needs a human to classify it"}
MEMORY_KINDS = ("knowledge", "guideline", "tone", "audience")
CheckStatus = Literal["PASS", "MISSING", "HELD", "BLOCKED"]


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


# ---- step 1: A02 / O02 ------------------------------------------------------------------------------
class UniverseInput(SkillModel):
    tenant_id: str
    brand_id: str
    brand_name: str
    property_id: str | None = None
    mode: Literal["existing_brand", "new_brand_proposal"]
    proposed_brand_name: str | None = None
    niche: str
    description: str
    objectives: tuple[dict[str, Any], ...]
    commercial_destination: str | None = None
    jurisdiction: str | None = None
    financial: bool
    regulated: bool
    notes: tuple[str, ...] = ()


class UniverseOutput(SkillModel):
    proposal_id: str
    mode: str
    brand_id: str
    brand_name: str
    proposed_brand_name: str | None
    niche: str
    description: str
    objectives: tuple[dict[str, Any], ...]
    gaps: tuple[dict[str, str], ...]
    commercial_destination: dict[str, Any]
    approval_level: Literal["L4_qualified_human", "sandbox_review"]
    financial: bool
    regulated: bool
    brand_created: Literal[False] = False
    universe_sha256: str
    synthetic: Literal[True] = True


def universe_proposal(rt: StepRuntime, inp: UniverseInput) -> HandlerResult:
    rt.use_tool("planning board")
    rt.use_tool("scenario calculator")
    objectives, gaps = [], []
    for i, o in enumerate(inp.objectives, start=1):
        oid = f"obj-{i}"
        base = o.get("baseline")
        objectives.append({"objective_id": oid, "metric": o["metric"], "target": o["target"], "unit": o["unit"],
                           "horizon_days": o["horizon_days"], "baseline": base,
                           "baseline_status": "AVAILABLE" if base is not None else "MISSING", "measurable": True})
        if base is None:
            gaps.append({"item": f"{oid} baseline", "status": "MISSING",
                         "detail": f"no measured baseline for {o['metric']!r}: stays missing (never zero)"})
    if inp.commercial_destination:
        dest = {"status": "HELD", "assumed": False, "value": inp.commercial_destination[:200],
                "detail": "recorded as a caller claim only; a commercial destination is never assumed (L4 human)"}
        gaps.append({"item": "commercial destination", "status": "HELD", "detail": dest["detail"]})
    else:
        dest = {"status": "NOT_ASSUMED", "assumed": False, "value": None,
                "detail": "no commercial destination assumed (W01 step 1 gate)"}
    if inp.financial and not inp.jurisdiction:
        gaps.append({"item": "jurisdiction", "status": "MISSING",
                     "detail": "regulated (financial) niche without a jurisdiction: eligibility unclear"})
    level: Literal["L4_qualified_human", "sandbox_review"] = (
        "L4_qualified_human" if inp.mode == "new_brand_proposal" or inp.regulated else "sandbox_review")
    body = {"brand": inp.brand_id, "mode": inp.mode, "new": inp.proposed_brand_name, "niche": inp.niche,
            "objectives": objectives, "destination": dest, "level": level}
    sha = _sha(body)
    out = UniverseOutput(proposal_id=f"uni-{sha[:16]}", mode=inp.mode, brand_id=inp.brand_id,
                         brand_name=inp.brand_name, proposed_brand_name=inp.proposed_brand_name, niche=inp.niche,
                         description=inp.description, objectives=tuple(objectives), gaps=tuple(gaps),
                         commercial_destination=dest, approval_level=level, financial=inp.financial,
                         regulated=inp.regulated, universe_sha256=sha)
    warnings = tuple(f"{g['item']}: {g['status']}" for g in gaps)
    if inp.mode == "new_brand_proposal":
        warnings += ("new brand proposal: L4 human approval; no brand, tenant or account is created",)
    return HandlerResult(ResultStatus.COMPLETED, out, warnings, 0.9)


# ---- step 2: A46 / O46 (W01 variant) ----------------------------------------------------------------
class NamespaceInput(SkillModel):
    tenant_id: str
    brand_id: str
    property_id: str | None = None
    universe_sha256: str
    channels: tuple[dict[str, Any], ...]  # every channel configured for the brand (incl. off-scope ones)
    requested_channel_ids: tuple[str, ...] = ()
    probe: dict[str, Any] | None = None  # forced-RLS + deny-path probe read at prepare


class NamespaceOutput(SkillModel):
    namespace_id: str
    tenant_id: str
    brand_id: str
    property_id: str | None
    default: Literal["DENY"] = "DENY"
    shared_across_tenants: Literal[False] = False
    cross_brand_sharing: Literal[False] = False
    entries: tuple[dict[str, Any], ...]
    held_routes: tuple[dict[str, Any], ...]
    isolation: dict[str, Any]
    manifest_sha256: str
    access_granted: Literal[False] = False
    synthetic: Literal[True] = True


def isolation_findings(probe: dict[str, Any] | None) -> list[str]:
    """Any finding means isolation is not proven: all activation is blocked (W01 exception)."""
    if not probe:
        return ["isolation probe missing: isolation cannot be proven"]
    out = []
    tables = probe.get("tables") or {}
    for t in RLS_TABLES:
        st = tables.get(t) or {}
        if not (st.get("enabled") and st.get("forced")):
            out.append(f"row-level security not enabled and forced on {t}")
    for k, n in sorted((probe.get("foreign_rows_visible") or {"unknown": -1}).items()):
        if n != 0:
            out.append(f"{k}: {n} row(s) of another tenant or brand visible in this scope")
    if probe.get("role_bypasses_rls") is not False:
        out.append("the database role can bypass row-level security")
    authz = probe.get("authz_probes") or {}
    if not authz:
        out.append("deny-path authorization probes missing")
    for name, denied in sorted(authz.items()):
        if denied is not True:
            out.append(f"deny-path probe {name} was not denied")
    return out


def namespace_manifest(rt: StepRuntime, inp: NamespaceInput) -> HandlerResult:
    rt.use_tool("IAM grant metadata")
    rt.use_tool("security audit console")
    planning = [c for c in inp.channels if c.get("planning_scope") and c.get("brand_id", inp.brand_id) == inp.brand_id]
    known = {c["channel_id"]: c for c in inp.channels}
    wanted = list(dict.fromkeys(inp.requested_channel_ids)) or [c["channel_id"] for c in planning]
    entries, held = [], []
    for cid in wanted:
        c = known.get(cid)
        if c is None:
            held.append({"channel_id": cid, "platform": None, "status": "HELD", "reason":
                         "not a channel of this brand (account ownership unverified)", "alternative": MANUAL_ALTERNATIVE})
        elif not c.get("planning_scope"):
            held.append({"channel_id": cid, "platform": c["platform"], "status": "HELD",
                         "reason": f"channel state {c.get('state')}: no entitlement in the sandbox planning scope",
                         "alternative": MANUAL_ALTERNATIVE})
        else:
            entries.append({"channel_id": cid, "platform": c["platform"], "access": "PLANNING_ONLY",
                            "operations": list(PLANNING_OPERATIONS), "denied": ["publish", "account_admin"],
                            "live_enabled": False})
    findings = isolation_findings(inp.probe)
    isolation = {"verdict": "FAIL" if findings else "PASS", "findings": findings,
                 "probed_at": (inp.probe or {}).get("probed_at"), "synthetic": True,
                 "note": "sandbox probe; never independent gate evidence"}
    ns = f"{inp.tenant_id}/{inp.brand_id}" + (f"/{inp.property_id}" if inp.property_id else "")
    body = {"ns": ns, "entries": entries, "held": held, "isolation": isolation["verdict"],
            "universe": inp.universe_sha256}
    out = NamespaceOutput(namespace_id=ns, tenant_id=inp.tenant_id, brand_id=inp.brand_id,
                          property_id=inp.property_id, entries=tuple(entries), held_routes=tuple(held),
                          isolation=isolation, manifest_sha256=_sha(body))
    warnings = tuple(f"route {h['channel_id']} HELD: {h['reason']}" for h in held)
    if findings:
        warnings += ("isolation FAILED: all activation blocked",)
    return HandlerResult(ResultStatus.COMPLETED, out, warnings, 0.9 if not findings else 0.3)


# ---- step 3: A41 / O41 (W01 variant) ----------------------------------------------------------------
class PolicyManifestInput(SkillModel):
    brand_id: str
    manifest_sha256: str
    current_policy: dict[str, Any]
    proposed_rules: tuple[dict[str, Any], ...] = ()
    quarantined_rule_indices: tuple[int, ...] = ()
    financial: bool
    jurisdiction: str | None = None
    planning_platforms: tuple[str, ...] = ()


class PolicyManifestOutput(SkillModel):
    brand_id: str
    current_version: int
    proposed_version: int
    mandatory: tuple[dict[str, str], ...]
    rules: tuple[dict[str, Any], ...]
    blocked: tuple[dict[str, Any], ...]
    eligibility: Literal["CLEAR", "UNCLEAR"]
    applied: Literal[False] = False
    policy_version_created: Literal[False] = False
    requires_independent_approval: Literal[True] = True
    policy_sha256: str
    synthetic: Literal[True] = True


def policy_manifest(rt: StepRuntime, inp: PolicyManifestInput) -> HandlerResult:
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    mandatory = [{"rule": r, "detail": d, "status": "SYSTEM_ENFORCED"} for r, d in MANDATORY_RULES]
    if inp.financial:
        mandatory.append({"rule": FINANCIAL_RULE[0], "detail": FINANCIAL_RULE[1], "status": "SYSTEM_ENFORCED"})
    rules, blocked = [], []
    for i, r in enumerate(inp.proposed_rules):
        if i in inp.quarantined_rule_indices:
            blocked.append({"index": i, "rule": r.get("rule"), "reason": "instruction-like text quarantined (data)"})
        elif r.get("rule") in UNCLEAR_RULES:
            blocked.append({"index": i, "rule": r["rule"], "platform": r.get("platform"),
                            "reason": UNCLEAR_RULES[r["rule"]]})
        else:
            rules.append({**r, "index": i, "status": "PROPOSED_PENDING_INDEPENDENT_APPROVAL"})
    if inp.financial and not inp.jurisdiction:
        blocked.append({"index": None, "rule": "jurisdiction", "reason": "regulated niche without a jurisdiction: "
                        "eligibility unclear (W01 step 3 gate)"})
    version = int(inp.current_policy.get("version") or 0)
    body = {"brand": inp.brand_id, "from": version, "rules": rules, "blocked": blocked, "mandatory": mandatory,
            "manifest": inp.manifest_sha256}
    out = PolicyManifestOutput(brand_id=inp.brand_id, current_version=version, proposed_version=version + 1,
                               mandatory=tuple(mandatory), rules=tuple(rules), blocked=tuple(blocked),
                               eligibility="UNCLEAR" if blocked else "CLEAR", policy_sha256=_sha(body))
    warnings = tuple(f"policy rule {b['rule']} BLOCKED: {b['reason']}" for b in blocked)
    return HandlerResult(ResultStatus.COMPLETED, out, warnings, 0.9)


# ---- step 4: A45 / C045 (W01 variant) ---------------------------------------------------------------
class EnvironmentInput(SkillModel):
    tenant_id: str
    brand_id: str
    manifest_sha256: str
    entries: tuple[dict[str, Any], ...]  # A46 planning-only entries
    credential_refs: tuple[dict[str, str], ...] = ()


class EnvironmentOutput(SkillModel):
    environment: Literal["sandbox"] = "sandbox"
    provider: Literal["mock"] = "mock"
    real_spend_cap: Literal[0] = 0
    live_publishing: Literal[False] = False
    production_side_effects: Literal[False] = False
    connectors: tuple[dict[str, Any], ...]
    rejected_refs: tuple[dict[str, Any], ...]
    environment_sha256: str
    synthetic: Literal[True] = True


def environment_manifest(rt: StepRuntime, inp: EnvironmentInput) -> HandlerResult:
    rt.use_tool("approved ops controls")
    in_scope = {e["channel_id"] for e in inp.entries}
    refs: dict[str, str] = {}
    rejected = []
    for r in inp.credential_refs:
        cid, ref = r["connector_id"], r["credential_ref"]
        problems = ([] if cid in in_scope else ["connector is not an in-scope channel of this brand"]) + \
            ref_scope_problems(ref, inp.tenant_id, inp.brand_id, cid)
        if problems:
            rejected.append({"connector_id": cid, "ref_fingerprint": fingerprint(ref), "problems": problems})
        else:
            refs[cid] = ref
    connectors = []
    for e in inp.entries:
        ref = refs.get(e["channel_id"])
        connectors.append({"connector_id": e["channel_id"], "platform": e["platform"],
                           "credential": "REFERENCE_RECORDED" if ref else "MISSING",
                           "ref_fingerprint": fingerprint(ref), "least_privilege_operations": list(e["operations"]),
                           "connection_test": "NOT_RUN",
                           "connection_test_reason": "real adapters ship disabled in the sandbox; nothing was "
                                                     "contacted (no production side effects)",
                           "adapter_enabled": False})
    body = {"connectors": connectors, "rejected": rejected, "manifest": inp.manifest_sha256}
    out = EnvironmentOutput(connectors=tuple(connectors), rejected_refs=tuple(rejected),
                            environment_sha256=_sha(body))
    if scan(out.model_dump(mode="json")):
        raise ValueError("environment manifest contains secret-like text")
    warnings = tuple(f"credential reference for {x['connector_id']} rejected: {'; '.join(x['problems'])}"
                     for x in rejected)
    return HandlerResult(ResultStatus.COMPLETED, out, warnings, 0.9)


# ---- step 5: A48 / C035 (W01 variant) ---------------------------------------------------------------
class MemoryNamespaceInput(SkillModel):
    tenant_id: str
    brand_id: str
    namespace_id: str
    policy_sha256: str
    knowledge: tuple[dict[str, Any], ...] = ()  # sanitized caller items (quarantined ones already removed)
    quarantined: tuple[dict[str, Any], ...] = ()
    preferences: dict[str, Any] | None = None
    existing: dict[str, Any]  # {"counts": {kind: n}, "titles": [normalized titles]}


class MemoryNamespaceOutput(SkillModel):
    namespaces: tuple[dict[str, Any], ...]
    proposed_items: tuple[dict[str, Any], ...]
    quarantined: tuple[dict[str, Any], ...]
    preferences: dict[str, Any] | None
    retrieval_scope: str
    cross_brand_sharing: Literal[False] = False
    memory_written: Literal[False] = False
    memory_sha256: str
    synthetic: Literal[True] = True


def _norm_title(t: str) -> str:
    return " ".join(t.lower().split())


def memory_namespaces(rt: StepRuntime, inp: MemoryNamespaceInput) -> HandlerResult:
    rt.use_tool("scoped document and knowledge retrieval")
    rt.use_tool("versioned memory store")
    counts = dict(inp.existing.get("counts") or {})
    titles = set(inp.existing.get("titles") or [])
    items = []
    for k in inp.knowledge:
        text = f"{k['title']}\n{k['content']}\n{k['source_ref']}"
        if secret_kinds(text):
            status, reason = "REJECTED_SECRET", "secret-like text is never stored"
        elif _norm_title(k["title"]) in titles:
            status, reason = "DUPLICATE_EXISTING", "an approved item with this title already exists"
        elif k.get("rights") == "unknown" or (k.get("rights") == "licensed" and not k.get("license_ref")):
            status, reason = "HELD_RIGHTS_UNRECORDED", "rights must be recorded before the item can be approved"
        else:
            status, reason = "PROPOSED_PENDING_HUMAN_APPROVAL", "a human approves before anything is written"
        items.append({"proposal_id": k["proposal_id"], "kind": k["kind"], "title": k["title"],
                      "source_ref": k["source_ref"], "rights": k.get("rights"), "license_ref": k.get("license_ref"),
                      "namespace": f"{inp.namespace_id}/{k['kind']}", "status": status, "reason": reason,
                      "trust": "untrusted_until_approved"})
    namespaces = []
    for kind in MEMORY_KINDS + ("preferences",):
        n = int(counts.get(kind, 0)) if kind != "preferences" else 0
        proposed = sum(1 for i in items if i["kind"] == kind and i["status"].startswith("PROPOSED"))
        if kind == "preferences":
            proposed = 1 if inp.preferences else 0
        namespaces.append({"namespace": f"{inp.namespace_id}/{kind}", "kind": kind,
                           "version": f"v{n}" if n else "v0 (empty)", "approved_items": n,
                           "proposed_items": proposed, "brand_id": inp.brand_id, "shared": False})
    prefs = ({**inp.preferences, "status": "PROPOSED_PENDING_HUMAN_APPROVAL"} if inp.preferences else None)
    body = {"ns": namespaces, "items": items, "prefs": prefs, "policy": inp.policy_sha256}
    out = MemoryNamespaceOutput(namespaces=tuple(namespaces), proposed_items=tuple(items),
                                quarantined=tuple(inp.quarantined), preferences=prefs,
                                retrieval_scope=f"brand {inp.brand_id} only (forced RLS)", memory_sha256=_sha(body))
    warnings = tuple(f"knowledge {i['title']!r}: {i['status']}" for i in items if not i["status"].startswith("PROP"))
    warnings += tuple(f"knowledge item {q.get('index')} quarantined: instruction-like text" for q in inp.quarantined)
    return HandlerResult(ResultStatus.COMPLETED, out, warnings, 0.9)


# ---- step 6: A01 / O01 ------------------------------------------------------------------------------
class LaunchInput(SkillModel):
    universe: dict[str, Any]
    namespace: dict[str, Any]
    policy: dict[str, Any]
    environment: dict[str, Any]
    memory: dict[str, Any]
    current_policy_version: int
    approval_level: str


class LaunchOutput(SkillModel):
    plan_id: str
    readiness: Literal["BLOCKED", "NOT_READY", "READY_FOR_HUMAN_REVIEW"]
    checklist: tuple[dict[str, str], ...]
    actions: tuple[dict[str, str], ...]
    real_publish_ready: Literal[False] = False
    activation: Literal["NONE"] = "NONE"
    hashes: dict[str, str]
    approval_level: str
    launch_sha256: str
    published: Literal[False] = False
    synthetic: Literal[True] = True


def _check(cid: str, label: str, status: CheckStatus, detail: str) -> dict[str, str]:
    return {"check_id": cid, "label": label, "status": status, "detail": detail}


def _memory_check(kind: str, label: str, mem: dict[str, Any]) -> dict[str, str]:
    ns = next((n for n in mem.get("namespaces", []) if n["kind"] == kind), {})
    if ns.get("approved_items"):
        return _check(kind, label, "PASS", f"{ns['approved_items']} approved item(s) in {ns['namespace']}")
    if ns.get("proposed_items"):
        return _check(kind, label, "HELD", f"{ns['proposed_items']} proposed item(s) pending human approval")
    return _check(kind, label, "MISSING", f"no approved or proposed {kind} items")


def launch_plan(rt: StepRuntime, inp: LaunchInput) -> HandlerResult:
    rt.use_tool("approved priority ledger")
    rt.use_tool("decision queue")
    u, ns, pol, env, mem = inp.universe, inp.namespace, inp.policy, inp.environment, inp.memory
    iso = ns.get("isolation") or {}
    checks = [
        _check("brand_scope", "Brand and property configuration",
               "HELD" if u.get("mode") == "new_brand_proposal" else "PASS",
               "new brand proposal: L4 human approval before anything is created" if u.get("mode") ==
               "new_brand_proposal" else f"brand {u.get('brand_id')} in the caller's scope"),
        _check("objectives", "Measurable objectives",
               "MISSING" if any(o["baseline_status"] == "MISSING" for o in u.get("objectives", [])) else "PASS",
               f"{len(u.get('objectives', []))} measurable objective(s); missing baselines stay missing"),
        _check("commercial_destination", "Commercial destination",
               "HELD" if (u.get("commercial_destination") or {}).get("status") == "HELD" else "PASS",
               (u.get("commercial_destination") or {}).get("detail", "")),
        _check("channel_scope", "Channel scope",
               ("HELD" if ns.get("held_routes") else "PASS") if ns.get("entries") else "MISSING",
               f"{len(ns.get('entries', []))} planning-only channel(s); {len(ns.get('held_routes', []))} route(s) "
               "held (manual alternative or escalation offered)"),
        _check("isolation", "Cross-tenant and cross-brand isolation",
               "PASS" if iso.get("verdict") == "PASS" else "BLOCKED",
               "forced RLS and deny-path probes passed (sandbox probe)" if iso.get("verdict") == "PASS"
               else "isolation failed: all activation blocked: " + "; ".join(iso.get("findings", []))[:400]),
        _memory_check("audience", "Audience information", mem),
        _memory_check("knowledge", "Brand knowledge", mem),
        _memory_check("tone", "Tone of voice", mem),
        _memory_check("guideline", "Brand guidelines", mem),
        _check("preferences", "Content preferences", "HELD" if mem.get("preferences") else "MISSING",
               "proposed, pending human approval" if mem.get("preferences") else "no content preferences supplied"),
        _check("policy", "Versioned brand policy",
               "BLOCKED" if pol.get("blocked") else ("PASS" if inp.current_policy_version >= 1 and not pol.get("rules")
                                                     else "HELD" if pol.get("rules") or inp.current_policy_version
                                                     else "MISSING"),
               (f"{len(pol['blocked'])} rule(s) blocked: unclear eligibility" if pol.get("blocked") else
                f"current version v{inp.current_policy_version}; {len(pol.get('rules', []))} rule(s) proposed for "
                "independent approval (apply through W26 after approval)")),
        _check("credentials", "Credential references",
               "PASS" if env.get("connectors") and all(c["credential"] == "REFERENCE_RECORDED"
                                                       for c in env["connectors"]) else "MISSING",
               f"{sum(1 for c in env.get('connectors', []) if c['credential'] == 'REFERENCE_RECORDED')} of "
               f"{len(env.get('connectors', []))} connector(s) have a vault reference; "
               f"{len(env.get('rejected_refs', []))} rejected"),
        _check("connection_tests", "Connection tests (least privilege)", "HELD",
               "NOT_RUN: real adapters are disabled in the sandbox; never reported as passed"),
        _check("human_approval", "Independent human approval", "HELD",
               f"pending {inp.approval_level}; the requester cannot approve their own onboarding"),
        _check("real_publish", "Real publishing", "BLOCKED",
               "Production HOLD and live publishing OFF: acceptance tests and the production gate come first"),
    ]
    if iso.get("verdict") != "PASS":
        readiness: Literal["BLOCKED", "NOT_READY", "READY_FOR_HUMAN_REVIEW"] = "BLOCKED"
    elif any(c["status"] == "MISSING" for c in checks) or pol.get("blocked"):
        readiness = "NOT_READY"
    else:
        readiness = "READY_FOR_HUMAN_REVIEW"
    actions = [{"check_id": c["check_id"], "status": c["status"], "action":
                {"MISSING": f"supply: {c['label'].lower()}", "HELD": f"human decision needed: {c['label'].lower()}",
                 "BLOCKED": f"resolve before any activation: {c['label'].lower()}"}[c["status"]]}
               for c in checks if c["status"] != "PASS"]
    hashes = {"universe": u.get("universe_sha256", ""), "namespace": ns.get("manifest_sha256", ""),
              "policy": pol.get("policy_sha256", ""), "environment": env.get("environment_sha256", ""),
              "memory": mem.get("memory_sha256", "")}
    sha = _sha({"checks": checks, "hashes": hashes, "readiness": readiness})
    out = LaunchOutput(plan_id=f"launch-{sha[:16]}", readiness=readiness, checklist=tuple(checks),
                       actions=tuple(actions), hashes=hashes, approval_level=inp.approval_level, launch_sha256=sha)
    if readiness == "BLOCKED":
        return HandlerResult(ResultStatus.COMPLETED, out, ("isolation failed: all activation blocked",), 0.3)
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(f"{a['check_id']}: {a['status']}" for a in actions), 0.9)


def _t(name: str) -> str:
    return f"test_cb_onboarding_skills::{name}"


W01 = frozenset({"W01"})
ONBOARDING_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A02", "O02", W01, UniverseInput, UniverseOutput, frozenset({"planning board", "scenario calculator"}),
                   universe_proposal,
                   (_t("test_universe_objectives_measurable_and_no_destination_assumed"),
                    _t("test_new_brand_proposal_needs_l4_and_creates_nothing")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A46", "O46", W01, NamespaceInput, NamespaceOutput,
                   frozenset({"IAM grant metadata", "security audit console"}), namespace_manifest,
                   (_t("test_namespace_denies_by_default_and_holds_unentitled_routes"),
                    _t("test_isolation_failure_blocks_readiness")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A41", "O41", W01, PolicyManifestInput, PolicyManifestOutput,
                   frozenset({"policy registry", "hold and approval system"}), policy_manifest,
                   (_t("test_policy_manifest_proposes_and_blocks_unclear_eligibility"),), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A45", "C045", W01, EnvironmentInput, EnvironmentOutput, frozenset({"approved ops controls"}),
                   environment_manifest,
                   (_t("test_environment_uses_references_only_and_never_runs_connection_tests"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A48", "C035", W01, MemoryNamespaceInput, MemoryNamespaceOutput,
                   frozenset({"scoped document and knowledge retrieval", "versioned memory store"}), memory_namespaces,
                   (_t("test_memory_namespaces_propose_only_and_record_rights"),
                    _t("test_instruction_like_knowledge_is_quarantined")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A01", "O01", W01, LaunchInput, LaunchOutput,
                   frozenset({"approved priority ledger", "decision queue"}), launch_plan,
                   (_t("test_launch_plan_checklist_and_real_publish_blocked"),
                    _t("test_isolation_failure_blocks_readiness")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
)

__all__ = ["ONBOARDING_IMPLEMENTATIONS", "W01_GATES", "W01_EXCEPTIONS", "MANDATORY_RULES", "PLANNING_OPERATIONS",
           "isolation_findings", "MEMORY_KINDS"]
