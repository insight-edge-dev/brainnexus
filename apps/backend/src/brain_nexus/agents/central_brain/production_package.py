"""Content output packages, the content-pipeline view and stage cost bounds (home lane C, 2026-12-21; sandbox, pre-T00).

Pure and deterministic (no DB, no network, no provider): used by the production run (``production_b9c``) and by the
offline demonstration packages (``media/render/demo_packages.py``, ``scripts/demo_packages.py``).

* :func:`build_package`   checks that the output package of one content type is complete: WhatsApp (text + image card,
                          character limit, disclaimer), YouTube Shorts (9:16 video, SRT/VTT, title/description/tags,
                          9:16 thumbnail), long-form (16:9 video, chapters, SRT/VTT, metadata, 16:9 thumbnail, optional
                          presenter slot), static graphic, carousel (N slides, one palette) and presenter video (mock).
* :func:`pipeline_view`   the fifteen content-pipeline stages (Research ... Scheduling preparation) derived from the
                          nineteen production-run stages plus the package.
* :func:`stage_cost`      the estimated provider cost bound of one stage from its recorded provenance (never a price).

Every rule here is a SANDBOX assumption or reuses an existing one (``SANDBOX_FORMAT_LIMITS``, ``skills_video``
``TITLE_MAX``/``HASHTAG_MAX``/``CHAPTER_LINE``, the PROPOSED YouTube profiles, the W10 ``CREATIVE_PROFILES``). A
complete package is never an approval and never evidence: ``synthetic: true``, ``publish: BLOCKED``,
``evidence_effect: NONE``.

Palette membership (gap G7) is folded in here as a deterministic package check: every colour a W10 layout uses (slide
backgrounds and element colours) must be one of the concept palette's colours, and every carousel slide must use the same
background. The rule is PENDING_OWNER acceptance (``rule_status``); a failure makes the package incomplete, it never
blocks or approves anything by itself.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

ContentType = Literal["whatsapp", "shorts", "longform", "static", "carousel", "presenter", "article"]
CONTENT_TYPES: tuple[str, ...] = ("whatsapp", "shorts", "longform", "static", "carousel", "presenter")
WORDS_ONLY = ("article",)                          # C065: a package without a file; no demonstration of it is rendered
RULES_VERSION = "home-c-1"
DISCLAIMER_MARK = "not financial advice"           # contained in compliance.FINANCE_DISCLAIMER and the render footer
ASPECT_TOLERANCE = 0.02
MIN_CHAPTER_S = 10                                 # SANDBOX assumption (YouTube-style chapter list), PENDING_OWNER
YT_TAGS_TOTAL_MAX = 500                            # SANDBOX assumption, PENDING_OWNER
ARTICLE_TEXT_MAX = 8000                            # characters; SANDBOX assumption (about twice the longest order), PENDING_OWNER
PRESENTER_SCRIPT_MAX = 5000                        # media.video_tasks.MAX_SCRIPT_CHARS
_CHAPTER = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?\s+(\S.*)$")


def _limits() -> dict[str, int]:
    from brain_nexus.agents.central_brain.context import SANDBOX_FORMAT_LIMITS
    from brain_nexus.agents.central_brain.skills_video import HASHTAG_MAX, TITLE_MAX

    return {"whatsapp_text_max": int(SANDBOX_FORMAT_LIMITS["whatsapp"]),
            "youtube_description_max": int(SANDBOX_FORMAT_LIMITS["youtube"]), "youtube_title_max": int(TITLE_MAX),
            "article_text_max": ARTICLE_TEXT_MAX, "youtube_hashtag_max": int(HASHTAG_MAX), "youtube_tags_total_max": YT_TAGS_TOTAL_MAX,
            "min_chapter_s": MIN_CHAPTER_S, "presenter_script_max": PRESENTER_SCRIPT_MAX}


def _video_rules(fmt: str) -> dict[str, Any]:
    from brain_nexus.media.validation import youtube_rules

    r = youtube_rules(fmt, "video")  # type: ignore[arg-type]
    return {"aspect": r.aspect, "min_duration_ms": r.min_duration_ms, "max_duration_ms": r.max_duration_ms,
            "rules_id": r.rules_id, "status": r.status}


def _ratio(aspect: str) -> float:
    a, b = aspect.split(":")
    return float(a) / float(b)


def _aspect_ok(w: Any, h: Any, aspect: str) -> bool:
    try:
        return abs((int(w) / int(h)) - _ratio(aspect)) <= ASPECT_TOLERANCE * _ratio(aspect)
    except (TypeError, ValueError, ZeroDivisionError):
        return False


# ---- items ------------------------------------------------------------------------------------------------------
def _item(key: str, *, present: bool, ok: bool | None = None, required: bool = True, detail: str = "",
          refs: list[str] | None = None, group: str = "deliverable") -> dict[str, Any]:
    return {"key": key, "group": group, "required": required, "present": bool(present),
            "ok": bool(present if ok is None else (present and ok)), "detail": detail[:400], "refs": (refs or [])[:12]}


def _files(files: list[dict[str, Any]], *, roles: tuple[str, ...] = (), mimes: tuple[str, ...] = ()) -> list[dict]:
    out = []
    for f in files:
        role = str(f.get("role") or "")
        if roles and not any(role == r or role.startswith(r) for r in roles):
            continue
        if mimes and f.get("mime_type") not in mimes:
            continue
        out.append(f)
    return out


def _ref(f: dict[str, Any]) -> str:
    return str(f.get("file") or f.get("sha256") or f.get("asset_sha256") or f.get("role") or "?")


def _subtitle_items(files: list[dict[str, Any]], duration_ms: int | None) -> list[dict[str, Any]]:
    from brain_nexus.media import subtitles

    out = []
    for kind, mime in (("srt", "application/x-subrip"), ("vtt", "text/vtt")):
        fs = [f for f in files if f.get("mime_type") == mime or str(f.get("role") or "") == kind]
        text = next((f.get("text") for f in fs if isinstance(f.get("text"), str)), None)
        if not fs:
            out.append(_item(f"subtitles_{kind}", present=False, detail=f"no {kind.upper()} sidecar", group="subtitles"))
            continue
        if text is None:
            out.append(_item(f"subtitles_{kind}", present=True, ok=False, refs=[_ref(fs[0])], group="subtitles",
                             detail="sidecar present but its text was not readable for validation"))
            continue
        cues, errs = subtitles.parse_subtitles(text, kind)  # type: ignore[arg-type]
        late = bool(cues) and duration_ms is not None and max(c.end_ms for c in cues) > duration_ms + 50
        ok = bool(cues) and not errs and not late
        detail = (f"{len(cues)} cue(s)" + (f"; errors: {'; '.join(errs)[:200]}" if errs else "")
                  + ("; last cue ends after the video" if late else ""))
        out.append(_item(f"subtitles_{kind}", present=True, ok=ok, refs=[_ref(fs[0])], detail=detail,
                         group="subtitles"))
    return out


def parse_chapters(description: str) -> list[dict[str, Any]]:
    """``m:ss Title`` / ``h:mm:ss Title`` lines of a description (YouTube-style chapter list)."""
    out = []
    for line in (description or "").splitlines():
        m = _CHAPTER.match(line.strip())
        if not m:
            continue
        a, b, c, title = m.groups()
        secs = int(a) * 3600 + int(b) * 60 + int(c) if c is not None else int(a) * 60 + int(b)
        out.append({"start_s": secs, "title": title.strip()})
    return out


def chapter_problems(chapters: list[dict[str, Any]], duration_ms: int | None) -> list[str]:
    bad = []
    if len(chapters) < 3:
        bad.append(f"{len(chapters)} chapter(s); at least 3 are needed")
    if chapters and chapters[0]["start_s"] != 0:
        bad.append("the first chapter does not start at 0:00")
    starts = [c["start_s"] for c in chapters]
    if any(b <= a for a, b in zip(starts, starts[1:], strict=False)):
        bad.append("chapter starts are not strictly ascending")
    ends = starts[1:] + ([duration_ms / 1000] if duration_ms else [])
    short = [c["title"] for c, e in zip(chapters, ends, strict=False) if e - c["start_s"] < MIN_CHAPTER_S]
    if short:
        bad.append(f"chapter(s) shorter than {MIN_CHAPTER_S} s: {short[:4]}")
    if duration_ms and chapters and chapters[-1]["start_s"] * 1000 >= duration_ms:
        bad.append("the last chapter starts after the end of the video")
    return bad


def _metadata_items(meta: dict[str, Any] | None, *, financial: bool = True) -> list[dict[str, Any]]:
    lim = _limits()
    if not meta:
        return [_item(k, present=False, detail="no metadata produced", group="metadata")
                for k in ("metadata_title", "metadata_description", "metadata_tags")]
    title, desc = str(meta.get("title") or ""), str(meta.get("description") or "")
    tags = [str(t) for t in meta.get("hashtags") or meta.get("tags") or []]
    return [
        _item("metadata_title", present=bool(title.strip()), ok=len(title) <= lim["youtube_title_max"],
              detail=f"{len(title)}/{lim['youtube_title_max']} chars", group="metadata"),
        _item("metadata_description", present=bool(desc.strip()),
              ok=len(desc) <= lim["youtube_description_max"] and (DISCLAIMER_MARK in desc.lower() or not financial),
              detail=f"{len(desc)}/{lim['youtube_description_max']} chars; disclaimer " + (
                  "present" if DISCLAIMER_MARK in desc.lower() else
                  "MISSING" if financial else "not required (non-financial content)"), group="metadata"),
        _item("metadata_tags", present=bool(tags),
              ok=len(tags) <= lim["youtube_hashtag_max"] and sum(len(t) for t in tags) <= lim["youtube_tags_total_max"],
              detail=f"{len(tags)} tag(s) (max {lim['youtube_hashtag_max']}): {' '.join(tags)[:120]}",
              group="metadata")]


def palette_check(design: dict[str, Any] | None, palette: dict[str, str] | None, *,
                  carousel: bool = False) -> dict[str, Any]:
    """G7 (PENDING_OWNER): layout colours must be palette colours; carousel slides share one background."""
    if not design:
        return {"checked": False, "ok": False, "reason": "no W10 design to check", "rule_status": "PENDING_OWNER"}
    layouts = design.get("layouts") or []
    pal = {str(v).upper() for v in (palette or {}).values() if isinstance(v, str)}
    used: set[str] = set()
    backgrounds: list[str] = []
    for lay in layouts:
        bg = str(lay.get("background") or "").upper()
        backgrounds.append(bg)
        if bg:
            used.add(bg)
        for el in lay.get("elements") or []:
            if el.get("color"):
                used.add(str(el["color"]).upper())
    off = sorted(used - pal) if pal else sorted(used)
    consistent = len(set(backgrounds)) <= 1
    ok = bool(pal) and not off and (consistent or not carousel)
    reason = ("palette missing" if not pal else
              f"{len(used)} colour(s) used; off-palette {off}" + ("" if consistent else f"; backgrounds differ "
                                                                                     f"{sorted(set(backgrounds))}"))
    return {"checked": True, "ok": ok, "off_palette": off, "colors_used": sorted(used), "palette": sorted(pal),
            "slide_backgrounds_consistent": consistent, "reason": reason, "rule_status": "PENDING_OWNER",
            "gap": "G7"}


# ---- packages ---------------------------------------------------------------------------------------------------
def build_package(content_type: str, *, title: str = "", text: str = "", files: list[dict[str, Any]] | None = None,
                  metadata: dict[str, Any] | None = None, design: dict[str, Any] | None = None,
                  palette: dict[str, str] | None = None, presenter: dict[str, Any] | None = None,
                  alt_texts: list[str] | None = None, voiceover: dict[str, Any] | None = None,
                  provider_tasks: list[dict[str, Any]] | None = None,
                  render_status: list[str] | None = None, financial: bool = True,
                  design_quality: dict[str, Any] | None = None, text_only: bool = False) -> dict[str, Any]:
    """The output package of one content type with per-item completeness checks (deterministic).

    ``render_status``: the status of every render bundle that produced the files; anything but RENDERED (e.g.
    RENDERED_WITH_ISSUES when C063 encoding QA HELD) makes the ``render_qa`` item fail, so the package is incomplete.

    ``financial`` (Mission 41 Lane G, journey finding 11): the run's own classification. The educational finance
    disclaimer is required for financial content (the default, the conservative direction); for other categories
    it is reported but not required, so a fitness or real-estate package is never "incomplete" for lacking it.

    ``text_only`` (Mission 45): a WhatsApp update that is meant to have no picture."""
    if content_type not in CONTENT_TYPES + WORDS_ONLY:
        raise ValueError(f"unknown content type {content_type!r}")
    files = list(files or [])
    lim = _limits()
    items: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    txt = text or ""
    images = ("image/png", "image/jpeg")

    def disclaimer(where: str, s: str) -> dict[str, Any]:
        return _item("disclaimer", present=DISCLAIMER_MARK in s.lower(), group="compliance", required=financial,
                     detail=f"educational disclaimer in the {where}" + ("" if financial else
                                                                         " (not required: non-financial content)"))

    if content_type == "article":
        from brain_nexus.agents.central_brain.skills_article import META_DESCRIPTION_MAX, META_TITLE_MAX, MIN_SECTIONS, MIN_WORDS, SLUG

        n, meta = len(txt.split()), metadata or {}
        parts = [x for x in re.split(r"\n\s*\n", txt) if "\n" in x.strip()]  # a heading with its text under it
        items.append(_item("article_text", present=bool(txt.strip()), ok=n >= MIN_WORDS and len(txt) <= lim["article_text_max"],
                           detail=f"{n} words (at least {MIN_WORDS})"))
        items.append(_item("article_sections", present=bool(parts), ok=len(parts) >= MIN_SECTIONS,
                           detail=f"{len(parts)} sections with a heading (at least {MIN_SECTIONS})"))
        for key, name, most in (("search_title", "title", META_TITLE_MAX), ("search_description", "description", META_DESCRIPTION_MAX)):
            said = str(meta.get(name) or "")
            items.append(_item(key, present=bool(said.strip()), ok=len(said) <= most, detail=f"{said} ({len(said)}/{most} characters)", group="metadata"))
        slug = str(meta.get("slug") or "")
        items.append(_item("page_address", present=bool(slug), ok=bool(SLUG.match(slug)), detail=f"proposed: /articles/{slug}", group="metadata"))
        items.append(disclaimer("article", txt))
    elif content_type == "whatsapp":
        items.append(_item("message_text", present=bool(txt.strip()), ok=len(txt) <= lim["whatsapp_text_max"],
                           detail=f"{len(txt)}/{lim['whatsapp_text_max']} chars (SANDBOX format limit)"))
        cards = [f for f in _files(files, mimes=images)
                 if _aspect_ok(f.get("width"), f.get("height"), "1:1")]
        items.append(_item("image_card", present=bool(cards), refs=[_ref(f) for f in cards], required=not text_only,
                           detail="no picture: this update is text only" if text_only else "1:1 share card" + (f" {cards[0].get('width')}x{cards[0].get('height')}"
                                                      if cards else " missing")))
        items.append(disclaimer("message", txt))
    elif content_type in ("shorts", "longform"):
        fmt, aspect, thumb = (("short_video", "9:16", "thumbnail_9x16") if content_type == "shorts"
                              else ("long_video", "16:9", "thumbnail_16x9"))
        rules = _video_rules(fmt)
        checks["video_rules"] = rules
        vids = _files(files, mimes=("video/mp4",), roles=("video",))
        v = vids[0] if vids else None
        dur = int(v["duration_ms"]) if v and v.get("duration_ms") else None
        in_range = dur is not None and (rules["min_duration_ms"] or 0) <= dur <= (rules["max_duration_ms"] or dur)
        items.append(_item("video", present=v is not None,
                           ok=v is not None and _aspect_ok(v.get("width"), v.get("height"), aspect) and in_range,
                           refs=[_ref(v)] if v else [],
                           detail=(f"{v.get('width')}x{v.get('height')} {dur} ms; needs {aspect}, "
                                   f"{rules['min_duration_ms']}..{rules['max_duration_ms']} ms ({rules['status']})")
                           if v else f"no {aspect} MP4"))
        items += _subtitle_items(files, dur)
        items += _metadata_items(metadata, financial=financial)
        thumbs = [f for f in _files(files, mimes=images, roles=(thumb, "thumbnail", "composed"))
                  if _aspect_ok(f.get("width"), f.get("height"), aspect)]
        items.append(_item("thumbnail", present=bool(thumbs), refs=[_ref(f) for f in thumbs],
                           detail=f"{aspect} thumbnail" + ("" if thumbs else " missing")))
        items.append(disclaimer("description", str((metadata or {}).get("description") or txt)))
        if content_type == "longform":
            chapters = parse_chapters(str((metadata or {}).get("description") or ""))
            bad = chapter_problems(chapters, dur)
            checks["chapters"] = chapters
            items.append(_item("chapters", present=bool(chapters), ok=not bad, group="metadata",
                               detail="; ".join(bad) or f"{len(chapters)} chapters (SANDBOX rule, PENDING_OWNER)"))
            slot = presenter or {}
            checks["presenter_slot"] = {
                "status": ("PROVIDER_SEGMENT" if slot.get("provider_generated_video") else
                           "MOCK_REFERENCE" if slot.get("asset_is_mock") else
                           "HELD" if slot.get("decision") == "HOLD" else
                           "PREPARED_NOT_SENT" if slot.get("decision") == "NOT_SENT" else "EMPTY"),
                "optional": True, "use": "long_form_intro", "consent_required_for_real": True,
                "decision": slot.get("decision"), "bound_seconds": slot.get("bound_seconds")}
            items.append(_item("presenter_slot", present=True, required=False, group="optional",
                               detail=f"optional presenter segment: {checks['presenter_slot']['status']}"))
        if voiceover is not None:
            checks["voiceover"] = {k: voiceover.get(k) for k in ("status", "voice_generated", "placeholder",
                                                                 "chunked", "speech_chunks") if k in voiceover}
    elif content_type == "static":
        imgs = [f for f in _files(files, mimes=images) if _aspect_ok(f.get("width"), f.get("height"), "1:1")
                and not str(f.get("role") or "").startswith("contact")]
        items.append(_item("image", present=bool(imgs), refs=[_ref(f) for f in imgs],
                           detail="1:1 static graphic" + (f" {imgs[0].get('width')}x{imgs[0].get('height')}"
                                                          if imgs else " missing")))
        items.append(_item("caption", present=bool(txt.strip()), ok=len(txt) <= lim["whatsapp_text_max"],
                           detail=f"{len(txt)}/{lim['whatsapp_text_max']} chars"))
        items.append(_item("alt_text", present=bool(alt_texts and all(a.strip() for a in alt_texts)),
                           detail=f"{len(alt_texts or [])} alt text(s)"))
        items.append(disclaimer("caption", txt))
        pc = palette_check(design, palette)
        checks["palette"] = pc
        items.append(_item("palette_membership", present=pc["checked"], ok=pc["ok"], group="quality",
                           detail=f"G7 ({pc['rule_status']}): {pc['reason']}"))
    elif content_type == "carousel":
        from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES

        prof = CREATIVE_PROFILES["whatsapp:carousel"]
        slides = sorted(_files(files, mimes=images, roles=("slide_",)), key=lambda f: str(f.get("role")))
        nums = [int(re.sub(r"\D", "", str(f.get("role"))) or 0) for f in slides]
        dims = {(f.get("width"), f.get("height")) for f in slides}
        ok_n = int(prof["min_slides"]) <= len(slides) <= int(prof["max_slides"])
        items.append(_item("slides", present=bool(slides),
                           ok=ok_n and nums == list(range(1, len(slides) + 1)) and len(dims) == 1,
                           refs=[_ref(f) for f in slides],
                           detail=f"{len(slides)} slide(s) numbered {nums} (profile {prof['min_slides']}.."
                                  f"{prof['max_slides']}); dimensions {sorted(map(str, dims))}"))
        items.append(_item("sequence_manifest", present=bool(_files(files, roles=("sequence_manifest",))),
                           detail="ordered 1/N..N/N image sequence (no native carousel assumed)"))
        items.append(_item("caption", present=bool(txt.strip()), ok=len(txt) <= lim["whatsapp_text_max"],
                           detail=f"{len(txt)}/{lim['whatsapp_text_max']} chars"))
        items.append(_item("alt_text", present=bool(alt_texts) and len(alt_texts or []) >= len(slides) > 0,
                           detail=f"{len(alt_texts or [])} alt text(s) for {len(slides)} slide(s)"))
        items.append(disclaimer("caption", txt))
        pc = palette_check(design, palette, carousel=True)
        checks["palette"] = pc
        items.append(_item("palette_consistency", present=pc["checked"], ok=pc["ok"], group="quality",
                           detail=f"G7 ({pc['rule_status']}): {pc['reason']}"))
    else:  # presenter (mock)
        p = presenter or {}
        script = str(p.get("script") or txt)
        items.append(_item("presenter_script", present=bool(script.strip()),
                           ok=len(script) <= lim["presenter_script_max"],
                           detail=f"{len(script)}/{lim['presenter_script_max']} chars"))
        decided = p.get("decision") in ("ALLOW", "NOT_SENT", "HOLD")
        items.append(_item("presenter_request", present=bool(p.get("task_id")) and decided,
                           detail=f"gateway decision {p.get('decision')}; {p.get('presented_as') or ''}"))
        items.append(_item("duration_bound", present=isinstance(p.get("bound_seconds"), int),
                           detail=f"bound {p.get('bound_seconds')} s at a {p.get('billing_increment_s')} s increment"))
        vid = p.get("provider_generated_video") or p.get("asset_is_mock") or p.get("decision") == "NOT_SENT"
        checks["presenter_video_generated"] = bool(p.get("provider_generated_video"))
        items.append(_item("presenter_video", present=bool(vid),
                           detail=("PROVIDER video ingested" if p.get("provider_generated_video") else
                                   "MOCK: no video generated (reference or prepared request only)")))
        items += _subtitle_items(files, None)
        items.append(_item("consent_gate", present=True, ok=p.get("consent_required") is not False or
                           p.get("provider_id", "mock") == "mock", group="compliance",
                           detail="real presenter requests need an owner-recorded avatar consent (none is invented)"))
        items.append(disclaimer("script", script))
    if design_quality:  # Mission 43: the creative engine's own inspection replaces the plan's palette check
        items = [i for i in items if i["key"] not in ("palette_membership", "palette_consistency")]
        checks.pop("palette", None)
        fixture = design_quality.get("media_origin") == "TEST_FIXTURE"  # its layout score is no quality for publication
        checks["design_quality"] = {k: design_quality.get(k) for k in ("brief_id", "report_id", "score", "verdict",
                                                                       "holds", "placeholders", "media_origin", "notes")}
        if fixture:
            checks["design_quality"]["score"] = None
        items.append(_item("design_quality", present=design_quality.get("score") is not None,
                           ok=not design_quality.get("holds"), group="quality",
                           detail=f"quality {design_quality.get('score_text') or str(design_quality.get('score')) + '/100'}"
                                  + (f"; held: {'; '.join(design_quality['holds'])[:200]}"
                                     if design_quality.get("holds") else "")))
    if render_status is not None:
        bad = [x for x in render_status if x != "RENDERED"]
        items.append(_item("render_qa", present=bool(render_status), ok=not bad, group="quality",
                           detail=f"render bundle status {render_status}"))
    required = [i for i in items if i["required"]]
    missing = [i["key"] for i in required if not i["present"]]
    failing = [i["key"] for i in required if i["present"] and not i["ok"]]
    real = [f for f in files if f.get("synthetic") is False]
    return {"content_type": content_type, "rules_version": RULES_VERSION, "title": title[:200],
            "complete": not missing and not failing, "items": items, "missing": missing, "failing": failing,
            "checks": checks, "files": [{k: f.get(k) for k in ("role", "mime_type", "width", "height", "duration_ms",
                                                               "sha256", "file", "synthetic") if k in f}
                                        for f in files][:60],
            "provider_tasks": [{k: t.get(k) for k in ("operation", "task_id", "decision", "synthetic")}
                               for t in provider_tasks or []][:20],
            "provider_generated_files": len(real), "limits": lim, "approval": "PENDING_INDEPENDENT_HUMAN",
            "synthetic": True, "publish": "BLOCKED", "evidence_effect": "NONE", "approval_effect": "NONE"}


# ---- stage cost bounds ------------------------------------------------------------------------------------------
def _speech_units(chars: int) -> int:
    """provider_tasks.prepare_voiceover's real speech bound: ceil(1.5 x chars) + 64, at most 4096 output units."""
    return min(4096, math.ceil(1.5 * chars) + 64)


def stage_cost(stage: dict[str, Any]) -> dict[str, Any]:
    """Estimated provider cost bound of one stage, from its recorded provenance only.

    Units are request bounds (tokens / images / speech units); micro-credits stay ``None`` (UNKNOWN) unless the
    stage recorded a real reservation with a price, because no owner-verified rate exists in the sandbox."""
    prov = stage.get("provenance") or {}
    provs = [prov, *[a for a in prov.get("advisory_tasks") or [] if isinstance(a, dict)]]
    reserved = used = requests = mock = real = spent = 0
    for p in provs:
        r = p.get("reservation") or {}
        reserved += int(r.get("units") or 0)
        used += int(r.get("units_used") or 0)
        for q in p.get("requests") or []:
            if not isinstance(q, dict):
                continue
            requests += 1
            if q.get("synthetic", True):
                mock += 1
            else:
                real += 1
                spent += int(q.get("cost_microcredits") or 0)
    key = stage.get("key")
    ev = stage.get("evidence") or {}
    bound_units = reserved
    basis = "reservation units of the stage's model tasks" if reserved else "no provider request"
    if key == "image_generation" and ev.get("decision"):
        requests, bound_units = max(requests, 1), 1
        mock += 1 if ev.get("asset_is_mock") or prov.get("kind") != "real" else 0
        basis = "1 image request; per-image ceiling UNKNOWN until owner-verified (IMAGE_CEILING_UNKNOWN)"
    elif key == "voiceover":
        tasks = [t for t in ev.get("provider_tasks") or [] if isinstance(t, dict)]
        chunks = ev.get("speech_chunks") or []
        chars = [int(c.get("chars") or 0) for c in chunks if isinstance(c, dict)]
        if tasks:
            requests = max(requests, len(tasks))
            mock += sum(1 for t in tasks if t.get("synthetic", True))
            bound_units = sum(_speech_units(c) for c in chars) if chars else 0
            basis = (f"{len(tasks)} speech task(s)" + (f" of {chars} chars; real bound ceil(1.5 x chars)+64 units each"
                                                       if chars else "; script length not recorded"))
    has_provider = requests > 0 or reserved > 0
    status = ("NO_PROVIDER_CALL" if not has_provider else
              "REAL_SPEND_RECORDED" if real else "MOCK_ZERO_COST")
    return {"provider_requests": requests, "mock_requests": min(mock, requests), "real_requests": real,
            "reserved_units": reserved, "used_units": used, "estimated_upper_bound_units": bound_units,
            # the bound of the same requests at real rates: UNKNOWN (None) until owner-verified rates exist
            "estimated_upper_bound_microcredits": spent if real else (0 if not has_provider else None),
            "real_rate_status": "UNKNOWN_PENDING_OWNER_RATES", "real_spent_microcredits": spent,
            "bound_status": status, "basis": basis, "synthetic": True}


# ---- the fifteen content-pipeline stages ------------------------------------------------------------------------
PIPELINE_STAGES: tuple[tuple[int, str, str, tuple[int, ...]], ...] = (
    (1, "research", "Research", (1,)),
    (2, "opportunity_selection", "Opportunity selection", (2, 3)),
    (3, "editorial_brief", "Editorial brief", (4, 5)),
    (4, "script", "Script", (6,)),
    (5, "claim_validation", "Claim validation", (7, 8, 9)),
    (6, "creative_direction", "Creative direction", (11,)),
    (7, "asset_generation", "Asset generation", (12,)),
    (8, "voice_presenter", "Voice / presenter generation", (13,)),
    (9, "rendering", "Rendering", (14,)),
    (10, "subtitles", "Subtitles", (14,)),
    (11, "metadata", "Metadata", (14,)),
    (12, "quality_checks", "Quality checks", (14, 15)),
    (13, "compliance_review", "Compliance review", (10,)),
    (14, "human_approval", "Human approval", (16,)),
    (15, "scheduling_preparation", "Scheduling preparation", (17,)),
)
_PRECEDENCE = ("FAILED", "BLOCKED", "HELD", "WAITING", "PENDING", "PASS", "NOT_APPLICABLE")
_PACKAGE_GROUPS = {"subtitles": ("subtitles",), "metadata": ("metadata",), "quality_checks": ("quality",)}
_NO_SUBTITLES = ("whatsapp", "static", "carousel", "article")
_NO_METADATA = ("whatsapp", "static", "carousel")


def _agg(statuses: list[str]) -> str:
    present = [s for s in statuses if s]
    if not present:
        return "PENDING"
    if all(s == "NOT_APPLICABLE" for s in present):
        return "NOT_APPLICABLE"
    for s in _PRECEDENCE:
        if s in present and s != "NOT_APPLICABLE":
            return s
    return "PENDING"


def pipeline_view(stages: list[dict[str, Any]], package: dict[str, Any] | None, pipeline: str) -> list[dict[str, Any]]:
    """The content-pipeline stages derived from the stored run stages (and the package for subtitles/metadata/QA)."""
    by = {int(s["index"]): s for s in stages}
    out = []
    for idx, key, name, src in PIPELINE_STAGES:
        ss = [by[i] for i in src if i in by]
        status = _agg([s.get("status", "PENDING") for s in ss])
        reason = "; ".join(f"[{s['index']} {s['key']}] {str(s.get('reason') or '')[:160]}" for s in ss
                           if s.get("status") not in ("PENDING",))[:600]
        errors = [s["error"] for s in ss if isinstance(s.get("error"), dict)]
        items: list[dict[str, Any]] = []
        if key in _PACKAGE_GROUPS:
            na = (key == "subtitles" and pipeline in _NO_SUBTITLES) or (key == "metadata" and pipeline in _NO_METADATA)
            items = [i for i in (package or {}).get("items", []) if i.get("group") in _PACKAGE_GROUPS[key]]
            if key == "metadata" and pipeline in _NO_METADATA:
                items = [i for i in (package or {}).get("items", []) if i["key"] in ("message_text", "caption")]
                na = False
            render = by.get(14, {}).get("status", "PENDING")
            if na:
                status, reason = "NOT_APPLICABLE", f"{pipeline}: no {key.replace('_', ' ')} in this format"
            elif package is None:
                status = render if render in ("FAILED", "BLOCKED", "HELD") else "PENDING"
                reason = reason or "the package is assembled after rendering (stage 14)"
            elif key != "quality_checks":
                bad = [i["key"] for i in items if i["required"] and not i["ok"]]
                status = "HELD" if bad else ("PASS" if items else "NOT_APPLICABLE")
                reason = (f"package items failing/missing: {bad}" if bad else
                          f"{len(items)} package item(s) complete")
            else:
                bad = [i["key"] for i in items if i["required"] and not i["ok"]]
                q = by.get(15, {}).get("status", "PENDING")
                status = _agg(["HELD" if bad or not package.get("complete") else "PASS", q])
                reason = (f"package complete={package.get('complete')}; failing {package.get('failing')}; missing "
                          f"{package.get('missing')}; stage 15 {q}")
        starts = [s.get("started_at") for s in ss if s.get("started_at")]
        ends = [s.get("finished_at") for s in ss if s.get("finished_at")]
        dur = sum(int(s.get("duration_ms") or 0) for s in ss if s.get("duration_ms") is not None)
        costs = [s.get("cost") or stage_cost(s) for s in ss]
        out.append({"index": idx, "key": key, "name": name, "status": status, "reason": reason,
                    "source_stages": list(src), "started_at": min(starts) if starts else None,
                    "finished_at": max(ends) if ends and status not in ("PENDING", "WAITING") else None,
                    "duration_ms": dur if ends else None, "errors": errors[:5],
                    "outputs": [o for s in ss for o in (s.get("outputs") or s.get("artifacts") or [])][:20],
                    "package_items": [i["key"] for i in items],
                    "provider_requests": sum(c["provider_requests"] for c in costs),
                    "estimated_upper_bound_units": sum(c["estimated_upper_bound_units"] for c in costs),
                    "real_spent_microcredits": sum(c["real_spent_microcredits"] for c in costs),
                    "synthetic": True})
    return out


__all__ = ["CONTENT_TYPES", "PIPELINE_STAGES", "build_package", "chapter_problems", "palette_check", "parse_chapters",
           "pipeline_view", "stage_cost"]
