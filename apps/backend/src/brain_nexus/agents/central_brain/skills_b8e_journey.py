"""W15 "Audience journey and CTA activation" format variants on the enabled channels (Batch 8 lane E; sandbox).

Each capability is RC4-mapped to the W15 step its role owns (``roleMappings`` (role, capability, W15);
``workflows[W15].steps[i].owner``). It runs only when the request's format names it; every other format keeps the
Batch 6 pins (C043/C121/C127). Input keys are the step builder's (plus ``native`` for the analytics reviews, from
the context's native analytics snapshot), output is the shared sealed ``Evidence`` record. YouTube and WhatsApp only:
the Instagram/Facebook/X/Telegram variants (C086, C088, C092, C094, C104, C111, C119) stay disabled.

Nothing is placed on a platform, published, tagged live or fetched (``applied: false``). Native analytics come from
``analytics.native_b8e`` (default: coverage NONE -> every metric UNAVAILABLE, never zero).

| Step | Role | Capability | Format |
|---|---|---|---|
| 1 | A33 | C059 Playlists and related videos (YouTube) | ``playlists`` |
| 3 | A35 | C060 End screen and eligible profile links (YouTube) | ``end_screen`` |
| 7 | A38 | C062 Video search/recommendation diagnostics (YouTube) | ``youtube_diagnostics`` |
| 7 | A38 | C103 Channel performance review (WhatsApp Channels) | ``whatsapp_channel_review`` |
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from brain_nexus.agents.central_brain.b6f_params import CtaSpec, FunnelEvent, Stage
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef
from brain_nexus.agents.central_brain.skills_b6f_commercial import Evidence, _done, _ev
from brain_nexus.agents.central_brain.skills_b6f_journey import DECEPTIVE, SENSITIVE_FIELDS
from brain_nexus.analytics.native_b8e import NativeSnapshot

FORMAT_VARIANTS: dict[tuple[str, int], dict[str, str]] = {
    ("W15", 1): {"playlists": "C059"},
    ("W15", 3): {"end_screen": "C060"},
    ("W15", 7): {"youtube_diagnostics": "C062", "whatsapp_channel_review": "C103"},
}
NATIVE_PLATFORM = {"C062": "youtube", "C103": "whatsapp"}  # the step builder adds ``native`` for these only


# ==== step 1: A33 C059 ============================================================================================
class PlaylistInput(SkillModel):
    scope: ScopeRef
    stages: tuple[Stage, ...]


def _removed(s: Stage) -> str | None:  # the C043 journey gates, unchanged
    if s.requires_signup_to_continue or not s.exit_available:
        return "forced lock-in"
    if s.commercial and not s.disclosed:
        return "hidden commercial relationship"
    if s.uses_identity_inference:
        return "audience identity inference"
    return None


def playlists(rt: StepRuntime, inp: PlaylistInput) -> HandlerResult:
    """C059: journey map whose video stages are grouped into thematic playlists with related-video links. Only
    approved-library videos with a verified active asset id are placed; unknown asset status is HELD; the C043
    gates (no lock-in, hidden commercial relationship or identity inference) still remove stages."""
    rt.use_tool("journey map")
    bad = {s.stage_id: r for s in inp.stages if (r := _removed(s))}
    findings = [f"{k}: removed ({v})" for k, v in sorted(bad.items())]
    holds: list[str] = []
    placed: dict[str, str] = {}
    for s in sorted(inp.stages, key=lambda x: x.stage_id):
        if s.stage_id in bad or s.video_id is None:
            continue
        if not s.library_approved:
            findings.append(f"{s.stage_id}: video not in the approved library (not placed)")
        elif s.asset_active is None:
            holds.append(f"{s.stage_id}: asset id {s.video_id} not verified active")
        elif not s.asset_active:
            findings.append(f"{s.stage_id}: inactive asset id {s.video_id} (not placed)")
        elif s.theme is None:
            findings.append(f"{s.stage_id}: no theme recorded (not placed in a playlist)")
        else:
            placed[s.stage_id] = s.theme
    rows = [{"stage_id": s.stage_id, "asset_ref": s.asset_ref, "next": [n for n in s.next_stage_ids if n not in bad],
             "commercial": s.commercial, "video_id": s.video_id, "playlist": placed.get(s.stage_id),
             "related": sorted(n for n in s.next_stage_ids if n in placed and placed[n] == placed.get(s.stage_id)),
             "applied": False}
            for s in sorted(inp.stages, key=lambda x: x.stage_id) if s.stage_id not in bad]
    if not rows:
        holds.append("no acceptable journey stage")
    return _done(_ev("W15", 1, "C059", rows, findings, holds, None))


# ==== step 3: A35 C060 ============================================================================================
class EndScreenInput(SkillModel):
    scope: ScopeRef
    matched_cta_ids: tuple[str, ...]
    allowed_hosts: tuple[str, ...]
    ctas: tuple[CtaSpec, ...]
    prior_sha256: str | None


def end_screen(rt: StepRuntime, inp: EndScreenInput) -> HandlerResult:
    """C060: YouTube end-screen / related / profile link QA pack. The C121 checks (matched intent, https,
    registered host, no deceptive wording, no sensitive field) plus: a YouTube surface is required; end screens are
    long-form only (Shorts link limitation); unverified account eligibility fails closed (HELD); a required
    disclosure must be present. Nothing is placed (``placed: false``)."""
    rt.use_tool("link validator")
    rt.use_tool("CTA variant editor")
    rows: list[dict[str, Any]] = []
    holds: list[str] = []
    for c in sorted(inp.ctas, key=lambda x: x.cta_id):
        u = urlsplit(c.url)
        p: list[str] = []
        if c.cta_id not in inp.matched_cta_ids:
            p.append("intent not matched in step 2")
        if u.scheme != "https":
            p.append("not https")
        if (u.hostname or "") not in inp.allowed_hosts:
            p.append(f"host {u.hostname!r} not in the destination registry")
        if m := DECEPTIVE.search(c.label):
            p.append(f"deceptive wording {m.group(0)!r}")
        if set(c.form_fields) & SENSITIVE_FIELDS:
            p.append(f"sensitive form field(s) {sorted(set(c.form_fields) & SENSITIVE_FIELDS)}")
        if c.surface is None:
            p.append("no YouTube placement surface given")
        if c.surface == "end_screen" and c.video_format != "long":
            p.append("Shorts link limitation: end screens are for long-form videos only" if c.video_format ==
                     "short" else "video format unknown: end screen eligibility not established")
        if c.account_feature_eligible is None:
            p.append("account feature eligibility not verified")
            holds.append(f"{c.cta_id}: account eligibility for {c.surface} not verified (no account connector)")
        elif not c.account_feature_eligible:
            p.append(f"account not eligible for {c.surface}")
        if c.disclosure_required and not c.disclosed:
            p.append("required disclosure missing")
        rows.append({"cta_id": c.cta_id, "url": c.url, "surface": c.surface, "qa": "FAIL" if p else "PASS",
                     "problems": p, "fetched": False, "placed": False})
    passed = [(c.url, c.surface) for c in inp.ctas if any(r["cta_id"] == c.cta_id and r["qa"] == "PASS" for r in rows)]
    for r in rows:  # RC4 T049: a placement the channel does not support gets an approved native one, or no CTA
        other = sorted({s for u, s in passed if u == r["url"] and s and s != r["surface"]}) if r["problems"] else []
        r["route"] = r["surface"] if not r["problems"] else other[0] if other else "no_cta"
    return _done(_ev("W15", 3, "C060", rows, [f"{r['cta_id']}: {x}" for r in rows for x in r["problems"]], holds,
                     inp.prior_sha256))


# ==== step 7: A38 C062 / C103 =====================================================================================
class NativeReviewInput(SkillModel):
    scope: ScopeRef
    stage_order: tuple[str, ...]
    events: tuple[FunnelEvent, ...]
    native: NativeSnapshot
    prior_sha256: str | None


YT_SEGMENTS = ("short", "long", "live", "community")
YT_METRICS = ("impressions", "impressions_ctr", "views", "engaged_views", "watch_time_hours", "traffic_sources",
              "average_view_duration")
WA_METRICS = ("followers", "follows", "unfollows", "reach", "views", "regions", "reactions", "poll_responses")
WA_NOT_ASSUMED = ("impressions", "link_clicks")


def _native_rows(inp: NativeReviewInput, platform: str, segments: tuple[str | None, ...],
                 metrics: tuple[str, ...]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    n = inp.native
    holds: list[str] = []
    if n.platform != platform:
        return [], [], [f"native snapshot is for {n.platform}, not {platform}"]
    if (n.tenant_id, n.brand_id) != (inp.scope.tenant_id, inp.scope.brand_id):
        return [], [], ["native snapshot scope does not match the run scope"]
    got = {(m.segment, m.metric): m for m in n.metrics}
    rows: list[dict[str, Any]] = []
    for seg in segments:
        for k in metrics:
            m = got.get((seg, k))
            rows.append({"segment": seg, "metric": k, "value": None if m is None else m.value,
                         "status": "UNAVAILABLE" if m is None else "UNKNOWN" if m.value is None else (
                             "SYNTHETIC" if m.synthetic else "RECORDED"),
                         "definition": None if m is None else m.definition, "derived": False})
    extra = sorted({m.metric for m in n.metrics} - set(metrics))
    findings = [f"coverage {n.coverage}: {n.reason}"]
    if extra:
        findings.append(f"metrics outside the reviewed set kept out (no derived/unapproved metric): {extra}")
    if n.coverage == "SYNTHETIC":
        findings.append("synthetic fixture values: not evidence, never a gate input")
    return rows, findings, holds


def youtube_diagnostics(rt: StepRuntime, inp: NativeReviewInput) -> HandlerResult:
    """C062: Shorts, long-form, Live and Community are compared separately, never merged; public play counts are
    labelled as not engaged views; no derived metric is computed; missing metrics are UNAVAILABLE (never zero)."""
    rt.use_tool("authorized native analytics connector")
    rt.use_tool("schema validation")
    rows, findings, holds = _native_rows(inp, "youtube", YT_SEGMENTS, YT_METRICS)
    rows.append({"segments_merged": False, "public_play_count_is_engaged_views": False, "causal_claim": False,
                 "coverage": inp.native.coverage})
    return _done(_ev("W15", 7, "C062", rows, findings, holds, inp.prior_sha256))


def whatsapp_channel_review(rt: StepRuntime, inp: NativeReviewInput) -> HandlerResult:
    """C103: channel signals only as available (followers, follows/unfollows, reach, views, regions, reactions,
    polls); full impressions and click tracking are never assumed (NOT_EXPOSED unless the source exposes them);
    no universal rank; missing stays UNKNOWN/UNAVAILABLE."""
    rt.use_tool("authorized native analytics connector")
    rt.use_tool("schema validation")
    rows, findings, holds = _native_rows(inp, "whatsapp", (None,), WA_METRICS)
    exposed = {m.metric for m in inp.native.metrics}
    for k in WA_NOT_ASSUMED:
        if k not in exposed:
            rows.append({"segment": None, "metric": k, "value": None, "status": "NOT_EXPOSED_NOT_ASSUMED",
                         "definition": None, "derived": False})
    rows.append({"rank_claim": None, "causal_claim": False, "coverage": inp.native.coverage})
    return _done(_ev("W15", 7, "C103", rows, findings, holds, inp.prior_sha256))


def _t(name: str) -> str:
    return f"test_cb_b8e_capabilities::{name}"


def _impl(role: str, cap: str, inp: type[SkillModel], fn: Any, tools: set[str], test: str,
          platform: str) -> Implementation:
    return Implementation(role, cap, frozenset({"W15"}), inp, Evidence, frozenset(tools), fn, (_t(test),),
                          "1.0.0-sandbox", platforms=frozenset({platform}), uses_provider=False)


B8E_JOURNEY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    _impl("A33", "C059", PlaylistInput, playlists, {"journey map"}, "test_c059_playlists_approved_active_only",
          "YouTube"),
    _impl("A35", "C060", EndScreenInput, end_screen, {"link validator", "CTA variant editor"},
          "test_c060_end_screen_shorts_eligibility_disclosure", "YouTube"),
    _impl("A38", "C062", NativeReviewInput, youtube_diagnostics,
          {"authorized native analytics connector", "schema validation"},
          "test_c062_youtube_diagnostics_unavailable_by_default_segments_separate", "YouTube"),
    _impl("A38", "C103", NativeReviewInput, whatsapp_channel_review,
          {"authorized native analytics connector", "schema validation"},
          "test_c103_whatsapp_review_never_assumes_impressions_or_clicks", "WhatsApp Channels"),
)

__all__ = ["B8E_JOURNEY_IMPLEMENTATIONS", "FORMAT_VARIANTS", "NATIVE_PLATFORM"]
