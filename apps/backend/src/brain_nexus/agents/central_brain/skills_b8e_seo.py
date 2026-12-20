"""W13 "Organic SEO diagnostics and earned authority" format variants (Batch 8 lane E; sandbox, pre-T00).

Each capability is RC4-mapped to the W13 step its role owns (``roleMappings`` (role, capability, W13);
``workflows[W13].steps[i].owner``) and runs only when the request's format names it; every other format keeps the
Batch 6 pins (C064/C068/C070), so default W13 plans are unchanged. Input keys are exactly those the step builder
already produces (plus ``as_of`` for C075), output is the shared sealed ``Evidence`` record.

Website scope is HOLD: everything here is analysis of caller-supplied owned-site audit / inventory / Search Console
records. Nothing is fetched, crawled, rank-checked, submitted, deployed or published (``applied: false``).

| Step | Role | Capability | Format | Spec gate kept |
|---|---|---|---|---|
| 1 | A23 | C076 Cannibalization diagnosis | ``cannibalization`` | no harm inferred from overlap alone; rationale |
| 2 | A24 | C069 XML sitemap and update signals | ``sitemap`` | valid XML, canonical URLs, exclusion rules |
| 2 | A24 | C071 Structured data eligibility | ``structured_data`` | syntax, visible facts, no fabricated ratings |
| 2 | A24 | C074 Mobile and page experience | ``page_experience`` | no inaccessible CTA, overflow or blocked content |
| 3 | A25 | C072 Image SEO | ``image_seo`` | no keyword stuffing; alt text and rights verified |
| 3 | A25 | C073 Video SEO pages | ``video_seo`` | video visible/eligible; indexing checked (unknown) |
| 3 | A25 | C075 Content freshness | ``content_freshness`` | genuine update reason; history preserved |
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Annotated, Any
from xml.etree import ElementTree as ET

from pydantic import Field

from brain_nexus.agents.central_brain.b6f_params import PageAudit, PageLinks, QueryRow, NewPageRequest
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef
from brain_nexus.agents.central_brain.skills_b6f_commercial import Evidence, _done, _ev
from brain_nexus.agents.central_brain.skills_b6f_journey import _stuffed

# (workflow, step) -> {format: capability}; consumed by the lane E block in planner.py
FORMAT_VARIANTS: dict[tuple[str, int], dict[str, str]] = {
    ("W13", 1): {"cannibalization": "C076"},
    ("W13", 2): {"sitemap": "C069", "structured_data": "C071", "page_experience": "C074"},
    ("W13", 3): {"image_seo": "C072", "video_seo": "C073", "content_freshness": "C075"},
}
NEEDS_AS_OF = frozenset({("W13", 3, "C075")})  # the step builder adds the run's as_of date for these only


def _norm(q: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", q.lower()))


def _base_issues(p: PageAudit) -> tuple[bool, list[str]]:
    """The C068 indexability rules (kept identical so step 3 receives the same non-indexable set)."""
    issues: list[str] = []
    if p.status_code is None:
        issues.append("UNKNOWN: HTTP status not observed")
    elif p.status_code >= 400:
        issues.append(f"not indexable: HTTP {p.status_code}")
    if p.robots_allowed is False:
        issues.append("blocked by robots.txt")
    if p.noindex:
        issues.append("noindex directive")
    if p.canonical and p.canonical.rstrip("/") != p.url.rstrip("/"):
        issues.append(f"canonical points to {p.canonical}")
    return not any(i.startswith(("not indexable", "blocked", "noindex")) for i in issues), issues


# ==== step 1: A23 C076 ============================================================================================
class CannibalizationInput(SkillModel):
    scope: ScopeRef
    queries: tuple[QueryRow, ...]


def cannibalization(rt: StepRuntime, inp: CannibalizationInput) -> HandlerResult:
    """C076: queries that the same source definition attributes to 2+ owned pages are listed for review with a
    rationale; overlap alone is never called harmful and no page is merged or redirected here."""
    rt.use_tool("authorized search analytics")
    rt.use_tool("query taxonomy")
    groups: dict[tuple[str, str], list[QueryRow]] = {}
    for q in inp.queries:
        groups.setdefault((_norm(q.query), q.definition), []).append(q)
    rows: list[dict[str, Any]] = []
    for (key, definition), qs in sorted(groups.items()):
        pages = sorted({q.page for q in qs if q.page})
        status = "PAGE_UNKNOWN" if not pages else "OVERLAP_REVIEW" if len(pages) > 1 else "SINGLE_PAGE"
        rows.append({
            "cluster_key": key, "definition": definition, "pages": pages, "status": status, "harm_inferred": False,
            "rank_claim": None, "sources": sorted({q.source for q in qs}),
            "rationale": ("several owned pages receive this query under one source definition; review audience "
                          "need and canonical relationship before any change" if status == "OVERLAP_REVIEW" else
                          "no page attribution recorded: not assessed" if status == "PAGE_UNKNOWN" else
                          "one page: no overlap")})
    findings = [f"{r['cluster_key']!r}: {len(r['pages'])} pages (review, no harm inferred)" for r in rows
                if r["status"] == "OVERLAP_REVIEW"]
    holds = [] if inp.queries else ["no authorized search data: no cannibalization review"]
    return _done(_ev("W13", 1, "C076", rows, findings, holds, None))


# ==== step 2: A24 C069 / C071 / C074 ==============================================================================
class SiteAuditInput(SkillModel):
    scope: ScopeRef
    pages: tuple[PageAudit, ...]
    prior_sha256: str | None


SM_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def _valid_date(s: str | None) -> bool:
    try:
        return s is not None and bool(date.fromisoformat(s))
    except ValueError:
        return False


def xml_sitemap(rt: StepRuntime, inp: SiteAuditInput) -> HandlerResult:
    """C069: a sitemap proposal listing only owned, observed-indexable, self-canonical pages (unknown status is
    excluded: fail closed); lastmod only from a valid recorded date; XML re-parsed to validate. Never submitted."""
    rt.use_tool("sitemap and crawl diagnostics")
    rows: list[dict[str, Any]] = []
    included: list[PageAudit] = []
    findings: list[str] = []
    for p in sorted(inp.pages, key=lambda x: x.url):
        if not p.owned:
            findings.append(f"{p.url}: third-party page excluded (no unauthorized checks)")
            continue
        indexable, issues = _base_issues(p)
        reason = None
        if p.status_code is None or p.robots_allowed is None:
            reason = "UNKNOWN status or robots rule: excluded until observed"
        elif not indexable or not (200 <= p.status_code < 300):
            reason = "not indexable"
        elif any(i.startswith("canonical") for i in issues):
            reason = "not self-canonical"
        if reason is None:
            included.append(p)
        if p.in_sitemap and reason:
            findings.append(f"{p.url}: listed in the current sitemap but {reason}")
        if reason is None and p.lastmod is not None and not _valid_date(p.lastmod):
            findings.append(f"{p.url}: invalid lastmod {p.lastmod!r} omitted")
        rows.append({"url": p.url, "indexable": indexable, "include": reason is None, "exclusion_reason": reason,
                     "lastmod": p.lastmod if reason is None and _valid_date(p.lastmod) else None})
    root = ET.Element("urlset", xmlns=SM_NS)
    for p in included:
        u = ET.SubElement(root, "url")
        ET.SubElement(u, "loc").text = p.url
        if _valid_date(p.lastmod):
            ET.SubElement(u, "lastmod").text = p.lastmod
    xml = ET.tostring(root, encoding="unicode")
    ET.fromstring(xml)  # validates well-formedness (raises on failure)
    rows.append({"url": "sitemap.xml (proposal)", "indexable": True, "kind": "sitemap", "url_count": len(included),
                 "xml": xml, "xml_sha256": hashlib.sha256(xml.encode()).hexdigest(), "submitted": False,
                 "submission": "not submitted: no Search Console entitlement in the sandbox; website scope HOLD"})
    return _done(_ev("W13", 2, "C069", rows, findings, [], inp.prior_sha256))


RATING = frozenset({"aggregaterating", "review", "ratingvalue", "reviewrating"})


def structured_data(rt: StepRuntime, inp: SiteAuditInput) -> HandlerResult:
    """C071: per owned page, every declared schema item is checked for syntax, for properties that are not visible
    on the page (refused: markup must reflect page-visible facts) and for ratings that are not visible (refused:
    fabricated rating). Rich-result eligibility is never guaranteed: it stays unverified."""
    rt.use_tool("owned site audit tools")
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    for p in sorted((x for x in inp.pages if x.owned), key=lambda x: x.url):
        indexable, _ = _base_issues(p)
        items = []
        for it in p.schema_items:
            hidden = sorted(set(it.properties) - set(it.visible_properties))
            rating_hidden = (it.type.lower() in RATING and not it.visible_properties) or any(
                h.lower() in RATING for h in hidden)
            d = ("UNKNOWN_SYNTAX" if it.json_valid is None else "INVALID_SYNTAX" if not it.json_valid else
                 "REFUSED_FABRICATED_RATING" if rating_hidden else
                 "REFUSED_NOT_VISIBLE" if hidden else "SYNTAX_OK_ELIGIBILITY_UNVERIFIED")
            items.append({"type": it.type, "decision": d, "hidden_properties": hidden, "eligible": None,
                          "rich_result_guaranteed": False})
            if d != "SYNTAX_OK_ELIGIBILITY_UNVERIFIED":
                findings.append(f"{p.url} {it.type}: {d}")
        if not p.schema_items:
            findings.append(f"{p.url}: no structured data recorded (not assessed)")
        rows.append({"url": p.url, "indexable": indexable, "items": items, "applied": False})
    return _done(_ev("W13", 2, "C071", rows, findings, [], inp.prior_sha256))


def page_experience(rt: StepRuntime, inp: SiteAuditInput) -> HandlerResult:
    """C074: explicit failures (no responsive viewport, layout overflow, inaccessible CTA, blocked content) from the
    owned audit; anything not observed stays UNKNOWN (never a pass); page weight is reported as measured, no
    threshold is invented."""
    rt.use_tool("owned site audit tools")
    rows: list[dict[str, Any]] = []
    for p in sorted((x for x in inp.pages if x.owned), key=lambda x: x.url):
        indexable, _ = _base_issues(p)
        fails = ([] if p.viewport_meta is not False else ["no responsive viewport"]) + (
            ["layout overflow"] if p.layout_overflow else []) + (
            ["inaccessible CTA"] if p.cta_accessible is False else []) + (
            [f"{p.blocked_resources} blocked resource(s)"] if p.blocked_resources else [])
        unknown = [k for k, v in (("viewport_meta", p.viewport_meta), ("layout_overflow", p.layout_overflow),
                                  ("cta_accessible", p.cta_accessible), ("blocked_resources", p.blocked_resources))
                   if v is None]
        rows.append({"url": p.url, "indexable": indexable, "failures": fails, "unknown": unknown,
                     "page_weight_kb": p.page_weight_kb, "threshold": None,
                     "status": "FAIL" if fails else "UNKNOWN" if unknown else "NO_FAILURE_OBSERVED"})
    findings = [f"{r['url']}: {f}" for r in rows for f in r["failures"]]
    findings += [f"{r['url']}: not observed {r['unknown']} (UNKNOWN)" for r in rows if r["unknown"]]
    return _done(_ev("W13", 2, "C074", rows, findings, [], inp.prior_sha256))


# ==== step 3: A25 C072 / C073 / C075 ==============================================================================
class ContentInput(SkillModel):
    scope: ScopeRef
    pages: tuple[PageLinks, ...]
    non_indexable: tuple[str, ...] = ()
    new_page_requests: tuple[NewPageRequest, ...] = ()
    prior_sha256: str | None


class FreshnessInput(ContentInput):
    as_of: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}")]  # run date (builder); never a caller value


GENERIC_NAME = re.compile(r"^(img|image|dsc|dcim|photo|pic|screenshot|untitled)?[_ -]?\d*$", re.I)


def _pages(inp: ContentInput) -> list[PageLinks]:
    return sorted((p for p in inp.pages if p.url not in set(inp.non_indexable)), key=lambda x: x.url)


def image_seo(rt: StepRuntime, inp: ContentInput) -> HandlerResult:
    """C072: image metadata change proposals: missing alt, keyword-stuffed alt, non-descriptive file names; an image
    with unknown rights is HELD and an unlicensed one refused. Sizes are reported, no threshold invented."""
    rt.use_tool("owned content inventory")
    rt.use_tool("metadata and internal-link planner")
    rows: list[dict[str, Any]] = []
    holds: list[str] = []
    for p in _pages(inp):
        for im in sorted(p.images, key=lambda x: x.src):
            stem = re.sub(r"\.[a-z0-9]+$", "", im.src.rsplit("/", 1)[-1].split("?")[0], flags=re.I)
            problems = (["missing alt text"] if not (im.alt or "").strip() else
                        ["keyword stuffing in alt text"] if _stuffed(im.alt or "") else []) + (
                ["non-descriptive file name"] if GENERIC_NAME.match(stem) else [])
            d = ("REFUSED_UNLICENSED" if im.licensed is False else "HELD_RIGHTS_UNKNOWN" if im.licensed is None
                 else "CHANGE_PROPOSED" if problems else "NO_CHANGE")
            if d == "HELD_RIGHTS_UNKNOWN":
                holds.append(f"{p.url} {im.src}: image rights not verified")
            rows.append({"change": "image_metadata", "url": p.url, "src": im.src, "decision": d, "problems": problems,
                         "bytes": im.bytes, "applied": False})
    findings = [f"{r['src']}: {x}" for r in rows for x in r["problems"]]
    return _done(_ev("W13", 3, "C072", rows, findings, holds, inp.prior_sha256))


def video_seo(rt: StepRuntime, inp: ContentInput) -> HandlerResult:
    """C073: one distinct, useful page per approved video. Unapproved video refused; a video not visible on the
    page is ineligible; a page without supporting text is thin; a video on several pages is consolidated. Indexing
    cannot be checked without Search Console (stays unknown)."""
    rt.use_tool("owned content inventory")
    rt.use_tool("metadata and internal-link planner")
    pages = [p for p in _pages(inp) if p.video is not None]
    seen: dict[str, list[str]] = {}
    for p in pages:
        seen.setdefault(p.video.video_id, []).append(p.url)  # type: ignore[union-attr]
    rows: list[dict[str, Any]] = []
    for p in pages:
        v = p.video
        assert v is not None
        problems = ([] if v.visible_on_page else ["video not visible on the page" if v.visible_on_page is False
                                                  else "UNKNOWN: video visibility not recorded"]) + (
            ["thin page: no useful supporting text"] if v.has_supporting_text is False else []) + (
            [f"same video on {len(seen[v.video_id])} pages: consolidate"] if len(seen[v.video_id]) > 1 else []) + (
            [f"missing {k}" for k, x in (("thumbnail", v.thumbnail), ("upload_date", v.upload_date)) if not x])
        d = ("REFUSED_UNAPPROVED_VIDEO" if not v.approved else "INELIGIBLE" if v.visible_on_page is False else
             "CHANGE_PROPOSED")
        rows.append({"change": "video_page", "url": p.url, "video_id": v.video_id, "decision": d,
                     "problems": problems, "indexing_checked": False, "applied": False})
    findings = [f"{r['url']}: {x}" for r in rows for x in r["problems"]]
    if rows:
        findings.append("video indexing not checked: no Search Console entitlement (unknown)")
    return _done(_ev("W13", 3, "C073", rows, findings, [], inp.prior_sha256))


def content_freshness(rt: StepRuntime, inp: FreshnessInput) -> HandlerResult:
    """C075: expired pages and pages whose source facts changed are flagged for a substantive update; a proposed
    update needs a genuine recorded reason (a date bump alone is refused); history is preserved (no overwrite)."""
    rt.use_tool("owned content inventory")
    today = inp.as_of[:10]
    rows: list[dict[str, Any]] = []
    holds: list[str] = []
    for p in _pages(inp):
        expired = p.expires_at is not None and p.expires_at < today
        due = expired or bool(p.source_facts_changed)
        if not due:
            d = "UNKNOWN_FACT_STATUS" if p.source_facts_changed is None and p.expires_at is None else "CURRENT"
        elif not (p.update_reason or "").strip():
            d = "HELD_NO_GENUINE_UPDATE_REASON"
            holds.append(f"{p.url}: update needs a recorded reason and verified new facts (no date-only refresh)")
        else:
            d = "UPDATE_PROPOSED"
        rows.append({"change": "freshness", "url": p.url, "expired": expired, "source_facts_changed":
                     p.source_facts_changed, "updated_at": p.updated_at, "decision": d, "preserve_history": True,
                     "date_only_refresh": False, "applied": False})
    findings = [f"{r['url']}: {r['decision']}" for r in rows if r["decision"] not in ("CURRENT",)]
    return _done(_ev("W13", 3, "C075", rows, findings, holds, inp.prior_sha256))


def _t(name: str) -> str:
    return f"test_cb_b8e_capabilities::{name}"


def _impl(role: str, cap: str, inp: type[SkillModel], fn: Any, tools: set[str], test: str) -> Implementation:
    return Implementation(role, cap, frozenset({"W13"}), inp, Evidence, frozenset(tools), fn, (_t(test),),
                          "1.0.0-sandbox", platforms=frozenset({"Google / Search"}), uses_provider=False)


B8E_SEO_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    _impl("A23", "C076", CannibalizationInput, cannibalization, {"authorized search analytics", "query taxonomy"},
          "test_c076_overlap_review_without_harm_inference"),
    _impl("A24", "C069", SiteAuditInput, xml_sitemap, {"sitemap and crawl diagnostics"},
          "test_c069_sitemap_owned_indexable_valid_xml_not_submitted"),
    _impl("A24", "C071", SiteAuditInput, structured_data, {"owned site audit tools"},
          "test_c071_structured_data_visible_facts_no_fabricated_ratings"),
    _impl("A24", "C074", SiteAuditInput, page_experience, {"owned site audit tools"},
          "test_c074_page_experience_failures_and_unknowns"),
    _impl("A25", "C072", ContentInput, image_seo, {"owned content inventory", "metadata and internal-link planner"},
          "test_c072_image_seo_alt_stuffing_rights"),
    _impl("A25", "C073", ContentInput, video_seo, {"owned content inventory", "metadata and internal-link planner"},
          "test_c073_video_pages_eligibility_and_duplicates"),
    _impl("A25", "C075", FreshnessInput, content_freshness, {"owned content inventory"},
          "test_c075_freshness_needs_genuine_reason"),
)

__all__ = ["B8E_SEO_IMPLEMENTATIONS", "FORMAT_VARIANTS", "NEEDS_AS_OF"]
