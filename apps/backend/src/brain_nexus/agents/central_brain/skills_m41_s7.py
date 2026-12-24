"""Mission 41 S7: the remaining RC4 A28 / A38 placements as format variants (sandbox, pre-T00).

Each (role, capability, workflow) triple is an RC4 roleMapping of the step's owner (frozen RC4 tree, read only) and
the pair was already implemented for other workflows; S7 adds workflows only (no new pair, execution policy
unchanged). A variant runs only for its request format (``m41_s7_formats``):

| Workflow step | Default | Variant (format) | Adds |
|---|---|---|---|
| W09 / W08 6 YouTube package (A28) | C027 | C036 ``short_video_platform_adaptation`` / ``long_video_...`` | render, duration, captions and text-limit fit to the profile; CTA route; unavailable options labelled |
| W10 5 ready package (A28) | C036 | C027 ``carousel_keyword_metadata`` / ``static_post_keyword_metadata`` | relevant descriptors; field availability respected |
| W12 3 native payload (A28) | C036 | C027 ``message_keyword_metadata`` | relevant descriptors; WhatsApp does not use hashtags |
| W11 6 distribution plan (A28) | C036 | C027 ``article_keyword_metadata`` | per-excerpt descriptors (plan hash recomputed) |
| W13 6 follow-up evaluation (A38) | C079 | C048 ``followup_metric_definitions`` | metric definitions, CTR with its denominator, integrity holds |
| W17 3 funnel records (A38) | C127 | C048 ``funnel_metric_definitions`` | stage definitions, denominators, refresh, permissions |
| W16 3 metric facts (A38) | C048 | C127 ``first_party_interaction_facts`` | first-party interaction scope; held without first-party facts |
| W18 1 diagnosed signal (A38) | C048 | C127 ``first_party_interaction_signal`` | first-party sample / freshness audit; refused without first-party facts |
| W04 3 coverage update (A38) | C048 | C062 ``youtube_search_diagnostics`` / C103 ``whatsapp_channel_performance`` | unavailable diagnostic measures listed, integrity holds |

Every variant is a *superset* of its step's default: it runs the default handler first (same checks, same holds) and
only adds checks, rows, descriptors, definitions, audit reasons or holds, so it can never pass what the default
refuses. Output: the default's model where a later step takes it typed (W04, W11, W13, W16, W17, W18) or a subclass
where later builders read named fields (W08, W09, W10, W12); every hash a later step binds is recomputed over the
variant's own content (W04 coverage, W11 plan, sealed analytics / evidence records). The approved payload text is
never changed. Facts come from the run only (step inputs, the run's earlier step outputs and context: render manifest,
captions, keywords, as-of). Unknown facts are reported as unknown, never assumed. Nothing is uploaded, tagged, tracked,
fetched or published; ``uses_provider=False``. Sandbox rules (limits, minimum samples, field availability) are
configuration, not statements about any platform's current features.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.m41_s7_formats import S7Variant
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import (
    FIRST_PARTY_PLATFORM,
    METRIC_CATALOG,
    Excluded,
    FactInput,
    MetricFacts,
    metric_facts,
    seal,
)
from brain_nexus.agents.central_brain.skills_article import DistributionInput, DistributionOutput, distribution_plan
from brain_nexus.agents.central_brain.skills_article import _sha as _article_sha
from brain_nexus.agents.central_brain.skills_attribution import FRESHNESS_DAYS, FunnelInput, FunnelRecords, funnel_records
from brain_nexus.agents.central_brain.skills_b6f_commercial import Evidence, _done, _ev
from brain_nexus.agents.central_brain.skills_b6f_journey import FollowUpInput, search_console_followup
from brain_nexus.agents.central_brain.skills_b8e_journey import WA_METRICS, WA_NOT_ASSUMED, YT_SEGMENTS
from brain_nexus.agents.central_brain.skills_creative import PackageInput, PackageOutput, ready_package
from brain_nexus.agents.central_brain.skills_evidence import (
    CoverageInput,
    CoverageOutput,
    CoverageRow,
    coverage_update,
    definitions,
)
from brain_nexus.agents.central_brain.skills_evidence import _sha as _evidence_sha
from brain_nexus.agents.central_brain.skills_optimization import DiagnosedSignal, SignalInput, diagnosed_signal
from brain_nexus.agents.central_brain.skills_video import (
    HASHTAG_MAX,
    TITLE_MAX,
    MetadataInput,
    MetadataOutput,
    youtube_metadata,
)

VERSION = "1.0.0-sandbox+m41s7"
SANDBOX_NOTE = "sandbox configuration; verify against the platform's current published rules before any real use"


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (AttributeError, ValueError):
        return None


def _age_days(end_at: str | None, as_of: str | None) -> float | None:
    a, b = _parse(end_at or ""), _parse(as_of or "")
    return round((b - a).total_seconds() / 86400, 2) if a is not None and b is not None else None


# ==== shared: relevant descriptors (A28 C027) =======================================================================
MAX_DESCRIPTORS = 5  # sandbox configuration: "avoid excessive tags"
STOPWORDS = frozenset((
    "a an and are as at be by can do does for from has have how in into is it its of on or our that the their this "
    "these those to was were what when where which who why will with you your about basic basics explained explainer "
    "guide intro introduction learn learning new resource simple").split())
SPAM_DESCRIPTORS = frozenset({"viral", "trending", "fyp", "foryou", "follow", "followme", "like", "likes", "subscribe",
                              "share", "giveaway", "win", "free", "money", "profit", "rich", "guaranteed"})
_WORD = re.compile(r"[a-z0-9]+(?:['-][a-z0-9]+)*")
_HASHTAG = re.compile(r"(?<![\w&])#[A-Za-z0-9_]+")


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def topic_words(text: str) -> list[str]:
    """Significant single words of a topic or title (query intent), in order, without repeats."""
    out: list[str] = []
    for w in _WORD.findall((text or "").lower()):
        if len(w) >= 4 and w not in STOPWORDS and not w.isdigit() and w not in out:
            out.append(w)
    return out


def select_descriptors(candidates: Iterable[str], copy: str,
                       limit: int = MAX_DESCRIPTORS) -> tuple[list[str], list[dict[str, str]]]:
    """Deterministic descriptor selection: a candidate is kept only if every descriptive word of it appears in the copy
    (relevant), it is not generic engagement bait (no spam), it does not repeat a kept descriptor, and at most ``limit``
    are kept (not excessive). Nothing is invented: candidates come from the request's keywords and topic only."""
    in_copy = {_stem(w) for w in _WORD.findall((copy or "").lower())}
    kept: list[str] = []
    seen: set[str] = set()
    report: list[dict[str, str]] = []
    for raw in candidates:
        d = " ".join(_WORD.findall((raw or "").lower()))
        if not d or any(r["candidate"] == d for r in report):
            continue
        words = [w for w in d.split() if w not in STOPWORDS]
        stems = {_stem(w) for w in words}
        if not words:
            report.append({"candidate": d, "decision": "DROPPED", "reason": "no descriptive word"})
        elif any(w in SPAM_DESCRIPTORS for w in d.split()):
            report.append({"candidate": d, "decision": "DROPPED", "reason": "generic engagement tag (spam)"})
        elif not stems <= in_copy:
            report.append({"candidate": d, "decision": "DROPPED", "reason": "not in the copy (unrelated)"})
        elif stems <= seen:
            report.append({"candidate": d, "decision": "DROPPED", "reason": "repeats a kept descriptor"})
        elif len(kept) >= limit:
            report.append({"candidate": d, "decision": "DROPPED", "reason": f"over the limit of {limit} (excessive)"})
        else:
            kept.append(d)
            seen |= stems
            report.append({"candidate": d, "decision": "KEPT", "reason": "relevant to the copy"})
    return kept, report


def _placement(hashtags: str | None) -> dict[str, Any]:
    """Field availability decides; descriptors never change the approved copy."""
    if hashtags == "AVAILABLE":
        return {"hashtags": "AVAILABLE", "inserted": False,
                "note": "proposed as metadata only: the approved copy is unchanged (a human adds tags natively)"}
    return {"hashtags": hashtags or "UNKNOWN", "inserted": False,
            "note": "this placement does not use hashtags: descriptors are kept as internal search keywords and never "
                    "added to the copy"}


def _descriptor_checks(kept: list[str], copy_stems: set[str], text: str, hashtags: str | None,
                       prefix: str = "keyword_") -> dict[str, bool]:
    return {f"{prefix}descriptors_relevant": all({_stem(w) for w in k.split() if w not in STOPWORDS} <= copy_stems
                                                 for k in kept),
            f"{prefix}descriptors_distinct": len(set(kept)) == len(kept),
            f"{prefix}descriptors_within_limit": len(kept) <= MAX_DESCRIPTORS,
            f"{prefix}descriptors_not_spam": not any(w in SPAM_DESCRIPTORS for k in kept for w in k.split()),
            # a placement without hashtags must not carry them in its copy (an upstream hashtag is held, not kept)
            f"{prefix}no_hashtag_where_unused": hashtags == "AVAILABLE" or not _HASHTAG.search(text or "")}


def _stems(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall((text or "").lower())}


def _status(base: HandlerResult, checks: dict[str, bool], what: str,
            extra: tuple[str, ...] = ()) -> tuple[ResultStatus, tuple[str, ...]]:
    failed = tuple(k for k, v in checks.items() if not v)
    warnings = tuple(base.warnings) + ((f"{what} checks failing: {failed}",) if failed else ()) + extra
    held = base.status is ResultStatus.HELD or bool(failed) or bool(extra)
    return (ResultStatus.HELD if held else base.status), warnings


# ==== W09 / W08 step 6: A28 C036 Platform-format adaptation (default C027 YouTube metadata) ========================
class AdaptationMetadataInput(MetadataInput):
    """C027's inputs plus the run's own render manifest, captions and destination profile (service S7 block)."""

    render: dict[str, Any] = Field(default_factory=dict)  # width/height/aspect/fps/container/duration_s/manifest_sha256
    captions: dict[str, Any] = Field(default_factory=dict)  # captions_sha256/language/cue_count
    profile: dict[str, Any] = Field(default_factory=dict)  # SHORTS_PROFILE / LONGFORM_PROFILE


class AdaptationMetadataOutput(MetadataOutput):
    adaptation: dict[str, Any]


def platform_adaptation(rt: StepRuntime, inp: AdaptationMetadataInput) -> HandlerResult:
    """C036 (W09 Shorts / W08 long form): C027's metadata (run first, unchanged) adapted and checked against the
    destination profile: the render manifest the package binds matches the profile's frame, codec container and
    duration rule; captions are attached with a language; title, description and hashtags fit the text limits; the
    CTA route is explicit (no approved destination, so no link); options the sandbox cannot verify are labelled."""
    base = youtube_metadata(rt, inp)
    b = base.output
    pr, r, c, long = inp.profile, inp.render, inp.captions, inp.long_form
    dur = r.get("duration_s")
    dur_ok = isinstance(dur, (int, float)) and (
        float(pr.get("min_duration_s", 0)) <= dur <= float(pr.get("max_duration_s", 0)) if long
        else 0 < dur <= float(pr.get("max_duration_s", 0)))
    checks = {
        "adapt_render_bound": bool(r.get("manifest_sha256")) and r.get("manifest_sha256") == inp.assets.get(
            "render_manifest"),
        "adapt_frame_matches_profile": bool(pr) and all(r.get(k) == pr.get(k) and r.get(k) is not None
                                                        for k in ("width", "height", "aspect", "fps", "container")),
        "adapt_duration_within_profile": bool(dur_ok),
        "adapt_captions_attached": bool(c.get("captions_sha256")) and c.get("captions_sha256") == inp.assets.get(
            "captions") and int(c.get("cue_count") or 0) > 0 and bool(c.get("language")),
        "adapt_text_limits_ok": len(b.title) <= TITLE_MAX and len(b.description) <= inp.format_limit_chars
        and len(b.hashtags) <= HASHTAG_MAX,
        "adapt_no_link_without_destination": "http" not in b.payload and "www." not in b.payload,
    }
    unavailable = ({"playlist": "UNVERIFIED: account and playlist capabilities are not checked in the sandbox",
                    "end_screen": "UNVERIFIED: end-screen eligibility is not checked in the sandbox",
                    "language_metadata": "captions language recorded; title and description language are not set "
                                         "(UNVERIFIED)"} if long else
                   {"link_direction": "NOT_USED: no approved destination in the sandbox"})
    adaptation = {
        "placement": "youtube_long_form" if long else "youtube_shorts", "profile_id": pr.get("profile_id"),
        "frame": f"{r.get('width')}x{r.get('height')} ({r.get('aspect')}, {r.get('fps')} fps, {r.get('container')})",
        "duration_s": dur, "duration_rule": (f"{pr.get('min_duration_s')}-{pr.get('max_duration_s')} s" if long
                                             else f"at most {pr.get('max_duration_s')} s"),
        "text_limits": {"title_max_chars": TITLE_MAX, "description_max_chars": inp.format_limit_chars,
                        "hashtags_max": HASHTAG_MAX},
        "captions": {"language": c.get("language"), "cues": c.get("cue_count")},
        "cta_route": "none: no approved destination in the sandbox, so the description carries no link",
        "syndication": "placement-specific metadata for this profile; another platform needs its own workflow run "
                       "(never a blind copy)",
        "unavailable_options": unavailable, "checks": checks, "note": SANDBOX_NOTE}
    out = AdaptationMetadataOutput.model_validate({**b.model_dump(mode="python"), "checks": {**b.checks, **checks},
                                                   "adaptation": adaptation})
    status, warnings = _status(base, checks, "platform adaptation")
    return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)


# ==== W10 step 5: A28 C027 Hashtag and keyword metadata (default C036 ready package) ===============================
class KeywordPackageInput(PackageInput):
    """C036's inputs plus the run's query intent: the objective's topic and keywords (service S7 block)."""

    topic: str = ""
    keywords: tuple[str, ...] = ()


class KeywordPackageOutput(PackageOutput):
    descriptors: tuple[str, ...]
    descriptor_report: dict[str, Any]


def keyword_package(rt: StepRuntime, inp: KeywordPackageInput) -> HandlerResult:
    """C027 (W10): C036's package (run first, unchanged; the approval still covers exactly its payload hash) plus the
    descriptors relevant to its caption and slide copy. The creative profile's field availability decides placement:
    every sandbox profile records hashtags NOT_USED, so descriptors stay internal search keywords."""
    base = ready_package(rt, inp)
    b = base.output
    copy = "\n".join([b.caption, *(f"{s.headline} {s.body}" for s in inp.slides)])
    kept, report = select_descriptors([*inp.keywords, *topic_words(inp.topic or inp.title)], copy)
    avail = b.field_availability.get("hashtags")
    checks = _descriptor_checks(kept, _stems(copy), b.payload, avail)
    out = KeywordPackageOutput.model_validate({
        **b.model_dump(mode="python"), "checks": {**b.checks, **checks}, "descriptors": tuple(kept),
        "descriptor_report": {"candidates": report, "placement": _placement(avail), "limit": MAX_DESCRIPTORS,
                              "source": "request keywords and topic (query intent); relevance against this copy"}})
    status, warnings = _status(base, checks, "keyword metadata")
    return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)


# ==== W12 step 3: A28 C027 (default C036 native WhatsApp payload) ===================================================
MESSAGE_FIELDS: dict[str, dict[str, str]] = {  # sandbox field availability for a native text message
    "whatsapp": {"text": "AVAILABLE", "hashtags": "NOT_USED", "links": "NOT_USED"}}


def _keyword_message(adapt: Callable[[StepRuntime, Any], HandlerResult], out_model: type) -> Callable[..., HandlerResult]:
    def keyword_message(rt: StepRuntime, inp: Any) -> HandlerResult:
        """C027 (W12): C036's native payload (run first, unchanged) plus descriptors relevant to it; WhatsApp does not
        use hashtags (sandbox field availability), so descriptors stay internal search keywords."""
        base = adapt(rt, inp)
        b = base.output
        avail = MESSAGE_FIELDS.get(inp.platform, {}).get("hashtags")
        kept, report = select_descriptors([*inp.keywords, *topic_words(inp.topic)], b.payload)
        checks = _descriptor_checks(kept, _stems(b.payload), b.payload, avail)
        extra = () if inp.platform in MESSAGE_FIELDS else (f"no field availability recorded for {inp.platform!r}",)
        out = out_model.model_validate({
            **b.model_dump(mode="python"), "checks": {**b.checks, **checks}, "descriptors": tuple(kept),
            "descriptor_report": {"candidates": report, "placement": _placement(avail), "limit": MAX_DESCRIPTORS,
                                  "fields": MESSAGE_FIELDS.get(inp.platform, {}), "note": SANDBOX_NOTE,
                                  "source": "request keywords and topic (query intent); relevance against this payload"}})
        status, warnings = _status(base, checks, "keyword metadata", extra)
        return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)

    return keyword_message


# ==== W11 step 6: A28 C027 (default C036 distribution plan) =========================================================
class KeywordDistributionInput(DistributionInput):
    """C036's inputs plus the brief's approved keywords (service S7 block)."""

    primary_keyword: str = ""
    secondary_keywords: tuple[str, ...] = ()


def keyword_distribution(rt: StepRuntime, inp: KeywordDistributionInput) -> HandlerResult:
    """C027 (W11): C036's proposal (run first, unchanged: website disabled, one plain teaser per authorized channel,
    nothing scheduled) plus, per teaser, the article keywords relevant to that teaser. Teasers are text posts on
    WhatsApp (no hashtags), so descriptors are internal search keywords; the plan hash the approval record binds is
    recomputed over the enriched entries."""
    base = distribution_plan(rt, inp)
    b = base.output
    cands = [inp.primary_keyword, *inp.secondary_keywords]
    entries: list[dict[str, Any]] = []
    checks: dict[str, bool] = {}
    for e in b.entries:
        avail = MESSAGE_FIELDS.get(str(e.get("platform")), {}).get("hashtags")
        kept, report = select_descriptors(cands, str(e.get("text", "")))
        ck = _descriptor_checks(kept, _stems(str(e.get("text", ""))), str(e.get("text", "")), avail)
        checks = {k: checks.get(k, True) and v for k, v in ck.items()}
        entries.append({**e, "descriptors": kept, "descriptor_report": report, "descriptor_placement": _placement(avail)})
    if not entries:
        checks = {"keyword_descriptors_relevant": True, "keyword_descriptors_distinct": True,
                  "keyword_descriptors_within_limit": True, "keyword_descriptors_not_spam": True,
                  "keyword_no_hashtag_where_unused": True}
    sha = _article_sha({"asset": b.asset_sha256, "entries": entries, "rejected": [dict(x) for x in b.rejected],
                        "website": b.website})
    out = DistributionOutput(plan_id=f"dist-{sha[:16]}", asset_sha256=b.asset_sha256, website=b.website,
                             entries=tuple(entries), rejected=b.rejected, scheduled=0,
                             checks={**b.checks, **checks}, plan_sha256=sha)
    status, warnings = _status(base, checks, "keyword metadata")
    return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)


# ==== W13 step 6: A38 C048 Metric definition registry (default C079 Search Console follow-up) =======================
class DefinitionFollowUpInput(FollowUpInput):
    as_of: str = ""


def followup_definitions(rt: StepRuntime, inp: DefinitionFollowUpInput) -> HandlerResult:
    """C048 (W13): C079's follow-up (run first, unchanged: missing windows UNKNOWN, no causal claim without a
    controlled design) plus the metric definitions it rests on (dimension, unit, denominator, source class, refresh,
    permissions), click-through rate per key and window as a labelled calculated measure with its denominator, and
    holds where an export contradicts the definitions (clicks above impressions)."""
    base = search_console_followup(rt, inp)
    b = base.output
    sources = sorted({r.source for r in inp.rows})
    common = {"platform": "Google Search (Search Console export)", "dimension": "query or page key as exported",
              "source_classes": sources,
              "refresh": f"export time not recorded in the request: refresh time unknown (not reported); run as of "
                         f"{inp.as_of or 'unknown'}",
              "permissions": "owned-site export supplied by the requester; no API access, nothing fetched"}
    rows: list[dict[str, Any]] = [*b.rows,
        {"metric_definition": "clicks", "measure_class": "native", "unit": "count", "denominator": None, **common},
        {"metric_definition": "impressions", "measure_class": "native", "unit": "count", "denominator": None, **common},
        {"metric_definition": "ctr", "measure_class": "calculated", "unit": "ratio", "denominator": "impressions",
         "formula": "clicks / impressions for the same key and window",
         "zero_denominator": "undefined (null), never reported as 0", **common},
        {"metric_definition": "clicks_delta", "measure_class": "calculated", "unit": "count", "denominator": None,
         "formula": "after clicks - before clicks for the same key", **common},
        {"metric_definition": "qualified_visits", "status": "NOT_REPORTED",
         "reason": "first-party (website) scope PENDING an owner decision: no qualified-visit cohort in W13"}]
    holds = list(b.holds)
    for r in sorted(inp.rows, key=lambda x: (x.key, x.window)):
        known = r.clicks is not None and r.impressions is not None
        rows.append({"key": r.key, "window": r.window, "measure_class": "calculated", "metric": "ctr",
                     "value": round(r.clicks / r.impressions, 4) if known and r.impressions else None,  # type: ignore[operator]
                     "denominator": r.impressions, "synthetic_input": r.source == "synthetic"})
        if known and r.clicks > r.impressions:  # type: ignore[operator]
            holds.append(f"{r.key} ({r.window}): clicks {r.clicks} exceed impressions {r.impressions}: the export "
                         "contradicts the metric definitions (recheck the source)")
    findings = [*b.findings, "attribution uncertainty: clicks and impressions are native Google Search measures; "
                             "qualified visits are not measured (website scope PENDING), so no click is attributed "
                             "to a visit or an outcome"]
    if "synthetic" in sources and len(sources) > 1:
        findings.append("synthetic and recorded rows are mixed: cohorts are not comparable across evidence classes")
    return _done(_ev("W13", 6, "C048", rows, findings, holds, inp.prior_sha256))


# ==== W17 step 3: A38 C048 (default C127 funnel records) ============================================================
STAGE_DEFINITIONS = {
    "click": "an accepted click event on a brand link (manual evidence or synthetic), consent granted",
    "qualified_visit": "an accepted qualified first-party visit event (manual evidence or synthetic), consent granted",
    "verified_outcome": "an accepted verified outcome event (manual evidence or synthetic), consent granted"}


class DefinitionFunnelInput(FunnelInput):
    as_of: str = ""


def funnel_definitions(rt: StepRuntime, inp: DefinitionFunnelInput) -> HandlerResult:
    """C048 (W17): C127's funnel records (run first, unchanged) with the definitions each funnel rests on: stage
    criteria, dimensions, the denominator of every calculated ratio, source class, refresh (window end and age at
    the run's as-of) and permissions. Native observations stay context only; a native id inside a first-party count
    holds the step."""
    base = funnel_records(rt, inp)
    b = base.output
    funnels: list[dict[str, Any]] = []
    for f in b.funnels:
        w = inp.window if f["period"] == "current" else inp.comparison
        end = w.end_at if w is not None else None
        funnels.append({**f, "definitions": {
            "stages": STAGE_DEFINITIONS, "dimensions": ["period", "origin_platform", "link_tag", "evidence_class"],
            "denominators": {"qualified_visit_per_click": "click count of this funnel",
                             "verified_outcome_per_qualified_visit": "qualified_visit count of this funnel"},
            "zero_denominator": "ratio undefined (null), never 0", "measure_class": "first_party",
            "source_class": f["evidence_class"], "refresh": {"window_end_at": end, "as_of": inp.as_of or None,
                                                              "age_days": _age_days(end, inp.as_of)},
            "permissions": "consent granted for every counted event (step 1); no identity; website scope PENDING "
                           "(manual evidence or synthetic only)"}})
    native_ids = {o.observation_id for o in inp.native_observations}
    leaks = sorted({i for f in b.funnels for i in f.get("event_ids", []) if i in native_ids})
    out = seal(FunnelRecords, {"funnels": tuple(funnels), "facts": b.facts, "native_context": b.native_context,
                               "separation": b.separation, "prior_sha256": b.prior_sha256})
    extra = (f"native observation ids inside first-party funnel counts: {leaks}",) if leaks else ()
    status, warnings = _status(base, {}, "funnel definitions", extra)
    return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)


# ==== W16 step 3: A38 C127 First-party content interaction (default C048 metric facts) =============================
INTERACTION_SCOPE = {
    "scope": "the brand's website channel as recorded (manual evidence or synthetic: website scope PENDING an owner "
             "decision, nothing tracked)",
    "content_ids": "not carried by W16 observations: per-content interaction is not reported",
    "returning_visits": "not reported: no definition in the sandbox metric registry",
    "navigation": "not reported: no definition in the sandbox metric registry",
    "consent": "required before any tracking; the sandbox tracks nothing"}


def interaction_facts(rt: StepRuntime, inp: FactInput) -> HandlerResult:
    """C127 (W16): C048's versioned facts (run first, unchanged) with the first-party content interaction scope on
    every first-party definition, and every excluded first-party record explained as an interaction measure without
    a registry definition (never inferred). Without a first-party (website) fact there is nothing to classify: held."""
    base = metric_facts(rt, inp)
    b = base.output
    metric_of = {r.record_id: (r.observation.platform, r.observation.metric) for r in inp.raw.records}
    excluded = [Excluded(record_id=e.record_id, reason=(
        f"{e.reason}; first-party content interaction measure without a registry definition (website scope PENDING): "
        "never inferred") if metric_of.get(e.record_id, ("", ""))[0] == FIRST_PARTY_PLATFORM else e.reason)
        for e in b.excluded]
    defs = [{**d, "interaction": INTERACTION_SCOPE} if METRIC_CATALOG.get(d["metric"], ("", ""))[1] == "first_party"
            else d for d in b.definitions]
    fp = [f for f in b.facts if f.measure_class == "first_party"]
    out = seal(MetricFacts, {"facts": b.facts, "excluded": tuple(excluded), "by_class": b.by_class,
                             "definitions": tuple(defs), "prior_sha256": b.prior_sha256})
    extra = () if fp else ("first-party content interaction: no first-party (website) observation in this run; nothing "
                           "classified (never inferred from native metrics)",)
    status, warnings = _status(base, {}, "first-party interaction", extra)
    return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)


# ==== W18 step 1: A38 C127 (default C048 diagnosed signal) ==========================================================
MIN_FIRST_PARTY_SAMPLE = 30  # sandbox configuration: below it a first-party level is not a basis for a conclusion


def interaction_signal(rt: StepRuntime, inp: SignalInput) -> HandlerResult:
    """C127 (W18): C048's diagnosis (run first; its refusals stand) restricted in emphasis to first-party content
    interaction: each first-party (website) signal is checked for sample size and freshness against the run's as-of
    (a small or stale sample -> instrument audit before any strategic conclusion); native signals are kept and marked
    outside the first-party scope. Without any first-party signal nothing is diagnosed: refused."""
    base = diagnosed_signal(rt, inp)
    b = base.output
    if b.decision == "REFUSED":
        return base
    end_of = {f.get("fact_id"): f.get("window_end_at") for s in inp.sources for f in s.facts}
    audit = list(b.audit_reasons)
    signals: list[dict[str, Any]] = []
    for s in b.signals:
        if s["platform"] != FIRST_PARTY_PLATFORM:
            signals.append({**s, "interaction_scope": "native: outside first-party content interaction (kept "
                                                      "separate, not diagnosed here)"})
            continue
        n, age = s.get("current_value"), _age_days(end_of.get(s["current_fact_id"]), inp.as_of)
        small = not isinstance(n, (int, float)) or n < MIN_FIRST_PARTY_SAMPLE
        stale = age is None or age > FRESHNESS_DAYS
        where = f"{s['platform']}/{s['channel_id']}/{s['metric']}" + (f" [{s['segment']}]" if s.get("segment") else "")
        if small:
            audit.append(f"{where}: first-party sample {n} below the sandbox minimum {MIN_FIRST_PARTY_SAMPLE}: "
                         "instrument audit before a strategic conclusion")
        if stale:
            audit.append(f"{where}: window ended {age if age is not None else 'at an unknown time'} day(s) before the "
                         f"run (freshness limit {FRESHNESS_DAYS}): stale")
        signals.append({**s, "interaction": {
            "sample": n, "sample_minimum": MIN_FIRST_PARTY_SAMPLE, "sample_ok": not small, "age_days": age,
            "fresh": not stale, "scope": s.get("segment") or "channel level (no content scope recorded)",
            "returning_visits": INTERACTION_SCOPE["returning_visits"], "navigation": INTERACTION_SCOPE["navigation"]}})
    if not any(s["platform"] == FIRST_PARTY_PLATFORM for s in b.signals):
        why = ("first-party content interaction: no usable first-party (website) fact in the approved sources; nothing "
               "diagnosed (never inferred from native metrics)")
        out = seal(DiagnosedSignal, {"decision": "REFUSED", "refusals": (why,),
                                     "source_execution_ids": b.source_execution_ids, "data_status": "NONE",
                                     "audit_reasons": b.audit_reasons, "signals": (), "used_fact_ids": ()})
        return HandlerResult(ResultStatus.HELD, out, (why,), 0.0)
    out = seal(DiagnosedSignal, {"decision": "DIAGNOSED", "refusals": (),
                                 "source_execution_ids": b.source_execution_ids,
                                 "data_status": "INSTRUMENT_AUDIT_REQUIRED" if audit else b.data_status,
                                 "audit_reasons": tuple(audit), "signals": tuple(signals),
                                 "used_fact_ids": b.used_fact_ids})
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(audit[len(b.audit_reasons):]), base.confidence)


# ==== W04 step 3: A38 C062 / C103 (default C048 coverage update) =====================================================
SEGMENT_LABEL = {"short": "Shorts", "long": "long-form", "live": "Live", "community": "Community"}
YT_DIAGNOSTICS: tuple[tuple[str, str, str], ...] = (
    *((f"views_{s}", f"Views ({SEGMENT_LABEL[s]})",
       "per-format breakdown (Shorts / long-form / Live / Community) is not in the W04 manual metric registry: not "
       "collected, never split from or inferred from the channel total") for s in YT_SEGMENTS),
    ("traffic_sources", "Traffic sources", "traffic-source breakdown is not in the W04 manual metric registry: not "
                                           "inspected"),
    ("audience_retention", "Audience retention", "retention is not in the W04 manual metric registry: not collected"))
WA_DIAGNOSTICS: tuple[tuple[str, str, str], ...] = (
    *((m, m.replace("_", " ").capitalize(), "not in the W04 manual metric registry: not collected; never derived "
       "(follows / unfollows are not computed from follower changes, reach is not taken from views)")
      for m in WA_METRICS if m not in definitions("whatsapp")),
    *((m, m.replace("_", " ").capitalize(), "not assumed available for WhatsApp Channels: not reported")
      for m in WA_NOT_ASSUMED))


def _diagnostic_coverage(rt: StepRuntime, inp: CoverageInput, platform: str, cap: str,
                         rows_spec: tuple[tuple[str, str, str], ...],
                         extra_checks: Callable[[CoverageOutput], dict[str, bool]], note: str) -> HandlerResult:
    base = coverage_update(rt, inp)
    b = base.output
    if inp.permission.platform != platform:
        return HandlerResult(ResultStatus.HELD, b, (*base.warnings, f"{cap} reviews {platform} channels only"), 0.0)
    denied = {str(d.get("field")) for d in inp.permission.denied_fields}
    added: list[CoverageRow] = []
    for metric, label, reason in rows_spec:
        filed = " (filed, but refused at step 1: no invented metrics)" if metric in denied else ""
        added.append(CoverageRow(metric=metric, definition={  # no registry definition: unit / aggregation undefined
            "label": label, "unit": None, "aggregation": None, "people": False, "denominator": None,
            "source": f"{cap} diagnostics (W04 format variant): no W04 registry definition", "diagnostic": True},
            status="NOT_REQUESTED", value=None, obs_ids=(), reason=reason + filed))
    rows = [*b.rows, *added]
    mine = {**extra_checks(b), "diag_unavailable_not_inferred": all(r.value is None and not r.obs_ids for r in added)}
    checks = {**b.checks, **mine}
    body = {"evidence": b.evidence_sha256, "rows": [r.model_dump(mode="json") for r in rows]}
    out = CoverageOutput(platform=b.platform, window=b.window, rows=tuple(rows), coverage_ratio=b.coverage_ratio,
                         comparability=f"{b.comparability}; {note}", refresh_due=b.refresh_due, checks=checks,
                         evidence_sha256=b.evidence_sha256, coverage_sha256=_evidence_sha(body))
    status, warnings = _status(base, mine, f"{cap} diagnostics")
    return HandlerResult(status, out, warnings, 0.0 if status is ResultStatus.HELD else base.confidence)


def _covered(b: CoverageOutput) -> dict[str, CoverageRow]:
    return {r.metric: r for r in b.rows if r.status == "COVERED_MANUAL"}


def _yt_checks(b: CoverageOutput) -> dict[str, bool]:
    cov = _covered(b)  # a click-through rate is uninterpretable without its denominator for the same window
    return {"diag_ctr_with_denominator": "impression_ctr" not in cov or "impressions" in cov}


def _wa_checks(b: CoverageOutput) -> dict[str, bool]:
    cov = _covered(b)
    v, r = (cov.get("views"), cov.get("reactions"))
    return {"diag_reactions_within_views": v is None or r is None or v.value is None or r.value is None
            or r.value <= v.value}  # sandbox rule: a reaction needs a view of the post in the same window


def youtube_search_diagnostics(rt: StepRuntime, inp: CoverageInput) -> HandlerResult:
    """C062 (W04, YouTube): C048's coverage (run first, unchanged) plus the search / recommendation diagnostic
    measures this manual evidence cannot cover (per-format views, traffic sources, retention: listed, never split or
    inferred from channel totals) and a hold when a click-through rate is covered without its impressions."""
    return _diagnostic_coverage(rt, inp, "youtube", "C062", YT_DIAGNOSTICS, _yt_checks,
                                "channel totals only: Shorts, long-form, Live and Community are not compared "
                                "separately and traffic sources are not inspected (no breakdown in this evidence)")


def whatsapp_channel_performance(rt: StepRuntime, inp: CoverageInput) -> HandlerResult:
    """C103 (W04, WhatsApp): C048's coverage (run first, unchanged) plus the channel-review measures recorded only as
    available (follows, unfollows, reach, regions and poll responses are not in the registry; impressions and link
    clicks are not assumed) and a hold when reactions exceed views in the same window."""
    return _diagnostic_coverage(rt, inp, "whatsapp", "C103", WA_DIAGNOSTICS, _wa_checks,
                                "recorded only as available: measures outside the registry are listed, never derived")


# ==== summaries (service S7 block) ==================================================================================
def variant_summary(v: S7Variant, out: dict[str, Any]) -> dict[str, Any]:
    base = {"format": v.fmt, "workflow_id": v.workflow_id, "step": v.step, "role_id": v.role_id,
            "capability_id": v.capability_id, "variant_of": v.default_capability_id}
    if v.capability_id == "C036":
        a = out.get("adaptation") or {}
        return {**base, "placement": a.get("placement"), "profile_id": a.get("profile_id"),
                "duration_s": a.get("duration_s"), "cta_route": a.get("cta_route"),
                "unavailable_options": a.get("unavailable_options", {}), "checks": a.get("checks", {})}
    if v.capability_id == "C027":
        rep = out.get("descriptor_report") or {}
        return {**base, "descriptors": list(out.get("descriptors", [])), "placement": rep.get("placement"),
                "checks": {k: x for k, x in (out.get("checks") or {}).items() if k.startswith("keyword_")}}
    return base


# ==== implementations =============================================================================================
def _t(name: str) -> str:
    return f"test_m41_s7_placements::{name}"


def _a(name: str) -> str:
    return f"test_m41_s7_api::{name}"


_ROUTING = (_t("test_variant_routes_exactly_one_step"), _t("test_default_plans_select_the_same_capabilities"),
            _t("test_variant_formats_are_refused_outside_their_scope"))
_TPL = frozenset({"native-format templates", "metadata validator"})
_SCHEMA = frozenset({"schema validation"})
W = frozenset


def s7_implementations(adapt_input: type, adapt_output: type,
                       adapt_handler: Callable[[StepRuntime, Any], HandlerResult]) -> tuple[Implementation, ...]:
    """Called once by ``skills`` with the W12 A28 C036 models and handler (no import cycle)."""

    class KeywordAdaptInput(adapt_input):  # type: ignore[misc,valid-type]
        """C036's W12 inputs plus the run's query intent (topic, keywords)."""

        topic: str = ""
        keywords: tuple[str, ...] = ()

    class KeywordAdaptOutput(adapt_output):  # type: ignore[misc,valid-type]
        descriptors: tuple[str, ...]
        descriptor_report: dict[str, Any]

    return (
        Implementation("A28", "C036", W({"W09"}), AdaptationMetadataInput, AdaptationMetadataOutput, _TPL,
                       platform_adaptation,
                       (_t("test_platform_adaptation_fits_the_profile_and_labels_unavailable_options"),
                        _t("test_platform_adaptation_holds_on_profile_mismatch"), *_ROUTING,
                        _a("test_w09_platform_adaptation_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A28", "C036", W({"W08"}), AdaptationMetadataInput, AdaptationMetadataOutput, _TPL,
                       platform_adaptation,
                       (_t("test_platform_adaptation_fits_the_profile_and_labels_unavailable_options"), *_ROUTING,
                        _a("test_w08_platform_adaptation_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A28", "C027", W({"W10"}), KeywordPackageInput, KeywordPackageOutput, _TPL, keyword_package,
                       (_t("test_descriptors_are_relevant_distinct_bounded_and_never_spam"),
                        _t("test_keyword_package_keeps_the_payload_and_respects_field_availability"), *_ROUTING,
                        _a("test_w10_keyword_metadata_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A28", "C027", W({"W12"}), KeywordAdaptInput, KeywordAdaptOutput, _TPL,
                       _keyword_message(adapt_handler, KeywordAdaptOutput),
                       (_t("test_descriptors_are_relevant_distinct_bounded_and_never_spam"),
                        _t("test_keyword_message_keeps_the_payload_and_holds_hashtags"), *_ROUTING,
                        _a("test_w12_keyword_metadata_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A28", "C027", W({"W11"}), KeywordDistributionInput, DistributionOutput, _TPL,
                       keyword_distribution,
                       (_t("test_keyword_distribution_rebinds_the_plan_hash"), *_ROUTING,
                        _t("test_w11_variant_chain_and_finalize"), _a("test_w11_keyword_metadata_runs_to_approval")),
                       VERSION, uses_provider=False),
        Implementation("A38", "C048", W({"W13"}), DefinitionFollowUpInput, Evidence,
                       frozenset({"schema validation", "time-series store"}), followup_definitions,
                       (_t("test_followup_definitions_superset_of_c079_and_integrity_holds"), *_ROUTING,
                        _t("test_w13_variant_full_plan_is_sealed_and_chained"),
                        _a("test_w13_metric_definitions_over_the_api")), VERSION, uses_provider=False),
        Implementation("A38", "C048", W({"W17"}), DefinitionFunnelInput, FunnelRecords, _SCHEMA, funnel_definitions,
                       (_t("test_funnel_definitions_document_every_ratio"), *_ROUTING,
                        _t("test_w17_variant_chain_and_finalize"), _a("test_w17_funnel_definitions_over_the_api")),
                       VERSION, uses_provider=False),
        Implementation("A38", "C127", W({"W16"}), FactInput, MetricFacts, _SCHEMA, interaction_facts,
                       (_t("test_interaction_facts_scope_first_party_and_hold_without_it"), *_ROUTING,
                        _t("test_w16_variant_chain_and_finalize"), _a("test_w16_first_party_interaction_over_the_api")),
                       VERSION, uses_provider=False),
        Implementation("A38", "C127", W({"W18"}), SignalInput, DiagnosedSignal, _SCHEMA, interaction_signal,
                       (_t("test_interaction_signal_audits_small_and_stale_first_party_samples"),
                        _t("test_interaction_signal_refuses_without_first_party_facts"), *_ROUTING,
                        _t("test_w18_variant_chain_and_finalize"), _a("test_w18_first_party_interaction_over_the_api")),
                       VERSION, uses_provider=False),
        Implementation("A38", "C062", W({"W04"}), CoverageInput, CoverageOutput, _SCHEMA, youtube_search_diagnostics,
                       (_t("test_w04_diagnostics_list_unavailable_measures_and_rebind_the_hash"),
                        _t("test_w04_diagnostics_integrity_holds"), *_ROUTING, _t("test_w04_variant_chain_and_finalize"),
                        _a("test_w04_diagnostics_over_the_api")), VERSION, platforms=frozenset({"YouTube"}),
                       uses_provider=False),
        Implementation("A38", "C103", W({"W04"}), CoverageInput, CoverageOutput, _SCHEMA, whatsapp_channel_performance,
                       (_t("test_w04_diagnostics_list_unavailable_measures_and_rebind_the_hash"),
                        _t("test_w04_diagnostics_integrity_holds"), *_ROUTING, _t("test_w04_variant_chain_and_finalize"),
                        _a("test_w04_diagnostics_over_the_api")), VERSION, platforms=frozenset({"WhatsApp Channels"}),
                       uses_provider=False),
    )


__all__ = ["AdaptationMetadataInput", "AdaptationMetadataOutput", "DefinitionFollowUpInput", "DefinitionFunnelInput",
           "INTERACTION_SCOPE", "KeywordDistributionInput", "KeywordPackageInput", "KeywordPackageOutput",
           "MAX_DESCRIPTORS", "MESSAGE_FIELDS", "MIN_FIRST_PARTY_SAMPLE", "SPAM_DESCRIPTORS", "followup_definitions",
           "funnel_definitions", "interaction_facts", "interaction_signal", "keyword_distribution", "keyword_package",
           "platform_adaptation", "s7_implementations", "select_descriptors", "topic_words", "variant_summary",
           "whatsapp_channel_performance", "youtube_search_diagnostics"]
