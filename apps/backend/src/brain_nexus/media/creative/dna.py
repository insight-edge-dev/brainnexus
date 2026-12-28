"""Creative DNA library (OP-07; Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

Structured, original-safe insights from the brand's eligible research references. Deterministic over metadata already
stored in ``research_items`` / ``research_sources`` (no fetch, no model): a reference is eligible only when its source
has a recorded permission basis, neither the source nor the item is revoked, the item is not quarantined or archived,
and its text passes the instruction screen. Each eligible reference yields one profile with twelve dimensions
(composition, hierarchy, typography, colour system, density, illustration style, thumbnail pattern, storytelling,
hooks, pacing, editing pattern, brand consistency). A dimension is filled only from

* a recorded observation in ``extracted_data.creative`` (a controlled vocabulary; free text is ignored),
* a definitional derivation from stored numbers (cuts per minute -> pacing, words per slide -> density, the hue
  buckets and contrast of a recorded palette -> colour system), or
* the shape of the title (question, number-led, how-to, myth, comparison) -> hook pattern / storytelling;

anything else is ``not_reported``. A profile never stores the reference's text, URL, colours, logo or media: only
vocabulary values, numbers it derived and salted hashes of normalised five-word shingles (``text_fingerprint``), which
let QC detect verbatim reuse without keeping the text. Every insight keeps its provenance (reference id, source id,
permission basis, the metadata field it came from). Profiles are stored per tenant and brand under FORCE RLS
(``creative_dna_profiles``, migration 0043); revocation is honoured at read time (a profile of a revoked source or
item is listed with that status and never used for a brief).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.core import ai_use
from brain_nexus.media.creative import LANE
from brain_nexus.media.creative.palette import contrast, hue_bucket

ANALYZER = "bn.creative_dna.v1"
DIMENSIONS = ("composition", "hierarchy", "typography", "colour_system", "density", "illustration_style",
              "thumbnail_pattern", "storytelling", "hooks", "pacing", "editing_pattern", "brand_consistency")
VOCAB: dict[str, tuple[str, ...]] = {
    "composition": ("split", "centered", "grid", "full_bleed", "data_led", "text_only", "layered"),
    "hierarchy": ("headline_first", "figure_first", "image_first", "question_first"),
    "typography": ("bold_sans", "serif_editorial", "condensed", "mixed", "rounded"),
    "colour_system": ("brand_dominant", "monochrome", "duotone", "multicolour", "high_contrast", "pastel"),
    "density": ("low", "medium", "high"),
    "illustration_style": ("flat_vector", "abstract_geometric", "isometric", "photographic", "3d", "hand_drawn",
                           "none"),
    "thumbnail_pattern": ("big_number", "question_text", "before_after", "text_only", "object_closeup",
                          "face_and_text"),
    "storytelling": ("problem_solution", "myth_fact", "listicle", "story", "explainer", "comparison"),
    "hooks": ("question", "number_led", "how_to", "myth", "contrast", "warning", "statement"),
    "pacing": ("fast", "medium", "slow"),
    "editing_pattern": ("kinetic_type", "b_roll", "static_slides", "talking_head", "jump_cuts", "screen_record"),
    "brand_consistency": ("strong", "moderate", "weak"),
}
# design direction a dimension value suggests (families of ``design.LAYOUTS``); used only to bias a batch
FAMILY_HINTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("composition", "data_led"): ("data_hero", "timeline_flow"), ("composition", "grid"): ("framework_grid",),
    ("composition", "split"): ("editorial_split", "comparison_split"),
    ("composition", "text_only"): ("typographic_poster",), ("composition", "centered"): ("typographic_poster",),
    ("hierarchy", "figure_first"): ("data_hero",), ("hierarchy", "question_first"): ("typographic_poster",),
    ("storytelling", "myth_fact"): ("myth_fact",), ("storytelling", "listicle"): ("checklist_card",
                                                                                  "framework_grid"),
    ("storytelling", "comparison"): ("comparison_split",), ("storytelling", "explainer"): ("editorial_split",
                                                                                          "framework_grid"),
    ("storytelling", "story"): ("timeline_flow", "editorial_split"),
    ("storytelling", "problem_solution"): ("editorial_split", "comparison_split"),
    ("thumbnail_pattern", "big_number"): ("data_hero",), ("thumbnail_pattern", "question_text"):
        ("typographic_poster",), ("thumbnail_pattern", "before_after"): ("comparison_split",),
}
SHINGLE = 5
FINGERPRINT_MAX = 400
Status = Literal["recorded", "derived", "not_reported"]


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DnaInsight(_M):
    dimension: str
    value: str
    status: Status
    basis: str  # the metadata field it came from, or "not reported"
    detail: dict[str, float | int | str] = {}


class Reference(_M):
    """What the analysis may read (from ``research_items`` + ``research_sources``; title/content are untrusted and
    only measured, never stored)."""
    reference_id: str
    source_id: str | None
    permission_basis: str | None
    source_status: str | None
    item_status: str
    revoked: bool
    synthetic: bool
    platform: str
    observed_on: str
    title: str = ""
    content: str = ""
    extracted: dict[str, Any] = {}
    for_ai: bool = False  # a person recorded that AI may read the source (``core.ai_use``)


class Eligibility(_M):
    reference_id: str
    eligible: bool
    reasons: tuple[str, ...]


class DnaProfile(_M):
    profile_id: str
    reference_id: str
    source_id: str
    permission_basis: str
    analyzer: str = ANALYZER
    label: str = LANE
    insights: dict[str, DnaInsight]
    text_fingerprint: tuple[str, ...]
    provenance: dict[str, Any]
    synthetic: bool
    analysis_sha256: str = ""


def _canon(o: Any) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def shingles(text: str, *, salt: str, n: int = SHINGLE) -> set[str]:
    """Salted hashes of normalised n-word shingles (irreversible; equal phrases give equal hashes)."""
    w = _norm_words(text)
    return {hashlib.sha256(f"{salt}|{' '.join(w[i:i + n])}".encode()).hexdigest()[:20]
            for i in range(max(0, len(w) - n + 1))}


def eligibility(ref: Reference) -> Eligibility:
    from brain_nexus.agents.central_brain.intelligence_hub import _screened

    reasons: list[str] = []
    if not ref.permission_basis:
        reasons.append("no permission basis recorded on the source")
    if not ref.for_ai:
        reasons.append("nobody recorded that AI may read this source")
    if ref.source_id is None:
        reasons.append("no research source")
    if ref.source_status == "revoked":
        reasons.append("source revoked")
    if ref.revoked:
        reasons.append("reference revoked")
    if ref.item_status in ("quarantined", "archived"):
        reasons.append(f"reference {ref.item_status}")
    if _screened(ref.title, ref.content):
        reasons.append("instruction-like text (screened)")
    return Eligibility(reference_id=ref.reference_id, eligible=not reasons, reasons=tuple(reasons))


def _num(d: dict[str, Any], k: str) -> float | None:
    v = d.get(k)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def _title_hook(title: str) -> tuple[str, str] | None:
    t = title.strip().lower()
    if not t:
        return None
    if t.endswith("?"):
        return "question", "question_first"
    if re.match(r"^\d", t):
        return "number_led", "listicle"
    if t.startswith("how to") or t.startswith("how "):
        return "how_to", "explainer"
    if re.search(r"\bmyths?\b", t):
        return "myth", "myth_fact"
    if re.search(r"\b(vs\.?|versus)\b", t):
        return "contrast", "comparison"
    if re.search(r"\b(mistakes?|avoid|warning)\b", t):
        return "warning", "problem_solution"
    return "statement", ""


def analyse(ref: Reference, *, tenant_id: str, brand_id: str) -> DnaProfile:
    """One profile for one ELIGIBLE reference (the caller checks ``eligibility`` first)."""
    el = eligibility(ref)
    if not el.eligible:
        raise ValueError(f"REFERENCE_NOT_ELIGIBLE: {', '.join(el.reasons)}")
    obs = ref.extracted.get("creative") if isinstance(ref.extracted.get("creative"), dict) else {}
    ins: dict[str, DnaInsight] = {}
    for dim in DIMENSIONS:  # 1) recorded observations in the controlled vocabulary
        v = obs.get(dim)
        if isinstance(v, str) and v in VOCAB[dim]:
            ins[dim] = DnaInsight(dimension=dim, value=v, status="recorded", basis=f"extracted_data.creative.{dim}")
    ed = ref.extracted
    dur, cuts = _num(ed, "duration_s"), _num(ed, "scene_count") or _num(ed, "cut_count")
    if "pacing" not in ins and dur and cuts and dur > 0:  # 2) definitional derivations from stored numbers
        cpm = cuts / (dur / 60.0)
        ins["pacing"] = DnaInsight(dimension="pacing", value="fast" if cpm > 20 else "medium" if cpm >= 8 else "slow",
                                   status="derived", basis="extracted_data.duration_s+scene_count",
                                   detail={"cuts_per_minute": round(cpm, 2)})
    words, slides = _num(ed, "word_count"), _num(ed, "slide_count")
    if "density" not in ins and words is not None and slides:
        wps = words / slides
        ins["density"] = DnaInsight(dimension="density", value="low" if wps < 25 else "medium" if wps <= 60
                                    else "high", status="derived", basis="extracted_data.word_count+slide_count",
                                    detail={"words_per_slide": round(wps, 1)})
    pal = [c for c in (ed.get("palette") or []) if isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c)][:8]
    if "colour_system" not in ins and len(pal) >= 2:
        hues = {hue_bucket(c) for c in pal}
        best = max(contrast(a, b) for a in pal for b in pal)
        val = "high_contrast" if best >= 7 and len(hues) <= 2 else "monochrome" if len(hues) == 1 else \
            "duotone" if len(hues) == 2 else "multicolour"
        ins["colour_system"] = DnaInsight(dimension="colour_system", value=val, status="derived",
                                          basis="extracted_data.palette (hue buckets, contrast)",
                                          detail={"hue_buckets": len(hues), "max_contrast": round(best, 2)})
    th = _title_hook(ref.title)  # 3) the shape of the title (never the words)
    if th:
        hook, story = th
        if "hooks" not in ins:
            ins["hooks"] = DnaInsight(dimension="hooks", value=hook, status="derived", basis="title shape")
        if story in VOCAB["storytelling"] and "storytelling" not in ins:
            ins["storytelling"] = DnaInsight(dimension="storytelling", value=story, status="derived",
                                             basis="title shape")
        if story == "question_first" and "hierarchy" not in ins:
            ins["hierarchy"] = DnaInsight(dimension="hierarchy", value="question_first", status="derived",
                                          basis="title shape")
    for dim in DIMENSIONS:
        ins.setdefault(dim, DnaInsight(dimension=dim, value="not_reported", status="not_reported",
                                       basis="not reported"))
    salt = f"{tenant_id}|{brand_id}"
    fp = sorted(shingles(f"{ref.title}\n{ref.content}", salt=salt))[:FINGERPRINT_MAX]
    prov = {"reference_id": ref.reference_id, "source_id": ref.source_id, "permission_basis": ref.permission_basis,
            "observed_on": ref.observed_on, "platform": ref.platform, "analyzer": ANALYZER,
            "fields_used": sorted({i.basis for i in ins.values() if i.status != "not_reported"}),
            "stored": "vocabulary values, derived numbers and salted shingle hashes only; no text, URL, colour, "
                      "logo or media of the reference"}
    body = {"reference_id": ref.reference_id, "insights": {k: v.model_dump() for k, v in ins.items()},
            "fingerprint": fp, "analyzer": ANALYZER}
    sha = hashlib.sha256(_canon(body).encode()).hexdigest()
    pid = "dna-" + hashlib.sha256(f"{tenant_id}|{brand_id}|{ref.reference_id}|{sha}".encode()).hexdigest()[:16]
    return DnaProfile(profile_id=pid, reference_id=ref.reference_id, source_id=str(ref.source_id),
                      permission_basis=str(ref.permission_basis), insights=ins, text_fingerprint=tuple(fp),
                      provenance=prov, synthetic=ref.synthetic, analysis_sha256=sha)


def hints(profiles: list[DnaProfile]) -> dict[str, Any]:
    """Brief hints from ACTIVE profiles: the most supported layout families plus the insight refs used."""
    votes: Counter[str] = Counter()
    refs: list[str] = []
    notes: list[str] = []
    for p in profiles:
        for dim, i in sorted(p.insights.items()):
            fams = FAMILY_HINTS.get((dim, i.value))
            if fams and i.status != "not_reported":
                votes.update(fams)
                refs.append(f"dna:{p.profile_id}:{dim}")
                notes.append(f"{dim}={i.value} ({i.status}, {p.reference_id})")
    top = [f for f, _ in sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))][:4]
    return {"preferred_families": top, "refs": refs[:12], "notes": notes[:12],
            "profiles": [p.profile_id for p in profiles][:40]}


def originality(output_text: str, profiles: list[DnaProfile], *, tenant_id: str, brand_id: str) -> dict[str, Any]:
    """Verbatim reuse check: shingles of the output against the references' stored fingerprints."""
    out = shingles(output_text, salt=f"{tenant_id}|{brand_id}")
    hits = []
    for p in profiles:
        common = out & set(p.text_fingerprint)
        if common:
            hits.append({"profile_id": p.profile_id, "reference_id": p.reference_id, "shared_shingles": len(common)})
    return {"checked_profiles": len(profiles), "shingle_words": SHINGLE, "hits": hits, "ok": not hits}


# ---- storage (tenant/brand scoped; FORCE RLS) --------------------------------------------------------------------
_REF_SQL = (
    "SELECT i.item_id, i.item_type, COALESCE(i.title, '') AS title, COALESCE(i.content, '') AS content, "
    "i.extracted_data, i.processing_status, i.revoked_at, i.synthetic, "
    "COALESCE(i.published_at, i.collected_at, i.created_at) AS at, s.source_id, s.status AS source_status, "
    f"s.permission_basis, s.source_type, {ai_use.RESEARCH} AS for_ai "
    "FROM research_items i LEFT JOIN research_sources s ON s.source_id = i.source_id "
    "AND s.tenant_id = i.tenant_id AND s.brand_id = i.brand_id "
    "WHERE i.tenant_id = :t AND i.brand_id = :b ORDER BY at DESC, i.item_id LIMIT :lim")


def _ed(v: Any) -> dict[str, Any]:
    if isinstance(v, str):
        v = json.loads(v)
    return v if isinstance(v, dict) else {}


def load_references(db: Any, tenant_id: str, brand_id: str, *, limit: int = 40) -> list[Reference]:
    from sqlalchemy import text

    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(_REF_SQL), {"t": tenant_id, "b": brand_id, "lim": limit}).mappings().all()
    out = []
    for r in rows:
        out.append(Reference(
            reference_id=f"research:{r['item_id']}", source_id=str(r["source_id"]) if r["source_id"] else None,
            permission_basis=r["permission_basis"], source_status=r["source_status"],
            item_status=r["processing_status"], revoked=r["revoked_at"] is not None, synthetic=bool(r["synthetic"]),
            platform=str(r["source_type"] or "manual"), observed_on=r["at"].date().isoformat(), title=r["title"],
            content=r["content"], extracted=_ed(r["extracted_data"]), for_ai=bool(r["for_ai"])))
    return out


def analyse_brand(db: Any, tenant_id: str, brand_id: str, *, created_by: str, limit: int = 40) -> dict[str, Any]:
    """Analyse the brand's recent references; store one profile per eligible reference (idempotent)."""
    from sqlalchemy import text

    refs = load_references(db, tenant_id, brand_id, limit=limit)
    stored, existing, skipped = [], [], []
    for ref in refs:
        el = eligibility(ref)
        if not el.eligible:
            skipped.append({"reference_id": ref.reference_id, "reasons": list(el.reasons)})
            continue
        p = analyse(ref, tenant_id=tenant_id, brand_id=brand_id)
        with db.scoped(tenant_id, brand_id) as conn:
            res = conn.execute(text(
                "INSERT INTO creative_dna_profiles (profile_id, tenant_id, brand_id, source_id, reference_id, "
                "permission_basis, analyzer, insights, provenance, analysis_sha256, synthetic, created_by) VALUES "
                "(:p, :t, :b, :s, :r, :pb, :an, CAST(:ins AS jsonb), CAST(:prov AS jsonb), :sha, :syn, :by) "
                "ON CONFLICT (tenant_id, brand_id, reference_id, analysis_sha256) DO NOTHING"),
                {"p": p.profile_id, "t": tenant_id, "b": brand_id, "s": uuid.UUID(p.source_id),
                 "r": p.reference_id, "pb": p.permission_basis, "an": ANALYZER,
                 "ins": _canon({"insights": {k: v.model_dump() for k, v in p.insights.items()},
                                "text_fingerprint": list(p.text_fingerprint)}),
                 "prov": _canon(p.provenance), "sha": p.analysis_sha256, "syn": p.synthetic, "by": created_by[:200]})
        (stored if res.rowcount else existing).append(p.profile_id)
    return {"label": LANE, "analyzer": ANALYZER, "references": len(refs), "stored": stored, "existing": existing,
            "ineligible": skipped, "fetch": "none (stored metadata only)"}


def library(db: Any, tenant_id: str, brand_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
    """Every stored profile with its read-time status (ACTIVE | SOURCE_REVOKED | REFERENCE_REVOKED |
    REFERENCE_UNAVAILABLE | AI_USE_NOT_ALLOWED). Only ACTIVE profiles may inform a brief."""
    from sqlalchemy import text

    from brain_nexus.core.contracts import format_utc

    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT p.profile_id, p.reference_id, p.source_id, p.permission_basis, p.analyzer, p.insights, "
            "p.provenance, p.analysis_sha256, p.synthetic, p.created_by, p.created_at, s.status AS source_status, "
            f"i.item_id IS NOT NULL AS item_present, i.revoked_at, i.processing_status, {ai_use.RESEARCH} AS for_ai "
            "FROM creative_dna_profiles p "
            "LEFT JOIN research_sources s ON s.source_id = p.source_id AND s.tenant_id = p.tenant_id "
            "AND s.brand_id = p.brand_id "
            "LEFT JOIN research_items i ON ('research:' || i.item_id::text) = p.reference_id "
            "AND i.tenant_id = p.tenant_id AND i.brand_id = p.brand_id "
            "WHERE p.tenant_id = :t AND p.brand_id = :b ORDER BY p.created_at DESC, p.profile_id LIMIT :lim"),
            {"t": tenant_id, "b": brand_id, "lim": limit}).mappings().all()
    out = []
    for r in rows:
        if r["source_status"] == "revoked" or r["source_status"] is None:
            status = "SOURCE_REVOKED" if r["source_status"] == "revoked" else "REFERENCE_UNAVAILABLE"
        elif not r["item_present"]:
            status = "REFERENCE_UNAVAILABLE"
        elif r["revoked_at"] is not None or r["processing_status"] in ("quarantined", "archived"):
            status = "REFERENCE_REVOKED"
        elif not r["for_ai"]:
            status = "AI_USE_NOT_ALLOWED"
        else:
            status = "ACTIVE"
        body = _ed(r["insights"])
        out.append({"profile_id": r["profile_id"], "reference_id": r["reference_id"],
                    "source_id": str(r["source_id"]), "permission_basis": r["permission_basis"],
                    "analyzer": r["analyzer"], "insights": body.get("insights", {}),
                    "text_fingerprint_size": len(body.get("text_fingerprint", [])),
                    "provenance": _ed(r["provenance"]), "analysis_sha256": r["analysis_sha256"],
                    "synthetic": bool(r["synthetic"]), "created_by": r["created_by"],
                    "created_at": format_utc(r["created_at"]), "status": status, "usable": status == "ACTIVE"})
    return out


def active_profiles(db: Any, tenant_id: str, brand_id: str) -> list[DnaProfile]:
    """Profiles that may inform a brief: ACTIVE only (source and reference still eligible)."""
    keep = {x["profile_id"] for x in library(db, tenant_id, brand_id) if x["usable"]}
    return stored_profiles(db, tenant_id, brand_id, ids=keep) if keep else []


def stored_profiles(db: Any, tenant_id: str, brand_id: str, *, ids: set[str] | None = None) -> list[DnaProfile]:
    """Every stored profile of the brand whatever its status (the copy check compares outputs with revoked references
    too: a revoked source must not be copied either). ``ids`` narrows the set."""
    from sqlalchemy import text

    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT profile_id, reference_id, source_id, permission_basis, insights, provenance, analysis_sha256, "
            "synthetic FROM creative_dna_profiles WHERE tenant_id = :t AND brand_id = :b"
            + (" AND profile_id = ANY(:ids)" if ids is not None else "") + " ORDER BY profile_id LIMIT 500"),
            {"t": tenant_id, "b": brand_id, **({"ids": sorted(ids)} if ids is not None else {})}).mappings().all()
    out = []
    for r in rows:
        body = _ed(r["insights"])
        out.append(DnaProfile(profile_id=r["profile_id"], reference_id=r["reference_id"],
                              source_id=str(r["source_id"]), permission_basis=r["permission_basis"],
                              insights={k: DnaInsight(**v) for k, v in body.get("insights", {}).items()},
                              text_fingerprint=tuple(body.get("text_fingerprint", [])),
                              provenance=_ed(r["provenance"]), synthetic=bool(r["synthetic"]),
                              analysis_sha256=r["analysis_sha256"]))
    return sorted(out, key=lambda p: p.profile_id)


__all__ = ["ANALYZER", "DIMENSIONS", "DnaInsight", "DnaProfile", "Eligibility", "Reference", "VOCAB",
           "active_profiles", "analyse", "analyse_brand", "eligibility", "hints", "library", "load_references",
           "originality", "shingles", "stored_profiles"]
