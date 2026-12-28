"""Mission 43 (operator-approved): the finished media of a production run come from the creative engine.

Stage 14 used to draw plain text cards. It now places one order in the Creative Lab, with the caller's own rights:
``POST /creative/lab/briefs`` (a structured brief from the run's approved-knowledge sentences, the brand's Creative DNA
and stored research) and ``POST /creative/lab/productions`` (rendered on the media worker in queue mode, stored and
registered like every other asset, inspected by the deterministic quality checks). A report that is held for something
a new render can fix gets one bounded repair. The words are the run's own: nothing is written here, only arranged.

``BN_PRODUCTION_DESIGN``: ``engine`` (default) or ``layout`` (the plain cards; used by test suites that test other
stages). When the engine cannot make a piece (no renderer, a script it refuses) the run says so and uses the plain
cards.

A run started in ``real`` mode by a person orders its pictures, speech and presenter clips here, once, for exactly what
the brief needs (Mission 44, ``POST /media/generations``; every provider gate applies there). When they cannot be made
the sandbox's own artwork is used, labelled as such, and the run is held with the full list of what is missing. Every
other run stays synthetic. A worker that carries such a run out orders in the name of the person who started it
(``media.generation.order_for_run``).

A Hindi piece is made of Hindi words only: the run's own approved sentences, its topic and headings. English lines are
left out, never used instead; a piece that would miss a needed text is held with WORDING_MISSING. Publish stays BLOCKED,
without any effect on the approval.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

FORMAT = {"shorts": ("faceless_short", "youtube", "9:16"), "longform": ("longform_education", "youtube", "16:9"),
          "static": ("educational_graphic", "whatsapp", "1:1"), "whatsapp": ("social_static", "whatsapp", "1:1"),
          "carousel": ("carousel", "whatsapp", "1:1"), "article": ("article", "website", "1:1")}  # an article is words only
PLACEHOLDER_HOLDS = frozenset({"P-NARRATION", "P-PRESENTER"})  # mock voice / presenter: not repairable, not a defect
STAND_IN = "V-PLACEHOLDER"  # the piece contains a stand-in: it holds a real run and marks a simulated one
NEVER = "test fixture, never publishable"
_KEEP = {"video": "video", "preview": "preview", "srt": "srt", "vtt": "vtt", "poster": "poster", "audio_mix": "audio",
         "storyboard": "storyboard", "static": "static_creative", "thumbnail": "thumbnail", "slide": "slide"}
_EXT = {"video/mp4": "mp4", "image/png": "png", "image/jpeg": "jpg", "application/x-subrip": "srt", "text/vtt": "vtt",
        "audio/wav": "wav", "application/json": "json"}
MAX_POINTS = 8
# The most the media of one real piece may cost (PROPOSED; the owner's authorization, the client's budget, the run's own
# ceiling and the fixed maximum per kind of order, ``media.piece_limits``, are checked as well and may all be lower).
REAL_PIECE: dict[str, int] = {
    "educational_graphic": 100_000, "social_static": 100_000, "financial_infographic": 100_000, "youtube_thumbnail": 100_000,
    "carousel": 500_000, "faceless_short": 700_000, "motion_graphic": 1_000_000, "presenter_short": 5_500_000,
    "hybrid_short": 7_500_000, "longform_education": 1_600_000, "article": 0}
BUSY_WAIT_S, BUSY_PAUSE_S = 900.0, 5.0
ALSO = {"youtube_thumbnail": ("youtube", "16:9"), "social_static": ("whatsapp", "1:1"), "educational_graphic": ("whatsapp", "1:1"),
        "financial_infographic": ("whatsapp", "4:5"), "motion_graphic": ("youtube", "9:16"), "presenter_short": ("youtube", "9:16"),
        "hybrid_short": ("youtube", "9:16")}
MAKES = {"static": ("educational_graphic", "social_static", "financial_infographic", "youtube_thumbnail"),
         "shorts": ("faceless_short", "presenter_short", "hybrid_short", "motion_graphic")}  # else: the pipeline's own format


class Declined(RuntimeError):
    """The engine does not make this piece; the reason is recorded and the plain cards are used."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class Blocked(RuntimeError):
    """A real run cannot be finished with real material only: what is missing, from which provider and why."""

    def __init__(self, missing: list[dict[str, Any]], evidence: dict[str, Any]):
        self.missing, self.evidence = missing, {**evidence, "missing_assets": missing}
        self.reason = ("REAL_ASSET_MISSING: " + "; ".join(
            f"{m['asset']}{' ' + str(m['unit_id']) if m.get('unit_id') else ''} ({m.get('provider_id') or 'no provider'}): "
            f"{m.get('status')} {m.get('reason') or ''}".strip() for m in missing[:6]) + ". Nothing was put in its place")[:900]
        super().__init__(self.reason)


_DEVA, _LATIN = re.compile(r"[\u0900-\u097F]"), re.compile(r"[A-Za-z]")


def _hindi(t: str) -> bool:
    """Mostly Devanagari letters (names and figures may be Latin): the share the runtime's language check asks for."""
    d, a = len(_DEVA.findall(t)), len(_LATIN.findall(t))
    return d > 0 and d >= 0.6 * (d + a)


def enabled() -> bool:
    return (os.environ.get("BN_PRODUCTION_DESIGN") or "engine").strip().lower() != "layout"


def format_of(ctx: Any) -> tuple[str, str, str]:
    """``(format, platform, aspect)`` of this run: what the request names, when its pipeline makes that, else the usual."""
    want = (ctx.req.get("design") or {}).get("format")
    if want is None or want == FORMAT[ctx.spec.key][0]:
        return FORMAT[ctx.spec.key]
    if want not in MAKES.get(ctx.spec.key, ()):
        raise Declined("FORMAT_NOT_OF_PIPELINE", f"the pipeline {ctx.spec.key} does not make a {want}")
    return (want, *ALSO[want])


# ---- the run's own words ------------------------------------------------------------------------------------------
def sentences(execution: dict[str, Any]) -> list[dict[str, Any]]:
    """Every sentence with its support, from the last step that recorded them (the packaged text, else the script)."""
    for s in reversed(execution.get("steps") or []):
        out = (s.get("output") or {}).get("sentences")
        if isinstance(out, list) and out:
            return [x for x in out if isinstance(x, dict) and str(x.get("text") or "").strip()]
    return []


def _said(execution: dict[str, Any], *kinds: str) -> str:
    """The run's own hook, intro or closing line: from the latest step that has one (its last line of that kind)."""
    for k in kinds:
        for s in reversed(execution.get("steps") or []):
            found = [str(x["text"]).strip() for x in (s.get("output") or {}).get("sentences") or []
                     if isinstance(x, dict) and f"template:{k}" in (x.get("support") or []) and x.get("text")]
            if found:
                return found[-1]
    return ""


def _norm(t: str) -> str:
    return " ".join(re.sub(r"[^\w\u0900-\u0963 ]", " ", t.lower()).split())  # Hindi vowel signs are part of the word


def points(sents: list[dict[str, Any]], titles: dict[str, str]) -> list[str]:
    """``Title: text`` per supporting knowledge item, in script order. The title is the script's own heading for that
    item, else the title a person gave the approved knowledge item."""
    by: dict[str, list[str]] = {}
    for s in sents:
        ref = next((str(r) for r in s.get("support") or [] if not str(r).startswith(("template:", "policy."))), None)
        t = str(s["text"]).strip()
        if ref and t not in by.setdefault(ref, []):
            by[ref].append(t)
    out: list[str] = []
    seen: list[str] = []
    for ref, texts in by.items():
        head = texts[0] if len(texts) > 1 and len(texts[0]) <= 60 and texts[0][-1:] not in ".?!।" else ""
        body = " ".join(texts[1:] if head else texts)
        head = head or titles.get(ref, "")
        said = _norm(body)
        if any(said in x or x in said for x in seen):  # the same knowledge remembered twice is one point
            continue
        seen.append(said)
        if 0 < len(head) <= 60 and ":" not in head and head.lower() not in body.lower()[:len(head) + 4]:
            out.append(f"{head}: {body}")
        else:
            out.append(body)
    return out[:MAX_POINTS]


def _one_sentence(p: str) -> str:
    from brain_nexus.agents.central_brain.compliance import split_sentences

    head, sep, body = p.partition(": ")
    if not sep or len(head) > 60:
        return split_sentences(p)[0]
    return f"{head}: {split_sentences(body)[0]}"


_FILLER = frozenset("about after basics before beginners beginner between does every from guide into lesson simple that their "
                    "this tips what when with your "
                    # how it is told, not what it is about
                    "basic explain explained explaining explains introduction overview simply understand understanding "
                    # the same small words in Hindi: what, how, where, why, how much, does, do, is, one's own, for beginners
                    "क्या कैसे कहाँ कहां क्यों कितना कितनी करता करती करते करना करें होता होती होते "
                    "अपना अपनी अपने आपका आपकी आपके शुरुआती लोगों".split())
_SHORT = frozenset("a an and are can do for how in is it its of on or the to we why you".split())


def _covers(topic: str, pts: list[str]) -> bool:
    """Do the points speak about the topic? At least half of its own words (by stem) occur in them. The short words of a
    topic count only when it has no other ("SIP explained"); a topic without any word of its own is about nothing."""
    own = [w for w in _norm(topic).split() if w not in _FILLER and w not in _SHORT and not w.isdigit()]
    want = {w[:5] for w in ([w for w in own if len(w) > 3] or own)}
    have = {w[:5] for p in pts for w in _norm(p).split()}
    return bool(want) and len(want & have) * 2 >= len(want)


def _join(names: list[str]) -> str:
    low = [n[:1].lower() + n[1:] if not n[:2].isupper() else n for n in names]
    return low[0] if len(low) == 1 else ", ".join(low[:-1]) + " and " + low[-1]


def order(key: str, topic: str, execution: dict[str, Any], titles: dict[str, str], *, financial: bool,
          run_id: str, language: str | None = None, form: tuple[str, str, str] | None = None) -> dict[str, Any]:
    """One Creative Lab item from the run's own sentences; ``Declined`` when the script has too little to design with.
    ``form``: what the run asks for (``format_of``); without it the usual format of the pipeline."""
    from brain_nexus.media.creative.brief import promised_items

    fmt, platform, aspect = form or FORMAT[key]
    sents = sentences(execution)
    hi = language == "hi"
    if hi:
        if not _hindi(topic):
            raise Declined("WORDING_MISSING", "a Hindi piece needs its topic in Hindi")
        sents = [s for s in sents if _hindi(str(s["text"]))]
        titles = {k: v for k, v in titles.items() if _hindi(v)}
    pts = points(sents, titles)
    if n := promised_items(topic.strip()):  # "Three checks ..." shows three, also when the script has more
        pts = pts[:n]
    if key in ("static", "whatsapp"):  # one picture: the first sentence of each of the first four points
        pts = [_one_sentence(p) for p in pts[:4]]
    if hi and len(pts) < 3:
        raise Declined("WORDING_MISSING", f"the script has {len(pts)} approved point(s) in Hindi; a designed piece needs "
                                          "at least three")
    if len(pts) < 3:
        raise Declined("SCRIPT_HAS_TOO_FEW_POINTS", f"the script makes {len(pts)} supported point(s); a designed piece "
                                                    "needs at least three")
    heads = [p.split(":", 1)[0] for p in pts if ":" in p[:61]]
    said = _said(execution, "intro", "cover", "hook") if hi or len(heads) < 2 else \
        f"In this {'video' if platform == 'youtube' else 'guide'}: {_join(heads[:4])}."
    if key in ("static", "whatsapp"):  # one picture says its first point, a list of headings says nothing
        said = next((p for p in pts if _covers(topic, [p])), pts[0])
        said = said.split(": ", 1)[-1]
    head = topic.strip()[:1].upper() + topic.strip()[1:]
    hook = _said(execution, "hook") if platform == "youtube" else ""
    last = _said(execution, "closing") or ("" if hi else "Save this and come back to it.")
    if hi:
        said, hook = said if _hindi(said) else pts[0].split(": ", 1)[-1], hook if _hindi(hook) else ""
        if not _hindi(last):
            raise Declined("WORDING_MISSING", "the script has no closing line in Hindi")
    return {**({"language": language} if language else {}), "topic": topic.strip()[:120], "format_key": fmt,
            "platform": platform, "aspect": aspect,
            "category": "finance" if financial else "general",
            "copy_override": {"exact": True, "script_ref": f"production-run:{run_id}", "headline": head[:140],
                              "hook": hook[:160],
                              "key_message": (said or pts[0])[:240], "points": pts,
                              "takeaway": last[:160]}}


def _titles(ctx: Any, execution: dict[str, Any]) -> dict[str, str]:
    from sqlalchemy import text

    ids = sorted({str(r) for s in sentences(execution) for r in s.get("support") or []
                  if re.fullmatch(r"[0-9a-f-]{36}", str(r))})
    if not ids:
        return {}
    with ctx.co.svc.db.scoped(ctx.p.scope.tenant_id, ctx.runner.brand_id) as conn:
        rows = conn.execute(text("SELECT item_id::text, title FROM memory_items WHERE tenant_id=:t AND brand_id=:b"
                                 " AND item_id::text = ANY(:i)"), {"t": ctx.p.scope.tenant_id,
                                                                   "b": ctx.runner.brand_id, "i": ids}).all()
    return {i: " ".join(str(t).split()) for i, t in rows if t}


# ---- the order ----------------------------------------------------------------------------------------------------
def _call(ctx: Any, path: str, body: dict[str, Any], *, key: str) -> dict[str, Any]:
    """One request. A media worker that is busy with another render is waited for: the job stays queued and the same
    key finds it again."""
    until = time.monotonic() + BUSY_WAIT_S
    while True:
        code, r = ctx.api.post(path, ctx.who, body, headers={"Idempotency-Key": key})
        if code != 503 or not isinstance(r, dict) or r.get("error_code") != "MEDIA_WORKER_UNAVAILABLE" \
                or time.monotonic() > until:
            break
        time.sleep(BUSY_PAUSE_S)
    if code == 200 and isinstance(r, dict):
        return r
    err = (r or {}).get("error_code") if isinstance(r, dict) else None
    msg = (r or {}).get("message") if isinstance(r, dict) else None
    if err == "REAL_ASSET_MISSING":
        raise Blocked([{"asset": m.get("kind"), "unit_id": m.get("unit_id"), "need_id": m.get("need_id"), "provider_id": None,
                        "status": "MISSING", "reason": m.get("reason")} for m in (r.get("details") or {}).get("missing") or [
                            {"kind": "asset", "reason": msg}]], {})
    raise Declined(str(err or f"HTTP_{code}"), str(msg or "the creative engine gave no answer")[:300])


def _brief(ctx: Any, item: dict[str, Any], run_id: str, *, whole: bool = False) -> dict[str, Any]:
    """The stored brief. A script longer than the format allows loses its last points (named in the record), never
    half a sentence. ``whole``: a script written for this format is used as it is or not at all."""
    copy = item["copy_override"]
    # another try of a piece looks the same as the first and so asks for the same pictures (``brief.build_batch``)
    seed = (ctx.st.get("script") or {}).get("first_run") or run_id
    pts = list(copy["points"])
    one_each = item["format_key"] in ("carousel", "faceless_short", "longform_education") or (
        whole and item["format_key"] in ("presenter_short", "hybrid_short", "motion_graphic"))
    while True:
        # first a slide or scene of its own for every point, then the engine's own grouping, then fewer points
        for units in ((len(pts) + 2, None) if one_each else (None,)):
            it = {**item, "units": units, "copy_override": {**copy, "points": pts}}
            try:
                r = _call(ctx, "/sandbox/v1/creative/lab/briefs",
                          {"brand_id": ctx.runner.brand_id, "seed": f"run-{seed}", "items": [it]},
                          key=f"prod-{run_id}-brief-{len(pts)}-{units or 'auto'}")
                return {**r["briefs"][0], "_points_left_out": [p.split(":", 1)[0] for p in copy["points"][len(pts):]]}
            except Declined as e:
                if units is None and (whole or e.code != "SCRIPT_TOO_LONG_FOR_FORMAT" or len(pts) <= 3):
                    raise
                if units and e.code not in ("SCRIPT_TOO_LONG_FOR_FORMAT", "UNIT_COUNT_OUT_OF_RANGE",
                                            "NOT_ENOUGH_CONTENT"):
                    raise
        pts.pop()


def _drafts(brief: dict[str, Any], lang: str | None) -> list[str]:
    """Names of the required sentences this piece shows in a wording that no named person has approved yet."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.media.creative.language import draft, for_brand

    with for_brand(brief.get("tenant_id"), brief.get("brand_id")):
        return [("finance_disclaimer" if d["text"] == FINANCE_DISCLAIMER else "notice") + f":{lang}"
                for d in brief.get("disclaimers") or [] if lang and draft(lang, d["text"])]


def _notices(brief: dict[str, Any], lang: str | None, production: dict[str, Any]) -> list[str]:
    """Digests of the approved notices the piece shows: when one of them ends, the release holds the piece."""
    from brain_nexus.media.creative.language import for_brand, used

    with for_brand(brief.get("tenant_id"), brief.get("brand_id")):
        now = used(lang or "en", [d["text"] for d in brief.get("disclaimers") or []])
    return sorted({*(str(n["sha256"]) for n in production.get("notices_used") or []), *(n.sha256 for n in now)})


def _only_stand_ins(production: dict[str, Any]) -> bool:
    """Nothing on screen but the engine's own drawings and its mock presenter."""
    clip = (production.get("video") or {}).get("presenter") or {}
    return not (production.get("artwork") or {}).get("used_in_render") and clip.get("synthetic") is not False


def findings(report: dict[str, Any], *, simulated: bool) -> tuple[list[str], list[str]]:
    """``(holds, notes)``: the failed blocking checks a person must know, beyond the sandbox's mock voice and presenter.

    A real run is held by every one of them. A simulated run is made of stand-ins on purpose: that is noted, with what it
    means for publication, and so is a repetition when the same drawings are all there is to see. Every other defect
    holds a simulated run as well."""
    qc = report.get("qc") or {}
    if str(qc.get("verdict") or "").startswith("QC_PASSED"):
        return [], []
    holds, notes = [], []
    drawn = simulated and _only_stand_ins(report.get("production") or {})
    for c in qc.get("checks") or []:
        cid = c["check_id"]
        if c.get("passed") or c.get("severity") not in ("blocker", "major") or cid in PLACEHOLDER_HOLDS:
            continue
        if simulated and cid == STAND_IN:
            notes.append(f"{NEVER}: {c.get('detail')}"[:200])
        elif drawn and cid.split(":")[0] == "V-REPETITION":
            notes.append(f"advice, the stand-ins look alike: {cid}: {c.get('detail')}"[:200])
        else:
            holds.append(f"{cid}: {c.get('detail')}"[:200])
    return holds, notes


def _holds(report: dict[str, Any]) -> list[str]:
    """The holds of a real run."""
    return findings(report, simulated=False)[0]


def media_origin(production: dict[str, Any]) -> str:
    """The one field that says what the finished files are, in the words of the media status: ``TEST_FIXTURE`` (a stand-in
    is in them; such a piece can never be approved for publication) or ``REAL_AI_GENERATED``. Unclear counts as a fixture."""
    return "REAL_AI_GENERATED" if production.get("synthetic") is False and not production.get("fixture") else "TEST_FIXTURE"


def deliverable_files(assets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The finished files among the assets of a render, as the records name them (nothing is read or copied)."""
    out: list[dict[str, Any]] = []
    for a in assets:
        role, sha = _KEEP.get(str(a.get("role"))), a.get("asset_sha256")
        if role and sha and all(f["sha256"] != sha for f in out):
            out.append({"role": role, "sha256": sha, "mime_type": a.get("mime_type"), "duration_ms": a.get("duration_ms"),
                        "byte_size": a.get("bytes"), "synthetic": bool(a.get("synthetic", True))})
    return out


def _files(ctx: Any, assets: list[dict[str, Any]], out_dir: Path, aspect: str) -> list[dict[str, Any]]:
    """The deliverable assets, read back from the brand's store, their sha256 checked, with a copy in the run folder."""
    from brain_nexus.media.media_jobs import job_store

    store = job_store(db=ctx.co.svc.db)
    if store is None:
        raise Declined("MEDIA_STORE_NOT_CONFIGURED", "the media store is not configured")
    out_dir.mkdir(parents=True, exist_ok=True)
    out, slide = [], 0
    for a in assets:
        role = _KEEP.get(str(a.get("role")))
        sha = a.get("asset_sha256")
        if role is None or not sha or any(f["sha256"] == sha for f in out):
            continue
        if role == "slide":
            slide += 1
            role = f"slide_{slide}"
        elif role == "thumbnail":
            role = f"thumbnail_{'16x9' if aspect == '16:9' else '9x16'}"
        data = store.get(ctx.p.scope.tenant_id, ctx.runner.brand_id, sha)
        ok = hashlib.sha256(data).hexdigest() == sha
        name = f"{role}.{_EXT.get(str(a.get('mime_type')), 'bin')}"
        (out_dir / name).write_bytes(data)
        out.append({"file": name, "role": role, "mime_type": a.get("mime_type"), "sha256": sha, "bytes": len(data),
                    "sha256_verified": ok, "width": a.get("width"), "height": a.get("height"),
                    "duration_ms": a.get("duration_ms"), "publish": "BLOCKED", "synthetic": bool(a.get("synthetic", True))})
    return out


def _known_fields(item: dict[str, Any]) -> dict[str, Any]:
    """A creative engine that has no languages yet makes English pieces only: it is never asked for a Hindi one."""
    from brain_nexus.sandbox.creative_lab_router import CreativeLabItem

    if "language" not in item or "language" in CreativeLabItem.model_fields:
        return item
    if item["language"] != "en":
        raise Declined("LANGUAGE_NOT_SUPPORTED", "this creative engine cannot draw a piece in Hindi")
    return {k: v for k, v in item.items() if k != "language"}


def chapters(brief: dict[str, Any], video: dict[str, Any], first: str = "Introduction") -> list[tuple[int, str]]:
    """``(start second, title)`` of a long video, from the times it was really rendered with. No chapter is shorter than ten
    seconds, the last one included: a shorter scene belongs to the chapter before it, as in the marks of the file itself."""
    heads = {u["unit_id"]: (u.get("headline") or "").rstrip(".") for u in brief.get("units") or []}
    out: list[tuple[int, str]] = []
    for s in video.get("scenes") or []:
        at, title = int(s["start_ms"]), first if not out else heads.get(s["unit_id"], "")
        if title and (not out or at - out[-1][0] >= 10_000):  # the platform's shortest chapter
            out.append((at, title[:80]))
    if len(out) > 1 and video.get("duration_ms") and int(video["duration_ms"]) - out[-1][0] < 10_000:
        out.pop()
    return [(at // 1000, title) for at, title in out]


def with_chapters(description: str, marks: list[tuple[int, str]]) -> str:
    """The description with its chapter lines replaced by the rendered video's own times (other text untouched)."""
    line = re.compile(r"^\s*\d{1,2}:\d{2}(:\d{2})?\s+\S")
    rows = (description or "").splitlines()
    idx = [i for i, r in enumerate(rows) if line.match(r)]
    if not idx:
        return description
    new = [f"{s // 60}:{s % 60:02d} {t}" for s, t in marks] if len(marks) >= 3 else []  # planned times are never left standing
    return "\n".join([*rows[:idx[0]], *new, *(r for i, r in enumerate(rows[idx[0]:], idx[0]) if i not in idx)])


def _media_key(media: dict[str, Any]) -> str:
    """A run whose real media arrived later is rendered again with it, not answered with the earlier render."""
    return hashlib.sha256(json.dumps(media, sort_keys=True).encode()).hexdigest()[:12]


def orders_real_media(ctx: Any) -> bool:
    """This run buys its media in ``render``: no other stage may order a picture, a voice or a clip for it as well."""
    return enabled() and ctx.spec.key in FORMAT and getattr(ctx.ai, "requested_mode", "mock") == "real"


def _real_media(ctx: Any, brief: dict[str, Any], run_id: str) -> dict[str, Any] | None:
    """Order the brief's real media. ``None`` for a run that is not in real mode. A refusal sends nothing."""
    if not orders_real_media(ctx):
        return None
    from brain_nexus.core.approval_decision import is_workload

    images, limit = max(1, len(brief.get("units") or [])), REAL_PIECE[format_of(ctx)[0]]  # a picture for every scene
    limit = min(limit, int(ctx.req.get("max_microcredits") or limit))
    if is_workload(ctx.p):  # a worker carries the run out: the order is placed in the name of the person who started it
        return _order_for_starter(ctx, brief["brief_id"], run_id, images, limit)
    code, r = ctx.api.post("/sandbox/v1/media/generations", ctx.who, {
        "brand_id": ctx.runner.brand_id, "brief_id": brief["brief_id"], "max_images": images, "max_microcredits": limit,
        "confirm_spend": True, "execution_id": run_id, "automation_id": ctx.req.get("automation_id")},
        headers={"Idempotency-Key": f"prod-{run_id}-media"})
    r = r if isinstance(r, dict) else {}
    if code != 200:
        found = sorted({str(p.get("code")) for p in (r.get("details") or {}).get("problems") or []})
        return {"status": "REFUSED", "codes": found or [str(r.get("error_code") or f"HTTP_{code}")],
                "reason": str(r.get("message") or "")[:300], "provider_media": {}}
    return _made(r)


def _order_for_starter(ctx: Any, brief_id: str, run_id: str, images: int, limit: int) -> dict[str, Any]:
    from brain_nexus.media import generation as gen

    svc = ctx.co.svc
    try:
        return _made(gen.order_for_run(
            svc.db, svc.settings, tenant_id=ctx.p.scope.tenant_id, brand_id=ctx.runner.brand_id, run_id=run_id,
            brief_id=brief_id, max_images=images, max_microcredits=limit, automation_id=ctx.req.get("automation_id"),
            correlation_id=f"production-{run_id}"))
    except gen.GenerationRefused as e:
        return {"status": "REFUSED", "codes": sorted({str(p.get("code")) for p in e.problems}) or [e.code],
                "reason": e.message[:300], "provider_media": {}}


def _made(r: dict[str, Any]) -> dict[str, Any]:
    return {"status": r["status"], "codes": [], "reason": r.get("stopped_by") or "", "generation_run_id": r["run_id"],
            "max_microcredits": r["max_microcredits"], "selection": r["selection"],
            "items": [{k: i.get(k) for k in ("need_id", "role", "unit_id", "status", "reason", "provider_id", "model_id",
                                             "asset_sha256", "required", "replayed", "route")} for i in r["items"]],
            "clips": r.get("clips") or [], "provider_media": r["provider_media"]}


def _real_item(ctx: Any, run_id: str, *, financial: bool) -> dict[str, Any]:
    """The Creative Lab item of a real run: exactly the words of its script."""
    from brain_nexus.agents.central_brain.production_script import copy_of
    from brain_nexus.media.creative.brief import CopyOverride

    fmt, platform, aspect = format_of(ctx)
    copy = copy_of(ctx.st["script"], run_id)
    if "pictures" not in CopyOverride.model_fields:
        copy.pop("pictures")
    ask = ctx.req.get("design") or {}
    if ask.get("background"):  # "auto" is never stored
        copy["background"] = ask["background"]
    return {**({"language": ctx.req["language"]} if ctx.req.get("language") else {}), "topic": str(ctx.req["topic"]).strip()[:120],
            "format_key": fmt, "platform": platform, "aspect": aspect, "category": "finance" if financial else "general",
            **{k: ask[k] for k in ("calc_kind", "calc_inputs") if ask.get(k)}, "copy_override": copy}


def _missing(real: dict[str, Any]) -> list[dict[str, Any]]:
    """Every asset the piece cannot do without that is not there: which, from whom, why."""
    gone = [{"asset": i["role"], "unit_id": i["unit_id"], "need_id": i["need_id"], "provider_id": i["provider_id"],
             "status": i["status"], "reason": str(i.get("reason") or "")[:200]}
            for i in real.get("items") or [] if i["required"] and i["status"] != "READY"]
    if not gone and real["status"] != "COMPLETE":
        gone = [{"asset": "all", "unit_id": None, "need_id": None, "provider_id": None, "status": real["status"],
                 "reason": ", ".join(real.get("codes") or []) or real.get("reason") or "refused"}]
    return gone


def render(ctx: Any, rec: Any) -> dict[str, Any] | None:
    """Make this run's media with the creative engine. ``None`` when it is off for this process; ``Declined`` when it
    cannot make the piece. Fills ``rec`` in the shape the package and the content pages read."""
    if not enabled() or ctx.spec.key not in FORMAT:
        return None
    from brain_nexus.scenarios.runner import _Held, is_financial

    must = orders_real_media(ctx)  # a real run has no stand-in: what cannot be made ends it

    full, run_id = ctx.st["full"], ctx.runner.out_dir.name
    lang = ctx.req.get("language")
    try:
        item = _known_fields(_real_item(ctx, run_id, financial=is_financial(full))) if must else _known_fields(order(ctx.spec.key, str(ctx.req["topic"]), full, _titles(ctx, full),
                                   financial=is_financial(full), run_id=run_id, language=lang, form=format_of(ctx)))
    except Declined as e:
        if e.code != "WORDING_MISSING":
            raise
        raise _Held(f"WORDING_MISSING: {e.message}; add and approve Hindi knowledge on it (nothing was translated)",
                    {**rec.evidence, "language": lang, "design": {"status": "NOT_MADE", "code": e.code,
                                                                  "reason": e.message}}) from e
    simulated = not must
    # what the piece says about its topic: its points, and of a written script the key message that ties them together
    said = [*item["copy_override"]["points"], *([str((ctx.st.get("script") or {}).get("key_message") or "")] if must else [])]
    uncovered = "" if _covers(item["topic"], said) else (
        f"no approved knowledge in this script is about \"{item['topic']}\"; add and approve knowledge on it, "
        "or choose another topic")
    if must and uncovered:  # known before pictures and voice are ordered, so nobody pays for them
        raise Declined("TOPIC_NOT_COVERED", uncovered)
    brief = _brief(ctx, item, run_id, whole=must)
    aspect = item["aspect"]
    lab = "/sandbox/v1/creative/lab"
    real = _real_media(ctx, brief, run_id)
    if real and (gone := _missing(real)):
        raise Blocked(gone, {"brief_id": brief["brief_id"], "real_media": {k: v for k, v in real.items() if k != "provider_media"}})
    media = {"provider_media": real["provider_media"]} if real and real["provider_media"] else {}
    if must:
        media["require_real"] = True
    rep = _call(ctx, f"{lab}/productions", {"brand_id": ctx.runner.brand_id, "brief_id": brief["brief_id"],
                                            "aspects": [aspect], "request_artwork": False, "ai_advisory": False, **media},
                key=f"prod-{run_id}-design" + (f"-{_media_key(media)}" if media else ""))
    repaired = None
    if findings(rep, simulated=simulated)[0]:  # one bounded repair; a report that still fails stays held for a person
        try:
            fixed = _call(ctx, f"{lab}/qc/{rep['summary']['report_id']}/repair",
                          {"brand_id": ctx.runner.brand_id, "ai_advisory": False}, key=f"prod-{run_id}-repair")
            repaired = {"from_report": rep["summary"]["report_id"], "attempts": fixed.get("attempts_used")}
            rep = fixed["final"]
        except Declined as e:
            repaired = {"refused": e.code}
    production, (holds, notes) = rep.get("production") or {}, findings(rep, simulated=simulated)
    origin = media_origin(production)
    fixture = origin == "TEST_FIXTURE"
    if uncovered:
        holds.insert(0, f"TOPIC_NOT_COVERED: {uncovered}")
    if must and ((rep.get("production") or {}).get("synthetic", True) or (rep.get("summary") or {}).get("synthetic", True)):
        raise Blocked([{"asset": "file", "unit_id": None, "need_id": None, "provider_id": None, "status": "SYNTHETIC",
                        "reason": "the finished file contains simulated material"}], {"brief_id": brief["brief_id"]})
    files = _files(ctx, production.get("assets") or [], ctx.st["dir"] / "artifacts" / "media", aspect)
    main = [f for f in files if f["role"] in ("video", "static_creative") or f["role"].startswith("slide_")
            or (item["format_key"] == "youtube_thumbnail" and f["role"].startswith("thumbnail_"))]
    if not main:
        raise Declined("NO_MEDIA_RENDERED", "the creative engine stored no finished file")
    units = brief.get("units") or []
    design = {"status": "MADE", "engine": "media.creative", "brief_id": brief["brief_id"],
              "format": item["format_key"], "layout": ((brief.get("visual") or {}).get("design") or {}).get("layout_family"),
              "report_id": rep["summary"]["report_id"], "media_origin": origin,
              # of a fixture only the layout is scored: never a quality for publication, and never shown as one
              "score": (rep.get("qc") or {}).get("rubric_score") or rep["summary"]["score"] if fixture and simulated
              else rep["summary"]["score"],
              "publication_score": None if fixture else rep["summary"]["score"],
              "score_text": f"not applicable ({NEVER})" if fixture else f"{rep['summary']['score']}/100", "notes": notes,
              "verdict": rep["summary"]["verdict"], "holds": holds,
              "placeholders": [c["check_id"] for c in (rep.get("qc") or {}).get("checks") or []
                               if not c.get("passed") and c.get("check_id") in PLACEHOLDER_HOLDS],
              "draft_wording": _drafts(brief, lang),
              "notices_used": _notices(brief, lang, production),
              "main_sha256": [f["sha256"] for f in main], "repair": repaired, "points_left_out": brief["_points_left_out"] or [],
              "real_media": {k: v for k, v in real.items() if k != "provider_media"} if real else None,
              "media_job_id": (production.get("media_job") or {}).get("job_id"),
              "alt_texts": [". ".join(x.rstrip(".") for x in (u.get("headline"), u.get("body")) if x)[:300]
                            for u in units]}
    if ctx.spec.key == "longform":
        design["chapters"] = [list(x) for x in chapters(
            brief, production.get("video") or {}, str(ctx.req["topic"])[:80] if lang == "hi" else "Introduction")]
    ok = all(f["sha256_verified"] for f in files)
    kind = "with real provider media" if media else "synthetic"
    rec.artifacts += [f"artifacts/media/{f['file']}" for f in files]
    rec.evidence = {"renderer": "creative_engine", "full_render": True, "design": design, "pending": [],
                    "checks": {"sha256_verified": ok}, "issues": holds, "notes": notes,
                    "bundles": [{"kind": item["format_key"], "workflow_id": ctx.spec.workflow_id,
                                 "status": "RENDERED" if not holds else "RENDERED_WITH_ISSUES",
                                 "reason": f"designed and rendered by the creative engine ({kind}; publish BLOCKED)",
                                 "publish": "BLOCKED", "approval_effect": "NONE", "files": files,
                                 "real_media_verified": ok}],
                    "note": "words from the run's own script; layout, motion and captions by the creative engine"}
    ctx.runner._art(ctx.st, rec, "render.json", rec.evidence)
    rec.reason = (f"designed and rendered: {', '.join(f['file'] for f in main)}; quality for publication: {design['score_text']}"
                  + ("" if not design["placeholders"] else
                     "; the sandbox's placeholder voice or presenter must be replaced before release")
                  + f" ({kind}, publish BLOCKED)")
    return design


__all__ = ["Declined", "FORMAT", "chapters", "enabled", "findings", "media_origin", "order", "orders_real_media", "points",
           "render", "sentences", "with_chapters"]
