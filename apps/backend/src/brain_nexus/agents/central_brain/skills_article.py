"""Sandbox implementations for W11 "Native articles, knowledge hub and searchable resources".

Seven steps; the planner routes exactly one capability per step (platform "article": "Google / Search" over
cross-platform, then lowest ID). Five are implemented here; step 3 reuses A16 C038 (``skills_factcheck``):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A17 Knowledge Architecture | C014 Original resources (new) | master knowledge brief |
| 2 | A15 Writing & Scripting | C065 Original educational article (new) | original content version |
| 3 | A16 Fact-Checking | C038 Content factual QA (shared, W06 + W11) | verified copy |
| 4 | A25 Content SEO | C066 Google page title and description (new) | search-ready article |
| 5 | A24 Technical SEO | C067 URL and canonical consistency (new) | technical acceptance report |
| 6 | A28 Platform Adaptation | C036 Platform-format adaptation (W11 variant) | distribution plan |
| 7 | A41 Chief Compliance | O41 operating capability (W11 variant) | approval record |

Deliberately not implemented (never routed, so registering them would inflate counts): A17 C078/C099/C105,
A15 C020/C021/C026/C057/C058/C089/C096(W11)/C106/C113/C114, A16 C019, A25 C070/C072/C073/C075,
A24 C068/C069/C071/C074, A28 C027/C085/C093/C117. A24's live-site checks (crawl, sitemap, structured data
eligibility, page experience) are reported NOT_RUN with the reason.

Rules (W11 gates and exceptions):

* Research context = this brand's approved knowledge (``BrandMemory``, forced RLS) plus optional caller research
  notes. Notes are synthetic, untrusted hypotheses: instruction-like notes are quarantined; kept notes are never
  cited as support. A note no approved item backs is an explicit evidence gap. Thin knowledge -> HELD
  (``MISSING_CONTEXT``) with the gap stated; nothing is invented (no URL, study, statistic or quote).
* Step 1 gate: the purpose must be distinct from existing brand content (``similarity`` >= threshold -> HELD).
* Step 2 gate: no low-value mass page (too short, repeated sentences, near-copy of existing content); every
  non-template sentence carries the ID of the approved item it restates.
* Step 4 gate: metadata comes from the verified copy only; keyword stuffing, misleading structured data and any
  link/backlink are held. Step 5 gate: indexing and ranking are never assumed.
* Step 6 gate: the website destination is disabled (scope pending an owner decision); at most one teaser per
  authorized planning channel, no CTA, link or gate; a proposal only, nothing scheduled.
* Step 7: the brand's versioned policy is re-applied; regulated/financial -> qualified human (L4). The article ends
  PENDING an independent named human approval of the exact hash. Brand knowledge is never marked verified.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain import brand_voice, story
from brain_nexus.agents.central_brain.compliance import (
    CTA_PATTERNS,
    FINANCE_DISCLAIMER,
    LINK,
    brand_policy_findings,
    split_sentences,
)
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import DraftSentence, HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_factcheck import MIN_COVERAGE, coverage
from brain_nexus.agents.central_brain.skills_policy import DECISION_RIGHTS
from brain_nexus.agents.central_brain.skills_portfolio import STOP
from brain_nexus.memory.brand_memory import similarity

DUPLICATE_PURPOSE_THRESHOLD = 0.6  # Jaccard (memory.brand_memory.similarity), same default as BrandMemory.duplicates
DUPLICATE_BODY_THRESHOLD = 0.8  # the article body against existing brand content
MIN_KNOWLEDGE_ITEMS = 2  # fewer approved items behind the outline: HOLD (MISSING_CONTEXT)
MIN_SECTIONS = 2
MAX_SECTIONS = 6
MIN_WORDS = 50  # shorter article = low-value page (W11 step 2 gate)
META_TITLE_MAX = 60
META_DESCRIPTION_MAX = 155
MAX_KEYWORD_DENSITY = 0.05  # share of body words that are the primary keyword's words
MAX_KEYWORD_IN_TITLE = 1
MAX_KEYWORD_IN_DESCRIPTION = 2
MAX_TEASERS = 2  # one per authorized planning platform
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SCHEMA_TYPES = ("Article", "FAQPage", "none")
SCHEMA_FIELDS = frozenset({"type", "headline", "description", "inLanguage", "about", "questions"})
WEBSITE_SCOPE = "PENDING_OWNER_DECISION"
INTRO = "This resource is written only from the brand's approved notes and is reviewed by a person before use."
QUARANTINE = "instruction_like_text_treated_as_data"
GATING = (r"\b(register|sign up|subscribe|log ?in) to (read|unlock|continue|see)\b", r"\bunlock (the|this|full)\b",
          r"\bmembers only\b", r"\bpaywall\b")
W11_GATES = (
    "The text has a purpose that no existing one covers.",
    "No mass of thin copies; claims lead to their evidence.",
    "Statements that touch compliance wait for review.",
    "No stuffing, no false schema, no bought links.",
    "Being indexed or ranked is never taken for granted.",
    "No repeated posts and no bait behind a gate.",
    "For regulated or risky destinations a person decides.",
)
NOT_RUN_CHECKS = (  # (check, capability, reason) - need a live site; the website scope is pending
    ("crawlability_and_indexability", "C068", "needs a live site; website scope pending an owner decision; "
                                              "no crawl of any real site"),
    ("xml_sitemap_and_update_signals", "C069", "no sitemap is generated or submitted: website publishing disabled"),
    ("structured_data_eligibility", "C071", "eligibility needs a rendered live page and a search-engine test; the "
                                            "specification was checked for misleading fields in step 4 only"),
    ("mobile_and_page_experience", "C074", "needs a rendered page on a live site; nothing is rendered"),
)


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", s.lower()) if t not in STOP and len(t) > 2}


def _clean(s: str) -> str:
    """Article text is plain: markup characters the fact-check strips are removed here once."""
    return re.sub(r"\s+", " ", s.replace("*", " ").replace("_", " ")).strip()


def _clip(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    cut = s[: n - 1].rsplit(" ", 1)[0].rstrip(" ,;:")
    return cut + "…"


def slugify(s: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")[:80].strip("-")


def _count(phrase: str, text: str) -> int:
    return len(re.findall(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)", text.lower())) if phrase else 0


# ---- shared shapes ----------------------------------------------------------------------------------
class KnowledgeItem(SkillModel):
    item_id: str
    brand_id: str
    kind: Literal["knowledge", "guideline", "tone", "audience"]
    title: str
    text: str
    source_ref: str
    version: int = 1


class ResearchNote(SkillModel):
    note_id: str
    text: str
    source_ref: str
    synthetic: Literal[True] = True


class ExistingContent(SkillModel):
    item_id: str
    title: str
    text: str = ""


class OutlineSection(SkillModel):
    section_id: str
    heading: str
    support_ids: tuple[str, ...]
    requested: bool


# ---- 1. A17 / C014 master knowledge brief -------------------------------------------------------------
class BriefInput(SkillModel):
    brand_id: str
    title: str = Field(min_length=5)
    purpose: str = Field(min_length=10)
    resource_kind: Literal["evergreen", "current", "original"]
    audience: str
    primary_keyword: str
    secondary_keywords: tuple[str, ...] = ()
    sections: tuple[str, ...] = ()
    quarantined_sections: tuple[int, ...] = ()
    knowledge_refs: tuple[str, ...] = ()
    knowledge: tuple[KnowledgeItem, ...]
    research_notes: tuple[ResearchNote, ...] = ()
    quarantined_notes: tuple[str, ...] = ()
    existing: tuple[ExistingContent, ...] = ()
    financial: bool


class BriefOutput(SkillModel):
    brief_id: str
    brand_id: str
    title: str
    purpose: str
    resource_kind: str
    audience: str
    primary_keyword: str
    secondary_keywords: tuple[str, ...]
    uniqueness: dict[str, Any]
    outline: tuple[OutlineSection, ...]
    knowledge: tuple[KnowledgeItem, ...]  # the approved items the draft may restate (support set)
    style_notes: tuple[str, ...]  # tone/guideline items: how to write, never claims
    research_context: tuple[dict[str, Any], ...]
    quarantined_notes: tuple[str, ...]
    rejected_refs: tuple[dict[str, str], ...]
    excluded_evidence: tuple[dict[str, str], ...]
    evidence_gaps: tuple[str, ...]
    hold_code: Literal["MISSING_CONTEXT", "DUPLICATE_PURPOSE"] | None
    independent_evidence: str
    gates: tuple[str, ...]
    checks: dict[str, bool]
    brief_sha256: str


def knowledge_brief(rt: StepRuntime, inp: BriefInput) -> HandlerResult:
    """Unique purpose, scoped research context and an evidence-mapped outline; gaps are stated, never filled."""
    rt.use_tool("topic taxonomy")
    rt.use_tool("knowledge graph")
    rt.use_tool("source lineage")
    excluded = [{"item_id": k.item_id, "reason": "another brand's item: excluded (cross-brand sharing disabled)"}
                for k in inp.knowledge if k.brand_id != inp.brand_id]
    scoped = [k for k in inp.knowledge if k.brand_id == inp.brand_id]
    facts = {k.item_id: k for k in scoped if k.kind == "knowledge"}
    style = tuple(k.text for k in scoped if k.kind in ("tone", "guideline"))
    rejected = [{"ref": r, "reason": "not an approved knowledge item of this brand (never used)"}
                for r in dict.fromkeys(inp.knowledge_refs) if r not in facts]
    # -- unique purpose vs existing brand content (W11 step 1 gate)
    best: tuple[float, ExistingContent | None] = (0.0, None)
    for e in inp.existing:
        score = max(similarity(inp.title, e.title), similarity(inp.purpose, e.title))
        if score > best[0]:
            best = (score, e)
    distinct = best[0] < DUPLICATE_PURPOSE_THRESHOLD
    uniqueness = {"max_similarity": round(best[0], 3), "closest_item_id": best[1].item_id if best[1] else None,
                  "closest_title": best[1].title if best[1] else None, "threshold": DUPLICATE_PURPOSE_THRESHOLD,
                  "compared_items": len(inp.existing), "distinct": distinct,
                  "method": "token Jaccard of title/purpose vs existing brand content titles (advisory metric)"}
    # -- relevance: preferred refs first, then items sharing words with the brief
    want = _tokens(" ".join((inp.title, inp.purpose, inp.primary_keyword, *inp.secondary_keywords, *inp.sections)))
    preferred = [r for r in dict.fromkeys(inp.knowledge_refs) if r in facts]
    ranked = sorted((k for k in facts.values() if k.item_id not in preferred),
                    key=lambda k: (-len(_tokens(f"{k.title} {k.text}") & want), k.item_id))
    relevant = preferred + [k.item_id for k in ranked if _tokens(f"{k.title} {k.text}") & want]
    gaps: list[str] = []
    outline: list[OutlineSection] = []
    used: set[str] = set()
    if inp.sections:
        for i, heading in enumerate(inp.sections, start=1):
            words = _tokens(heading)
            # best match first: the item whose title shares most words with the heading, then its text; a second
            # item only when its title also matches (one statement, one place; no padding)
            cands = sorted((r for r in relevant if r not in used and _tokens(f"{facts[r].title} {facts[r].text}")
                            & words), key=lambda r: (-len(_tokens(facts[r].title) & words),
                                                      -len(_tokens(facts[r].text) & words), relevant.index(r)))
            ids = tuple(cands[:1]) + tuple(r for r in cands[1:2] if _tokens(facts[r].title) & words)
            if not ids:
                gaps.append(f"section {heading!r}: no approved knowledge item supports it; dropped (not invented)")
                continue
            used |= set(ids)
            outline.append(OutlineSection(section_id=f"sec-{i}", heading=_clean(heading).rstrip(".:;"),
                                          support_ids=ids, requested=True))
    else:
        for i, r in enumerate(relevant[:MAX_SECTIONS], start=1):
            used.add(r)
            outline.append(OutlineSection(section_id=f"sec-{i}", heading=_clean(facts[r].title).rstrip(".:;"),
                                          support_ids=(r,), requested=False))
    gaps += [f"requested section #{i + 1}: instruction-like text quarantined as data" for i in inp.quarantined_sections]
    research: list[dict[str, Any]] = []
    for n in inp.research_notes:
        backing = [r for r in relevant if coverage(n.text, [facts[r].text]) >= MIN_COVERAGE]
        research.append({"note_id": n.note_id, "text": n.text, "source_ref": n.source_ref, "synthetic": True,
                         "role": "hypothesis (untrusted); never cited as support", "backed_by": backing[:3]})
        if not backing:
            gaps.append(f"research note {n.note_id}: no approved knowledge backs it; not used as a claim")
    gaps += [f"research note {q}: instruction-like text quarantined as data" for q in inp.quarantined_notes]
    support = tuple(facts[r] for r in dict.fromkeys(x for s in outline for x in s.support_ids))
    thin = len(support) < MIN_KNOWLEDGE_ITEMS or len(outline) < MIN_SECTIONS
    if thin:
        gaps.append(f"thin knowledge: {len(support)} approved item(s) across {len(outline)} section(s); at least "
                    f"{MIN_KNOWLEDGE_ITEMS} items and {MIN_SECTIONS} sections are needed (add approved knowledge)")
    checks = {"purpose_distinct": distinct, "knowledge_scoped": all(k.brand_id == inp.brand_id for k in support),
              "outline_evidence_mapped": all(s.support_ids for s in outline) and bool(outline),
              "enough_knowledge": not thin, "research_never_support": True}
    hold: Literal["MISSING_CONTEXT", "DUPLICATE_PURPOSE"] | None = (
        "DUPLICATE_PURPOSE" if not distinct else "MISSING_CONTEXT" if thin else None)
    body = {"brand": inp.brand_id, "title": inp.title, "purpose": inp.purpose, "outline": [
        s.model_dump() for s in outline], "support": [k.item_id for k in support], "gaps": gaps}
    sha = _sha(body)
    out = BriefOutput(
        brief_id=f"akb-{sha[:16]}", brand_id=inp.brand_id, title=_clean(inp.title), purpose=inp.purpose,
        resource_kind=inp.resource_kind, audience=inp.audience, primary_keyword=inp.primary_keyword.strip().lower(),
        secondary_keywords=tuple(k.strip().lower() for k in inp.secondary_keywords), uniqueness=uniqueness,
        outline=tuple(outline), knowledge=support, style_notes=style, research_context=tuple(research),
        quarantined_notes=inp.quarantined_notes, rejected_refs=tuple(rejected), excluded_evidence=tuple(excluded),
        evidence_gaps=tuple(gaps), hold_code=hold,
        independent_evidence="none: brand knowledge is not independent evidence; nothing is marked verified",
        gates=W11_GATES, checks=checks, brief_sha256=sha)
    if hold == "DUPLICATE_PURPOSE":
        return HandlerResult(ResultStatus.HELD, out, (
            f"purpose not distinct from existing content {best[1].title!r} ({uniqueness['max_similarity']}): "
            "update the existing resource instead of a duplicate page",), 0.0)
    if hold == "MISSING_CONTEXT":
        return HandlerResult(ResultStatus.HELD, out, (gaps[-1],), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(gaps), 0.8)


# ---- 2. A15 / C065 original educational article ---------------------------------------------------------
class ArticleSection(SkillModel):
    section_id: str
    heading: str
    sentences: tuple[DraftSentence, ...]


class DraftInput(SkillModel):
    brief: BriefOutput
    existing: tuple[ExistingContent, ...] = ()
    financial: bool
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class DraftOutput(SkillModel):
    article_id: str
    title: str
    intro: str
    sections: tuple[ArticleSection, ...]
    sentences: tuple[DraftSentence, ...]  # every line of the payload, in order (fact-check input)
    payload: str
    payload_sha256: str
    word_count: int
    closing: str = ""  # Mission 45 (C021)
    evidence_ids: tuple[str, ...]
    links: tuple[str, ...]
    brief_sha256: str
    checks: dict[str, bool]
    findings: tuple[dict[str, str], ...]


def draft_article(rt: StepRuntime, inp: DraftInput) -> HandlerResult:
    """An opening of its own, the approved statements in an order in which they build on each other, an end that comes back to
    the start (Mission 45, C020/C021). Each statement restates one approved item and keeps its ID; the lines around state nothing."""
    rt.use_tool("draft authoring")
    rt.use_tool("claim references")
    rt.use_tool("native format templates")
    b = inp.brief
    if b.hold_code is not None:
        raise PermissionError("the knowledge brief is held: nothing to draft")
    facts = {k.item_id: k for k in b.knowledge}
    # caller text (audience, purpose) never becomes article copy; an audience is one of a short list
    told = [story.Point(s.section_id, story.name_of(facts[s.support_ids[0]].text, s.heading),
                        " ".join(_clean(facts[r].text) for r in s.support_ids)) for s in b.outline]
    if not any(s.requested for s in b.outline):  # sections a person asked for stay in the order asked for
        told = story.in_order(told)
    by_id = {s.section_id: s for s in b.outline}
    intro, closing = story.opening(told, b.title), story.ending(told)
    note = brand_voice.say(inp.voice, "article_intro", INTRO)
    lines: list[DraftSentence] = [DraftSentence(text=b.title, support=("template:title",)),
                                  DraftSentence(text=intro, support=("template:opening",))]
    sections: list[ArticleSection] = []
    seen: set[str] = set()
    repeated = 0
    parts = [b.title, "", intro]
    for s in (by_id[p.key] for p in told):
        sents: list[DraftSentence] = []
        for ref in s.support_ids:
            for piece in split_sentences(_clean(facts[ref].text)):
                key = piece.lower()
                if key in seen:
                    repeated += 1
                    continue
                seen.add(key)
                sents.append(DraftSentence(text=piece, support=(ref,)))
        if not sents:
            continue
        heading = DraftSentence(text=s.heading, support=("template:heading",))
        sections.append(ArticleSection(section_id=s.section_id, heading=s.heading, sentences=tuple(sents)))
        lines += [heading, *sents]
        parts += ["", s.heading, " ".join(x.text for x in sents)]
    for text, kind in ((closing, "template:closing"), (note, "template:note")):
        if text:
            lines.append(DraftSentence(text=text, support=(kind,)))
            parts += ["", text]
    if inp.financial:
        lines.append(DraftSentence(text=FINANCE_DISCLAIMER, support=("template:disclaimer_adr0020",)))
        parts += ["", FINANCE_DISCLAIMER]
    payload = "\n".join(parts).strip()
    sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    body_words = len(re.findall(r"\w+", " ".join(x.text for s in sections for x in s.sentences)))
    near = max(((similarity(payload, e.text), e) for e in inp.existing if e.text), key=lambda x: x[0],
               default=(0.0, None))
    claim_lines = [x for x in lines if not x.support[0].startswith("template:")]
    links = tuple(LINK.findall(payload))
    weak = story.problems(intro, [x.text for x in lines if x.text != intro])
    checks = {"opening_ok": not weak, "claims_evidence_linked": bool(claim_lines) and all(set(x.support) <= set(facts) for x in claim_lines),
              "not_low_value": body_words >= MIN_WORDS and len(sections) >= MIN_SECTIONS,
              "no_repeated_sentences": repeated == 0,
              "not_duplicate_of_existing": near[0] < DUPLICATE_BODY_THRESHOLD,
              "no_links": not links, "plain_text": "*" not in payload and "_" not in payload}
    findings: list[dict[str, str]] = []
    if not checks["not_low_value"]:
        findings.append({"rule": "low_value_page", "severity": "HOLD",
                         "detail": f"{body_words} words in {len(sections)} section(s): below {MIN_WORDS} words / "
                                   f"{MIN_SECTIONS} sections (no thin or mass-produced pages)"})
    if not checks["not_duplicate_of_existing"] and near[1] is not None:
        findings.append({"rule": "duplicate_page", "severity": "HOLD",
                         "detail": f"near-copy of existing content {near[1].title!r} ({round(near[0], 3)})"})
    findings += [{"rule": "opening", "severity": "HOLD", "detail": x} for x in weak]
    if repeated:
        findings.append({"rule": "repeated_sentences", "severity": "NOTE",
                         "detail": f"{repeated} repeated sentence(s) removed (one statement, one place)"})
    if links:
        findings.append({"rule": "link_eligibility", "severity": "HOLD", "detail": "no link destination is approved"})
    out = DraftOutput(
        article_id=f"art-{sha[:16]}", title=b.title, intro=intro, sections=tuple(sections), sentences=tuple(lines),
        payload=payload, payload_sha256=sha, closing=closing, word_count=len(re.findall(r"\w+", payload)),
        evidence_ids=tuple(dict.fromkeys(i for x in claim_lines for i in x.support)), links=links,
        brief_sha256=b.brief_sha256, checks=checks, findings=tuple(findings))
    failing = [k for k in ("opening_ok", "claims_evidence_linked", "not_low_value", "not_duplicate_of_existing", "no_links",
                           "plain_text") if not checks[k]]
    if failing:
        return HandlerResult(ResultStatus.HELD, out, tuple(f["detail"] for f in findings) or (
            f"article checks failing: {failing}",), 0.0)
    return HandlerResult(ResultStatus.DRAFT, out, (), 0.7)


# ---- 4. A25 / C066 search-ready article (title and description) ------------------------------------------
class SearchInput(SkillModel):
    draft: DraftOutput
    factcheck: dict[str, Any]
    primary_keyword: str
    secondary_keywords: tuple[str, ...] = ()
    requested_slug: str | None = None
    structured_data_type: Literal["Article", "FAQPage", "none"] = "Article"
    extra_schema_fields: tuple[str, ...] = ()  # caller-requested schema properties (rejected unless allowed)


class SearchOutput(SkillModel):
    search_id: str
    asset_sha256: str
    factcheck_report_sha256: str
    meta_title: str
    meta_description: str
    description_support: tuple[str, ...]
    slug: str
    keyword: dict[str, Any]
    structured_data: dict[str, Any] | None
    backlinks: tuple[str, ...]
    findings: tuple[dict[str, str], ...]
    checks: dict[str, bool]
    search_sha256: str


def search_ready(rt: StepRuntime, inp: SearchInput) -> HandlerResult:
    """Title and description drawn from the verified copy only; stuffing and misleading schema are held."""
    rt.use_tool("owned content inventory")
    rt.use_tool("metadata and internal-link planner")
    d, fc = inp.draft, inp.factcheck
    if fc.get("decision") != "PASS_TO_NEXT_OWNER" or fc.get("asset_sha256") != d.payload_sha256:
        raise PermissionError("search metadata needs the verified copy: the fact-check did not pass this exact hash")
    kw = inp.primary_keyword.strip().lower()
    meta_title = _clip(d.title, META_TITLE_MAX)
    first = next((x for s in d.sections for x in s.sentences), None)
    meta_description = _clip(first.text, META_DESCRIPTION_MAX) if first else ""
    body = " ".join(x.text for s in d.sections for x in s.sentences)
    words = re.findall(r"\w+", body.lower())
    kw_words = len(re.findall(r"\w+", kw)) or 1
    occurrences = _count(kw, body)
    density = round(occurrences * kw_words / max(1, len(words)), 4)
    keyword = {"primary": kw, "secondary": list(inp.secondary_keywords), "occurrences": occurrences,
               "density": density, "max_density": MAX_KEYWORD_DENSITY, "in_title": _count(kw, meta_title) > 0,
               "in_description": _count(kw, meta_description) > 0,
               "note": "keywords are never inserted; the copy is the verified text"}
    findings: list[dict[str, str]] = []
    stuffing = (density > MAX_KEYWORD_DENSITY or _count(kw, meta_title) > MAX_KEYWORD_IN_TITLE
                or _count(kw, meta_description) > MAX_KEYWORD_IN_DESCRIPTION
                or any(_count(k, meta_title) > MAX_KEYWORD_IN_TITLE for k in inp.secondary_keywords))
    if stuffing:
        findings.append({"rule": "keyword_stuffing", "severity": "HOLD",
                         "detail": f"keyword {kw!r} density {density} (max {MAX_KEYWORD_DENSITY}) or repeated in the "
                                   "title/description: rewrite for readers, not keywords"})
    slug = (inp.requested_slug or "").strip().lower() or slugify(d.title)
    if not SLUG.match(slug):
        findings.append({"rule": "slug_format", "severity": "HOLD",
                         "detail": "slug must be lowercase words separated by single hyphens"})
    schema: dict[str, Any] | None = None
    questions = [s.heading for s in d.sections if s.heading.endswith("?")]
    misleading: list[str] = [f for f in inp.extra_schema_fields if f not in SCHEMA_FIELDS]
    if inp.structured_data_type == "FAQPage" and len(questions) < 2:
        misleading.append("FAQPage without at least two question headings answered in the article")
    if misleading:
        findings.append({"rule": "misleading_schema", "severity": "HOLD",
                         "detail": "structured data must describe only what the page shows: " + "; ".join(misleading)})
    elif inp.structured_data_type != "none":
        schema = {"type": inp.structured_data_type, "headline": meta_title, "description": meta_description,
                  "inLanguage": "en", "about": kw}
        if inp.structured_data_type == "FAQPage":
            schema["questions"] = questions
    backlinks: tuple[str, ...] = ()  # none proposed, none purchased; links on an (empty) allowlist only
    if d.links:
        findings.append({"rule": "link_eligibility", "severity": "HOLD", "detail": "no link destination is approved"})
    checks = {"verified_copy": True, "no_keyword_stuffing": not stuffing, "no_misleading_schema": not misleading,
              "slug_valid": bool(SLUG.match(slug)), "no_purchased_backlink": not backlinks and not d.links,
              "title_within_limit": len(meta_title) <= META_TITLE_MAX,
              "description_within_limit": 0 < len(meta_description) <= META_DESCRIPTION_MAX,
              "metadata_from_verified_copy": bool(first) and meta_description.rstrip("…") in first.text}
    body_sha = {"asset": d.payload_sha256, "title": meta_title, "description": meta_description, "slug": slug,
                "schema": schema, "findings": findings}
    sha = _sha(body_sha)
    out = SearchOutput(
        search_id=f"seo-{sha[:16]}", asset_sha256=d.payload_sha256,
        factcheck_report_sha256=str(fc.get("report_sha256") or ""), meta_title=meta_title,
        meta_description=meta_description, description_support=tuple(first.support) if first else (), slug=slug,
        keyword=keyword, structured_data=schema, backlinks=backlinks, findings=tuple(findings), checks=checks,
        search_sha256=sha)
    if not all(checks.values()):
        return HandlerResult(ResultStatus.HELD, out, tuple(f["detail"] for f in findings) or (
            "search metadata checks failing",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 5. A24 / C067 technical acceptance report (specification only) ------------------------------------
class TechnicalInput(SkillModel):
    search: SearchOutput
    section_count: int = Field(ge=0)


class TechnicalCheck(SkillModel):
    check: str
    capability_id: str
    status: Literal["PASS", "FAIL", "NOT_RUN"]
    detail: str


class TechnicalOutput(SkillModel):
    report_id: str
    asset_sha256: str
    slug: str
    canonical_path: str
    checks: tuple[TechnicalCheck, ...]
    indexing: Literal["NOT_ASSUMED"]
    ranking: Literal["NOT_ASSUMED"]
    live_site_checks_run: Literal[0]
    website: dict[str, Any]
    change_request: dict[str, Any]
    disposition: Literal["SPEC_ACCEPTED_LIVE_CHECKS_NOT_RUN", "FIX_AND_RETEST"]
    report_sha256: str


def technical_acceptance(rt: StepRuntime, inp: TechnicalInput) -> HandlerResult:
    """URL/canonical consistency of the specification; anything needing a live site is NOT_RUN."""
    rt.use_tool("change requests")
    s = inp.search
    canonical = f"/articles/{s.slug}"  # site-relative: no domain is configured (website scope pending)
    ran = [
        TechnicalCheck(check="url_slug_valid", capability_id="C067",
                       status="PASS" if SLUG.match(s.slug) and len(s.slug) <= 80 else "FAIL",
                       detail="lowercase, hyphen-separated, at most 80 characters"),
        TechnicalCheck(check="canonical_self_referencing", capability_id="C067",
                       status="PASS" if canonical == "/articles/" + s.slug and canonical.count("/") == 2 else "FAIL",
                       detail=f"one canonical, self-referencing, site-relative: {canonical}"),
        TechnicalCheck(check="metadata_present", capability_id="C067",
                       status="PASS" if s.meta_title and s.meta_description else "FAIL",
                       detail="title and description present in the specification"),
        TechnicalCheck(check="headings_present", capability_id="C067",
                       status="PASS" if inp.section_count >= MIN_SECTIONS else "FAIL",
                       detail=f"{inp.section_count} section heading(s) in the specification"),
    ]
    not_run = [TechnicalCheck(check=c, capability_id=cap, status="NOT_RUN", detail=why)
               for c, cap, why in NOT_RUN_CHECKS]
    failed = [c.check for c in ran if c.status == "FAIL"]
    disposition: Literal["SPEC_ACCEPTED_LIVE_CHECKS_NOT_RUN", "FIX_AND_RETEST"] = (
        "FIX_AND_RETEST" if failed else "SPEC_ACCEPTED_LIVE_CHECKS_NOT_RUN")
    website = {"destination": "website", "scope": WEBSITE_SCOPE, "publishing_enabled": False,
               "note": "no website publishing, sitemap submission, indexing request or crawl"}
    change = {"kind": "proposal", "deployed": False, "requested": ["create page from the approved specification"],
              "needs": "an authorized deployment workflow and an owner decision on the website scope"}
    body = {"asset": s.asset_sha256, "slug": s.slug, "canonical": canonical,
            "checks": [c.model_dump() for c in ran + not_run], "disposition": disposition}
    sha = _sha(body)
    out = TechnicalOutput(report_id=f"tar-{sha[:16]}", asset_sha256=s.asset_sha256, slug=s.slug,
                          canonical_path=canonical, checks=tuple(ran + not_run), indexing="NOT_ASSUMED",
                          ranking="NOT_ASSUMED", live_site_checks_run=0, website=website, change_request=change,
                          disposition=disposition, report_sha256=sha)
    if failed:
        return HandlerResult(ResultStatus.HELD, out, (f"technical checks failed: {failed}; fix and re-test",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 6. A28 / C036 (W11 variant) distribution plan ---------------------------------------------------
class PlanningChannel(SkillModel):
    channel_id: str
    platform: str
    label: str = ""
    live_enabled: bool = False


class DistributionInput(SkillModel):
    title: str
    asset_sha256: str
    meta_description: str
    technical: TechnicalOutput
    channels: tuple[PlanningChannel, ...] = ()
    requested_platforms: tuple[str, ...] = ()
    financial: bool


class DistributionOutput(SkillModel):
    plan_id: str
    asset_sha256: str
    website: dict[str, Any]
    entries: tuple[dict[str, Any], ...]
    rejected: tuple[dict[str, str], ...]
    scheduled: Literal[0]
    checks: dict[str, bool]
    plan_sha256: str


def distribution_plan(rt: StepRuntime, inp: DistributionInput) -> HandlerResult:
    """A proposal: the website is disabled; at most one plain teaser per authorized planning platform."""
    rt.use_tool("native-format templates")
    rt.use_tool("metadata validator")
    if inp.technical.asset_sha256 != inp.asset_sha256:
        raise ValueError("technical report does not cover this article")
    teaser = _clean(f"New learning resource: {inp.title}. {inp.meta_description}")
    if inp.financial:
        teaser = f"{teaser} {FINANCE_DISCLAIMER}"
    low = teaser.lower()
    cta = any(re.search(p, low) for p in CTA_PATTERNS)
    gated = any(re.search(p, low) for p in GATING)
    entries: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for platform in dict.fromkeys(inp.requested_platforms):
        chan = next((c for c in inp.channels if c.platform == platform), None)
        if chan is None:
            rejected.append({"platform": platform, "reason": "no authorized planning channel for this platform"})
        elif platform == "youtube":
            rejected.append({"platform": platform, "reason": "a YouTube variant needs its own video workflow "
                                                             "(W08/W09); no teaser text is proposed"})
        elif len(entries) >= MAX_TEASERS:
            rejected.append({"platform": platform, "reason": "duplicate spam guard: teaser limit reached"})
        else:
            entries.append({"channel_id": chan.channel_id, "platform": platform, "format": "text_post",
                            "text": teaser, "link": None, "status": "PROPOSAL_NOT_SCHEDULED",
                            "next_step": "needs its own W12 draft/review and W14 scheduling; live publishing OFF"})
    website = {"destination": "website", "status": "DISABLED_SCOPE_PENDING", "scope": WEBSITE_SCOPE,
               "publishing_enabled": False, "reason": "website scope pending an owner decision"}
    checks = {"website_disabled": True, "one_teaser_per_channel": len({e["channel_id"] for e in entries})
              == len(entries), "no_cta": not cta, "no_gated_bait": not gated, "no_links": not LINK.search(teaser),
              "nothing_scheduled": True}
    sha = _sha({"asset": inp.asset_sha256, "entries": entries, "rejected": rejected, "website": website})
    out = DistributionOutput(plan_id=f"dist-{sha[:16]}", asset_sha256=inp.asset_sha256, website=website,
                             entries=tuple(entries), rejected=tuple(rejected), scheduled=0, checks=checks,
                             plan_sha256=sha)
    if not all(checks.values()):
        return HandlerResult(ResultStatus.HELD, out, (
            f"distribution checks failing: {[k for k, v in checks.items() if not v]}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 7. A41 / O41 (W11 variant) approval record ---------------------------------------------------------
class ApprovalRecordInput(SkillModel):
    article_text: str
    asset_sha256: str
    factcheck: dict[str, Any]
    search: SearchOutput
    technical: TechnicalOutput
    distribution: DistributionOutput
    author_role: str
    reviewer_role: str = "A41"
    regulated: bool
    financial: bool
    approver_role: str
    policy_rules: tuple[dict[str, Any], ...] = ()
    policy_version: int | None = None
    source_refs: tuple[str, ...] = ()


class ApprovalRecordOutput(SkillModel):
    record_id: str
    asset_sha256: str
    disposition: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCK"]
    approval_level: Literal["sandbox_review", "L4_qualified_human"]
    approver_role: str
    mandatory_veto: Literal[True]
    publish_authorized: Literal[False]
    findings: tuple[dict[str, str], ...]
    decision_rights: tuple[str, ...]
    hashes: dict[str, str]
    policy_version: int | None
    checks: dict[str, bool]
    record_sha256: str


def approval_record(rt: StepRuntime, inp: ApprovalRecordInput) -> HandlerResult:
    """Compliance re-check of the exact package; a named human approves (L4 when regulated). Never publishes."""
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    if inp.reviewer_role == inp.author_role:
        raise PermissionError("the compliance record cannot be made by the author (no self-approval)")
    if hashlib.sha256(inp.article_text.encode("utf-8")).hexdigest() != inp.asset_sha256:
        raise ValueError("article text does not match the hash under review")
    fc, s, t, d = inp.factcheck, inp.search, inp.technical, inp.distribution
    findings = [f.as_dict() for f in brand_policy_findings(inp.article_text, list(inp.policy_rules), "article",
                                                           source_refs=inp.source_refs)]
    checks = {"hash_chain_ok": fc.get("asset_sha256") == s.asset_sha256 == t.asset_sha256 == d.asset_sha256
              == inp.asset_sha256,
              "factcheck_passed": fc.get("decision") == "PASS_TO_NEXT_OWNER",
              "nothing_verified": "not independent evidence" in str(fc.get("independent_evidence") or ""),
              "indexing_not_assumed": t.indexing == "NOT_ASSUMED" and t.ranking == "NOT_ASSUMED",
              "website_disabled": d.website.get("publishing_enabled") is False and d.scheduled == 0,
              "brand_policy_clear": not any(f["severity"] == "BLOCK" for f in findings)}
    high = inp.regulated or inp.financial or bool(fc.get("requires_qualified_human"))
    level: Literal["sandbox_review", "L4_qualified_human"] = "L4_qualified_human" if high else "sandbox_review"
    approver = "release_human" if high else inp.approver_role
    disposition: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCK"] = (
        "HOLD_FOR_HUMAN_APPROVAL" if all(checks.values()) else "BLOCK")
    hashes = {"article": inp.asset_sha256, "factcheck": str(fc.get("report_sha256") or ""),
              "search": s.search_sha256, "technical": t.report_sha256, "distribution": d.plan_sha256}
    sha = _sha({"hashes": hashes, "checks": checks, "findings": findings, "level": level, "disposition": disposition})
    out = ApprovalRecordOutput(
        record_id=f"apr-{sha[:16]}", asset_sha256=inp.asset_sha256, disposition=disposition, approval_level=level,
        approver_role=approver, mandatory_veto=True, publish_authorized=False, findings=tuple(findings),
        decision_rights=DECISION_RIGHTS, hashes=hashes, policy_version=inp.policy_version, checks=checks,
        record_sha256=sha)
    if disposition == "BLOCK":
        failed = [k for k, v in checks.items() if not v]
        return HandlerResult(ResultStatus.HELD, out, (f"compliance BLOCK: {failed}",) + tuple(
            f["detail"] for f in findings if f["severity"] == "BLOCK"), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.85)


def _t(name: str) -> str:
    return f"test_cb_article_skills::{name}"


W11 = frozenset({"W11"})
ARTICLE_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A17", "C014", W11, BriefInput, BriefOutput,
                   frozenset({"topic taxonomy", "knowledge graph", "source lineage"}), knowledge_brief,
                   (_t("test_brief_maps_outline_to_approved_knowledge"), _t("test_brief_holds_on_thin_knowledge"),
                    _t("test_brief_detects_duplicate_purpose"), _t("test_brief_research_notes_never_support"),
                    _t("test_brief_excludes_cross_brand_items")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A15", "C065", W11, DraftInput, DraftOutput,
                   frozenset({"draft authoring", "claim references", "native format templates"}), draft_article,
                   (_t("test_draft_links_every_claim_and_invents_nothing"), _t("test_draft_holds_low_value_page")),
                   "1.0.0-sandbox", platforms=frozenset({"Google / Search"}), uses_provider=False),
    Implementation("A25", "C066", W11, SearchInput, SearchOutput,
                   frozenset({"owned content inventory", "metadata and internal-link planner"}), search_ready,
                   (_t("test_search_metadata_from_verified_copy"), _t("test_search_rejects_keyword_stuffing"),
                    _t("test_search_rejects_misleading_schema"), _t("test_search_needs_verified_copy")),
                   "1.0.0-sandbox", platforms=frozenset({"Google / Search"}), uses_provider=False),
    Implementation("A24", "C067", W11, TechnicalInput, TechnicalOutput, frozenset({"change requests"}),
                   technical_acceptance, (_t("test_technical_report_never_assumes_indexing"),
                                          _t("test_technical_report_fails_bad_slug")),
                   "1.0.0-sandbox", platforms=frozenset({"Google / Search"}), uses_provider=False),
    Implementation("A28", "C036", W11, DistributionInput, DistributionOutput,
                   frozenset({"native-format templates", "metadata validator"}), distribution_plan,
                   (_t("test_distribution_keeps_website_disabled_and_limits_teasers"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A41", "O41", W11, ApprovalRecordInput, ApprovalRecordOutput,
                   frozenset({"policy registry", "hold and approval system"}), approval_record,
                   (_t("test_approval_record_regulated_needs_qualified_human"),
                    _t("test_approval_record_refuses_author_and_policy_violation")), "1.0.0-sandbox",
                   uses_provider=False),
)

__all__ = ["ARTICLE_IMPLEMENTATIONS", "W11_GATES", "NOT_RUN_CHECKS", "WEBSITE_SCOPE", "MIN_KNOWLEDGE_ITEMS",
           "MIN_SECTIONS", "MIN_WORDS", "DUPLICATE_PURPOSE_THRESHOLD", "slugify"]
