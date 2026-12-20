"""W15 step 1 format variant ``whatsapp_invite``: A33 C101 Cross-platform invite and sharing (Batch 9 lane 2; sandbox).

RC4 ``capabilities[C101]`` (WhatsApp Channels, owner A33; ``roleMappings`` (A33, C101, W15); W15 step 1 owner A33):
inputs "Approved native post and WhatsApp destination"; execution "Offer useful daily digest or update promise;
verified link on permitted origin surface"; validation "No forced join, unsolicited DMs or fabricated benefit";
metric "Permitted tagged arrivals; followers aggregate. If unsupported or permission absent, mark unavailable; never
fabricate a zero". Technology: "Approved platform links", local "Link checker and UTM", fallback "Manual publish".

Fail-closed preparation only. Nothing is sent, posted, messaged, fetched, tagged or published (``sent: false``,
``posted: false``, ``applied: false``):

* the **post approval** is verified only from the ``approvals`` table in the requester's tenant/brand scope (resolved
  by deterministic code, never a caller claim): decision GO, named human approver who is not the requester, real
  (non-synthetic, ``PRIVATE_ACTUAL``), unexpired, bound to the exact post hash; anything else HOLDS;
* the **destination** must be an https ``whatsapp.com/channel/...`` link with an ACTIVE (approved, current,
  non-synthetic) destination registry entry; otherwise HOLD (unknown) or refusal (not a channel link);
* the **origin surface** must be an enabled platform (YouTube, WhatsApp Channels) with an ACTIVE link-rule entry that
  allows links; Instagram/Facebook/X/Telegram are refused (disabled platforms);
* refused: forced join (content gated behind joining), direct messages (unsolicited DMs), any incentive beyond the
  channel's content promise (fabricated benefit), deceptive or prohibited financial wording in the promise;
* UTM tagging is not applied here (W15 step 5 decides tags only under an ACTIVE consent entry); arrivals and followers
  are ``UNAVAILABLE`` (no native analytics source), never zero.

The step output keeps the C043 journey-map rows (same gates), so W15 steps 2-7 run unchanged; each stage an invite
targets carries the invite decision (with its metrics, UNAVAILABLE).
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from brain_nexus.agents.central_brain.b6f_params import Stage
from brain_nexus.agents.central_brain.claims_b8b import prohibited_kind
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef
from brain_nexus.agents.central_brain.skills_b6f_commercial import Evidence, _done, _ev
from brain_nexus.agents.central_brain.skills_b6f_journey import DECEPTIVE

FORMAT_VARIANTS: dict[tuple[str, int], dict[str, str]] = {("W15", 1): {"whatsapp_invite": "C101"}}
ENABLED_ORIGINS = frozenset({"youtube", "whatsapp"})  # planning scope (config.settings.PlatformPolicy)
DISABLED_ORIGINS = frozenset({"instagram", "facebook", "x", "telegram"})
CHANNEL_HOSTS = frozenset({"whatsapp.com", "www.whatsapp.com"})
FORCED_JOIN = re.compile(r"\b(join (now )?to (unlock|access|continue|read|see)|must join|only (for|in) (channel )?"
                         r"members|members[- ]only)\b", re.IGNORECASE)
DM = re.compile(r"\b(dm|direct message|message (you|them|everyone)|whatsapp (you|them)|we will text)\b", re.IGNORECASE)
PROMISE_WORDS = {"daily_digest": re.compile(r"\b(daily|every day|each day|every morning|every evening)\b", re.I),
                 "update": re.compile(r"\b(update|updates|alert|alerts|new post|new posts)\b", re.I)}


METRICS = ("permitted_tagged_arrivals", "followers_aggregate")
UNAVAILABLE_REASON = "no authorized native analytics source; never a fabricated zero"


class Invite(SkillModel):
    invite_id: str
    stage_id: str
    post_approval_id: str
    post_sha256: str
    destination_url: str
    origin_platform: str
    origin_surface: str
    promise: str
    promise_kind: str
    delivery: str = "origin_post"
    requires_join_to_access: bool = False
    incentive: str | None = None


class PostApproval(SkillModel):
    verified: bool
    reason: str


class LinkRule(SkillModel):
    entry_id: str
    links_allowed: bool


class InviteInput(SkillModel):
    scope: ScopeRef
    stages: tuple[Stage, ...]
    invites: tuple[Invite, ...]
    post_approvals: dict[str, PostApproval]  # approval id -> deterministic lookup result (requester's scope)
    active_destinations: dict[str, str]  # url -> ACTIVE destination registry entry id
    link_rules: dict[str, LinkRule]  # origin platform -> ACTIVE link-rule entry
    registry_available: bool


def _stage_gate(s: Stage) -> str | None:  # the C043 journey gates, unchanged
    if s.requires_signup_to_continue or not s.exit_available:
        return "forced lock-in"
    if s.commercial and not s.disclosed:
        return "hidden commercial relationship"
    if s.uses_identity_inference:
        return "audience identity inference"
    return None


def _assess(inv: Invite, inp: InviteInput, stage_ids: set[str]) -> tuple[list[str], list[str]]:
    refused: list[str] = []
    held: list[str] = []
    origin = inv.origin_platform.strip().lower()
    if inv.stage_id not in stage_ids:
        refused.append(f"stage {inv.stage_id!r} is not an acceptable journey stage")
    if origin in DISABLED_ORIGINS:
        refused.append(f"origin platform {origin!r} is disabled (no connector, no activation)")
    elif origin not in ENABLED_ORIGINS:
        refused.append(f"origin platform {origin!r} is not in the planning scope")
    u = urlsplit(inv.destination_url)
    if u.scheme != "https" or (u.hostname or "").lower() not in CHANNEL_HOSTS or not u.path.startswith("/channel/") \
            or u.username or u.password or u.port:
        refused.append("destination is not an https whatsapp.com/channel/ link")
    elif not inp.registry_available:
        held.append("destination registry unavailable: destination not verified")
    elif inv.destination_url not in inp.active_destinations:
        held.append("destination has no ACTIVE destination registry entry")
    ap = inp.post_approvals.get(inv.post_approval_id)
    if ap is None or not ap.verified:
        held.append(f"post approval not verified ({ap.reason if ap else 'not looked up'})")
    if origin in ENABLED_ORIGINS:
        lr = inp.link_rules.get(origin)
        if lr is None:
            held.append(f"link rules for {origin} unknown (no ACTIVE link-rule entry)")
        elif not lr.links_allowed:
            refused.append(f"links are not allowed on {origin} (link-rule entry {lr.entry_id})")
    if inv.delivery != "origin_post" or DM.search(inv.promise):
        refused.append("unsolicited direct messages are not permitted (invite only on the origin post)")
    if inv.requires_join_to_access or FORCED_JOIN.search(inv.promise):
        refused.append("forced join: content must stay available without joining")
    if inv.incentive:
        refused.append("benefit beyond the channel's content promise (fabricated-benefit risk)")
    if m := DECEPTIVE.search(inv.promise):
        refused.append(f"deceptive wording {m.group(0)!r}")
    if pk := prohibited_kind(inv.promise, True):
        refused.append(f"prohibited financial wording in the promise ({pk})")
    rx = PROMISE_WORDS.get(inv.promise_kind)
    if rx is None:
        refused.append(f"promise kind {inv.promise_kind!r} is not a daily digest or update promise")
    elif not rx.search(inv.promise):
        refused.append(f"promise text does not state the declared {inv.promise_kind} benefit")
    return refused, held


def whatsapp_invite(rt: StepRuntime, inp: InviteInput) -> HandlerResult:
    """C101: invite to a WhatsApp channel from a permitted origin post. Prepared for human review only."""
    rt.use_tool("journey map")
    bad = {s.stage_id: r for s in inp.stages if (r := _stage_gate(s))}
    findings = [f"{k}: removed ({v})" for k, v in sorted(bad.items())]
    holds: list[str] = []
    ok_ids = {s.stage_id for s in inp.stages if s.stage_id not in bad}
    decisions: dict[str, list[dict[str, Any]]] = {}
    for inv in sorted(inp.invites, key=lambda x: x.invite_id):
        refused, held = _assess(inv, inp, ok_ids)
        findings += [f"{inv.invite_id}: {x}" for x in refused]
        holds += [f"{inv.invite_id}: {x}" for x in held]
        decisions.setdefault(inv.stage_id, []).append({
            "invite_id": inv.invite_id, "decision": "REFUSED" if refused else "HELD" if held
            else "READY_FOR_HUMAN_REVIEW", "refused": refused, "held": held,
            "destination_url": inv.destination_url, "destination_entry": inp.active_destinations.get(
                inv.destination_url), "origin_platform": inv.origin_platform.strip().lower(),
            "origin_surface": inv.origin_surface, "promise_kind": inv.promise_kind,
            "link_check": "syntax + ACTIVE registry entry only; nothing fetched",
            "utm": "NOT_APPLIED (W15 step 5 decides tags under an ACTIVE consent entry)",
            "metrics": {k: {"value": None, "status": "UNAVAILABLE", "reason": UNAVAILABLE_REASON} for k in METRICS},
            "sent": False, "posted": False, "applied": False})
    if not inp.invites:
        holds.append("no invite requested")
    rows: list[dict[str, Any]] = [
        {"stage_id": s.stage_id, "asset_ref": s.asset_ref, "next": [n for n in s.next_stage_ids if n not in bad],
         "commercial": s.commercial, "invites": decisions.get(s.stage_id, [])}
        for s in sorted(inp.stages, key=lambda x: x.stage_id) if s.stage_id not in bad]
    if not rows:
        holds.append("no acceptable journey stage")
    return _done(_ev("W15", 1, "C101", rows, findings, holds, None))


B9B_JOURNEY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A33", "C101", frozenset({"W15"}), InviteInput, Evidence, frozenset({"journey map"}),
                   whatsapp_invite,
                   ("test_b9b_capabilities::test_c101_ready_only_with_verified_approval_and_active_registry",
                    "test_b9b_capabilities::test_c101_refuses_forced_join_dm_incentive_and_disabled_origins",
                    "test_b9b_capabilities::test_c101_holds_fail_closed_by_default"),
                   "1.0.0-sandbox", platforms=frozenset({"WhatsApp Channels"}), uses_provider=False),
)

__all__ = ["B9B_JOURNEY_IMPLEMENTATIONS", "FORMAT_VARIANTS", "InviteInput", "whatsapp_invite"]
