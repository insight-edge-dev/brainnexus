"""Sandbox implementations for W26 "Compliance, policy and rights change management".

A brand policy change (a new platform rule, an expired licence, a jurisdiction note, a manual review
outcome) becomes a new, hashed, append-only **policy version**, and everything it affects is found and
taken out of the production path before anything else can use it. Six (role, capability) handlers, one
per W26 step, in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A42 Platform Compliance | C046 Source permission registry | change impact record: new versioned rule set |
| 2 | A43 Content & Rights | C034 Image/video provenance (W26 variant) | asset impact list: revoke stale approvals |
| 3 | A41 Chief Compliance | O41 operating capability | versioned policy disposition; mandatory veto |
| 4 | A46 Security & Access | O46 operating capability | scoped access change (reductions only) |
| 5 | A29 Scheduling & Publishing | C040 (W26 variant, prepare-only) | updated queue: holds/cancellations, exact hashes |
| 6 | A48 Knowledge & Memory | C035 Asset naming and versioning | memory update and lineage |

Rules (deterministic code, never an LLM):

* Policy only gets **stricter** here. A rule that would add an entitlement (``platform_enabled``) is
  never applied: the step may not assume an entitlement nobody confirmed, and live publishing is OFF.
  An unknown rule (``other``) holds the run for a human ("unknown rule: hold and ask a human").
* The compliance veto is mandatory: a request to keep affected assets anyway (``override_veto``) is
  refused and recorded; Growth/CEO roles cannot override it.
* Every affected approval is **revoked** (not deleted), every linked calendar entry held, every prepared
  schedule cancelled, every memory item built on an expired source retracted, so obsolete guidance is
  never retrieved as current. Records hold IDs and hashes only, never the content itself.
* Nothing is published or submitted. The new version waits for a human to confirm it.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import brand_policy_findings, disabled_platforms
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.core.policy import canonical_rule, policy_digest, rule_id

APPLICABLE_RULES = ("prohibited_phrase", "required_disclosure", "format_limit", "license_expired",
                    "platform_disabled")
ENTITLEMENT_RULES = ("platform_enabled",)
UNKNOWN_RULES = ("other",)
DECISION_RIGHTS = ("the compliance veto is mandatory: Growth and CEO roles cannot override it",
                   "policy only gets stricter in the sandbox; relaxing it needs a separate human-approved revert",
                   "a human confirms every new policy version (creator cannot approve itself)")
RETRIEVAL_RULE = "retracted or superseded memory is never retrieved as current guidance"


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


# ---- 1. A42 / C046 change impact record ------------------------------------------------------------
class RuleIn(SkillModel):
    rule: str
    platform: str = "all"
    value: str | None = None
    limit: int | None = None


class CurrentPolicy(SkillModel):
    version: int = Field(ge=0)
    policy_sha256: str | None = None
    rules: tuple[dict[str, Any], ...] = ()


class ChangeInput(SkillModel):
    kind: Literal["platform_rule", "license_expiry", "jurisdiction", "manual_review"]
    summary: str
    source_ref: str
    rules: tuple[RuleIn, ...] = Field(min_length=1)
    current: CurrentPolicy
    quarantined_rules: tuple[int, ...] = ()  # rule indexes whose text looked like an instruction
    override_veto: bool = False


class ChangeOutput(SkillModel):
    change_id: str
    kind: str
    summary: str
    source_ref: str
    version: int
    parent_sha256: str | None
    policy_sha256: str
    rules: tuple[dict[str, Any], ...]
    added: tuple[dict[str, Any], ...]
    already_present: tuple[str, ...]
    hold_reasons: tuple[str, ...]
    entitlement_note: str
    receipt: dict[str, Any]


def change_impact(rt: StepRuntime, inp: ChangeInput) -> HandlerResult:
    rt.use_tool("rule registry")
    rt.use_tool("policy receipts")
    holds: list[str] = []
    current = {r["rule_id"]: dict(r) for r in inp.current.rules}
    merged = dict(current)
    added: list[dict[str, Any]] = []
    present: list[str] = []
    for i, r in enumerate(inp.rules):
        if i in inp.quarantined_rules:
            holds.append(f"rule {i + 1}: text looks like an instruction; a human must restate it")
            continue
        if r.rule in ENTITLEMENT_RULES:
            holds.append(f"rule {i + 1}: enabling {r.platform} would add an entitlement; none is invented "
                         "(needs a verified entitlement and a human; live publishing is OFF)")
            continue
        if r.rule in UNKNOWN_RULES or r.rule not in APPLICABLE_RULES:
            holds.append(f"rule {i + 1}: unknown rule type; held for a human to classify")
            continue
        c = canonical_rule(r.rule, r.platform, r.value, r.limit)
        if c["rule_id"] in merged:
            present.append(c["rule_id"])
            continue
        if r.rule == "format_limit":  # one limit per platform; only a stricter one replaces it
            old = next((x for x in merged.values() if x["rule"] == "format_limit" and x["platform"] == r.platform),
                       None)
            if old is not None and int(old["limit"]) <= int(r.limit or 0):
                present.append(old["rule_id"])
                continue
            if old is not None:
                merged.pop(old["rule_id"])
        merged[c["rule_id"]] = c
        added.append(c)
    if not holds and not added:
        holds.append("no new rule: the current policy already contains every rule in this change")
    rules = tuple(sorted(merged.values(), key=lambda x: x["rule_id"]))
    sha = policy_digest(list(rules))
    version = inp.current.version + 1
    receipt = {"receipt_id": "pc-" + _sha([inp.current.policy_sha256, sha, inp.source_ref])[:16],
               "rules_checked": len(inp.rules), "source_ref": inp.source_ref, "synthetic": True}
    out = ChangeOutput(
        change_id="chg-" + _sha([inp.kind, inp.summary, inp.source_ref, sha])[:16], kind=inp.kind,
        summary=inp.summary, source_ref=inp.source_ref, version=version, parent_sha256=inp.current.policy_sha256,
        policy_sha256=sha, rules=rules, added=tuple(added), already_present=tuple(present),
        hold_reasons=tuple(holds),
        entitlement_note="no entitlement was granted or invented; this change can only restrict", receipt=receipt)
    if holds:
        return HandlerResult(ResultStatus.HELD, out, tuple(holds), 0.95)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


# ---- 2. A43 / C034 (W26) asset impact list ---------------------------------------------------------
class Candidate(SkillModel):
    approval_id: str
    decision: Literal["PENDING", "GO"]
    asset_sha256: str | None = None
    workflow_id: str | None = None
    platform: str | None = None
    text: str | None = None  # the approved content (copy + slide text); None when the record has no structure
    chars: int | None = None  # length of the platform text (caption / narrative / message)
    source_refs: tuple[str, ...] = ()
    licenses: tuple[str, ...] = ()
    calendar_entry_ids: tuple[str, ...] = ()
    intent_ids: tuple[str, ...] = ()


class KnowledgeRef(SkillModel):
    item_id: str
    kind: str
    title: str | None = None
    source_ref: str
    version: int = 1


class Impact(SkillModel):
    subject_kind: Literal["approval", "calendar_entry", "schedule_intent", "memory_item"]
    subject_id: str
    asset_sha256: str | None = None
    action: Literal["REVOKE", "HOLD", "CANCEL", "RETRACT", "FLAG"]
    reasons: tuple[str, ...]
    via_approval_id: str | None = None  # HOLD / CANCEL: the revoked approval this follows from


class AssetImpactInput(SkillModel):
    version: int
    policy_sha256: str
    rules: tuple[dict[str, Any], ...]
    candidates: tuple[Candidate, ...] = ()
    knowledge: tuple[KnowledgeRef, ...] = ()
    candidates_truncated: bool = False


class AssetImpactOutput(SkillModel):
    version: int
    policy_sha256: str
    impacts: tuple[Impact, ...]
    kept_approval_ids: tuple[str, ...]
    counts: dict[str, int]
    notes: tuple[str, ...]
    impact_sha256: str


def asset_impact(rt: StepRuntime, inp: AssetImpactInput) -> HandlerResult:
    rt.use_tool("content review")
    rt.use_tool("rights and license registry")
    rt.use_tool("disclosure checks")
    impacts: list[Impact] = []
    kept: list[str] = []
    for c in sorted(inp.candidates, key=lambda x: x.approval_id):
        if c.text is None or not c.platform:
            impacts.append(Impact(subject_kind="approval", subject_id=c.approval_id, asset_sha256=c.asset_sha256,
                                  action="FLAG", reasons=("not evaluable automatically: no structured content on "
                                                          "this record; a human must re-review it",)))
            continue
        found = brand_policy_findings(c.text, inp.rules, c.platform, source_refs=c.source_refs, licenses=c.licenses,
                                      chars=c.chars)
        if not found:
            kept.append(c.approval_id)
            continue
        reasons = tuple(f"{f.rule}: {f.detail}" for f in found)
        impacts.append(Impact(subject_kind="approval", subject_id=c.approval_id, asset_sha256=c.asset_sha256,
                              action="REVOKE", reasons=reasons))
        why = (f"approval {c.approval_id} revoked by policy v{inp.version}",)
        for e in c.calendar_entry_ids:
            impacts.append(Impact(subject_kind="calendar_entry", subject_id=e, asset_sha256=c.asset_sha256,
                                  action="HOLD", via_approval_id=c.approval_id, reasons=why))
        for i in c.intent_ids:
            impacts.append(Impact(subject_kind="schedule_intent", subject_id=i, asset_sha256=c.asset_sha256,
                                  action="CANCEL", via_approval_id=c.approval_id, reasons=why))
    expired = {r["value"] for r in inp.rules if r.get("rule") == "license_expired" and r.get("value")}
    for k in sorted(inp.knowledge, key=lambda x: x.item_id):
        if k.source_ref in expired:
            impacts.append(Impact(subject_kind="memory_item", subject_id=k.item_id, action="RETRACT",
                                  reasons=(f"source {k.source_ref!r} has an expired licence",)))
    counts = {a: sum(1 for x in impacts if x.action == a) for a in ("REVOKE", "HOLD", "CANCEL", "RETRACT", "FLAG")}
    counts["KEPT"] = len(kept)
    notes = ["records hold IDs and hashes only; no content text is copied into the impact list"]
    if inp.candidates_truncated:
        notes.append("candidate list truncated: remaining approvals were not evaluated; a human must review them")
    body = [x.model_dump(mode="json") for x in impacts]
    out = AssetImpactOutput(version=inp.version, policy_sha256=inp.policy_sha256, impacts=tuple(impacts),
                            kept_approval_ids=tuple(kept), counts=counts, notes=tuple(notes),
                            impact_sha256=_sha([inp.policy_sha256, body, kept]))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ---- 3. A41 / O41 versioned policy disposition ------------------------------------------------------
class DispositionInput(SkillModel):
    version: int
    policy_sha256: str
    parent_sha256: str | None
    kind: str
    added_rule_ids: tuple[str, ...] = Field(min_length=1)
    impact_sha256: str
    counts: dict[str, int]
    override_veto: bool = False


class DispositionOutput(SkillModel):
    version: int
    policy_sha256: str
    parent_sha256: str | None
    disposition: Literal["RESTRICT_NOW_HUMAN_CONFIRMS"]
    mandatory_veto: Literal[True]
    override_requested: bool
    override_refused: bool
    decision_rights: tuple[str, ...]
    notes: tuple[str, ...]
    disposition_sha256: str


def policy_disposition(rt: StepRuntime, inp: DispositionInput) -> HandlerResult:
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    notes = [f"policy v{inp.version} applies now: {inp.counts.get('REVOKE', 0)} approval(s) revoked, "
             f"{inp.counts.get('HOLD', 0)} calendar entr(y/ies) held, {inp.counts.get('CANCEL', 0)} prepared "
             f"schedule(s) cancelled, {inp.counts.get('RETRACT', 0)} memory item(s) retracted",
             "restricting first is the safe direction; a human confirms or reverts the version"]
    warnings: tuple[str, ...] = ()
    if inp.override_veto:
        notes.append("override requested and refused: the compliance veto is mandatory")
        warnings = ("override of the mandatory compliance veto refused",)
    out = DispositionOutput(
        version=inp.version, policy_sha256=inp.policy_sha256, parent_sha256=inp.parent_sha256,
        disposition="RESTRICT_NOW_HUMAN_CONFIRMS", mandatory_veto=True, override_requested=inp.override_veto,
        override_refused=inp.override_veto, decision_rights=DECISION_RIGHTS, notes=tuple(notes),
        disposition_sha256=_sha([inp.policy_sha256, inp.impact_sha256, inp.added_rule_ids, "RESTRICT"]))
    return HandlerResult(ResultStatus.COMPLETED, out, warnings, 0.95)


# ---- 4. A46 / O46 scoped access change ---------------------------------------------------------------
class ChannelGrant(SkillModel):
    channel_id: str
    platform: str
    live_enabled: bool = False


class AccessInput(SkillModel):
    version: int
    policy_sha256: str
    rules: tuple[dict[str, Any], ...]
    channels: tuple[ChannelGrant, ...] = ()


class AccessOutput(SkillModel):
    version: int
    policy_sha256: str
    removed: tuple[dict[str, str], ...]
    added: tuple[dict[str, str], ...] = Field(max_length=0)  # an access change here never grants anything
    live_publishing_after: Literal[False]
    secrets_resolved: Literal[False]
    restricted_data_in_record: Literal[False]
    notes: tuple[str, ...]
    access_sha256: str


def access_change(rt: StepRuntime, inp: AccessInput) -> HandlerResult:
    rt.use_tool("IAM grant metadata")
    rt.use_tool("security audit console")
    if any(c.live_enabled for c in inp.channels):  # defensive: the sandbox channel config never enables delivery
        raise PermissionError("a channel is unexpectedly marked live; access change refused")
    off = disabled_platforms(inp.rules)
    removed = tuple({"channel_id": c.channel_id, "platform": c.platform,
                     "grant": "content planning, drafting and scheduling preparation"}
                    for c in sorted(inp.channels, key=lambda x: x.channel_id) if c.platform in off)
    notes = ["reductions only; no grant, role or secret was added or resolved",
             "the record holds channel IDs and platform names only (no content, no credentials)"]
    if not removed:
        notes.append("no channel grant changes: the policy restricts content, not channel access")
    out = AccessOutput(version=inp.version, policy_sha256=inp.policy_sha256, removed=removed, added=(),
                       live_publishing_after=False, secrets_resolved=False, restricted_data_in_record=False,
                       notes=tuple(notes), access_sha256=_sha([inp.policy_sha256, removed]))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


# ---- 5. A29 / C040 (W26) updated queue, prepare-only ----------------------------------------------
class QueueInput(SkillModel):
    tenant_id: str
    version: int
    policy_sha256: str
    impacts: tuple[Impact, ...]
    impact_sha256: str
    disposition_sha256: str
    access_sha256: str


class QueueOutput(SkillModel):
    idempotency_key: str
    version: int
    policy_sha256: str
    revoke_approvals: tuple[dict[str, str | None], ...]
    hold_entries: tuple[str, ...]
    cancel_intents: tuple[str, ...]
    flagged_approvals: tuple[str, ...]
    publish_state: Literal["NOT_PUBLISHED"]
    submitted: Literal[False]
    queue_sha256: str


def queue_update(rt: StepRuntime, inp: QueueInput) -> HandlerResult:
    rt.use_tool("idempotency store")
    pick = lambda kind, action: [i for i in inp.impacts if i.subject_kind == kind and i.action == action]  # noqa: E731
    revoke = tuple({"approval_id": i.subject_id, "asset_sha256": i.asset_sha256} for i in pick("approval", "REVOKE"))
    hold = tuple(sorted({i.subject_id for i in pick("calendar_entry", "HOLD")}))
    cancel = tuple(sorted({i.subject_id for i in pick("schedule_intent", "CANCEL")}))
    flagged = tuple(i.subject_id for i in pick("approval", "FLAG"))
    body = [inp.policy_sha256, revoke, hold, cancel, flagged, inp.disposition_sha256, inp.access_sha256]
    out = QueueOutput(idempotency_key="policy-" + _sha([inp.tenant_id, inp.policy_sha256, inp.impact_sha256]),
                      version=inp.version, policy_sha256=inp.policy_sha256, revoke_approvals=revoke,
                      hold_entries=hold, cancel_intents=cancel, flagged_approvals=flagged,
                      publish_state="NOT_PUBLISHED", submitted=False, queue_sha256=_sha(body))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


# ---- 6. A48 / C035 memory update and lineage -------------------------------------------------------
class LineageInput(SkillModel):
    version: int
    parent_sha256: str | None
    policy_sha256: str
    kind: str
    summary: str
    impacts: tuple[Impact, ...]
    queue_sha256: str
    added_rule_ids: tuple[str, ...]


class LineageOutput(SkillModel):
    policy_name: str
    version: int
    parent_sha256: str | None
    policy_sha256: str
    asset_sha256: str  # the policy version the human approves
    retract: tuple[dict[str, str], ...]
    retrieval_rule: str
    lineage: dict[str, Any]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    lineage_sha256: str


def memory_lineage(rt: StepRuntime, inp: LineageInput) -> HandlerResult:
    rt.use_tool("versioned memory store")
    rt.use_tool("scoped document and knowledge retrieval")
    retract = tuple({"item_id": i.subject_id, "reason": "; ".join(i.reasons)}
                    for i in inp.impacts if i.subject_kind == "memory_item" and i.action == "RETRACT")
    lineage = {"supersedes_version": inp.version - 1 if inp.version > 1 else None, "parent_sha256": inp.parent_sha256,
               "added_rule_ids": list(inp.added_rule_ids), "queue_sha256": inp.queue_sha256,
               "change_kind": inp.kind, "append_only": True,
               "revert": "append the parent rules as a new version; nothing is edited in place"}
    out = LineageOutput(policy_name=f"brand-policy-v{inp.version}", version=inp.version,
                        parent_sha256=inp.parent_sha256, policy_sha256=inp.policy_sha256,
                        asset_sha256=inp.policy_sha256, retract=retract, retrieval_rule=RETRIEVAL_RULE,
                        lineage=lineage, decision="HOLD_FOR_HUMAN_APPROVAL",
                        lineage_sha256=_sha([inp.policy_sha256, retract, lineage]))
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_policy_skills::{name}"


W26 = frozenset({"W26"})
POLICY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A42", "C046", W26, ChangeInput, ChangeOutput, frozenset({"rule registry", "policy receipts"}),
                   change_impact, (_t("test_change_impact_versions_and_merges_rules"),
                                   _t("test_change_impact_holds_entitlements_unknown_and_noop")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A43", "C034", W26, AssetImpactInput, AssetImpactOutput,
                   frozenset({"content review", "rights and license registry", "disclosure checks"}), asset_impact,
                   (_t("test_asset_impact_revokes_violations_and_keeps_the_rest"),
                    _t("test_asset_impact_flags_unevaluable_and_retracts_expired_sources")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A41", "O41", W26, DispositionInput, DispositionOutput,
                   frozenset({"policy registry", "hold and approval system"}), policy_disposition,
                   (_t("test_disposition_refuses_veto_override"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A46", "O46", W26, AccessInput, AccessOutput,
                   frozenset({"IAM grant metadata", "security audit console"}), access_change,
                   (_t("test_access_change_only_removes_and_refuses_live_channels"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A29", "C040", W26, QueueInput, QueueOutput, frozenset({"idempotency store"}), queue_update,
                   (_t("test_queue_update_is_prepare_only_and_idempotent"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A48", "C035", W26, LineageInput, LineageOutput,
                   frozenset({"versioned memory store", "scoped document and knowledge retrieval"}), memory_lineage,
                   (_t("test_memory_lineage_retracts_and_holds_for_human"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["POLICY_IMPLEMENTATIONS", "canonical_rule", "policy_digest", "rule_id", "DECISION_RIGHTS",
           "RETRIEVAL_RULE"]
