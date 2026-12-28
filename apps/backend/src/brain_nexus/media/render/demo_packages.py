"""Offline synthetic demonstration packages for the six content types (home lane C, 2026-12-21; sandbox, pre-T00).

``build_demo_packages(out_dir, types)`` renders one COMPLETE output package per content type with the real local
renderers and the real W08/W09/W10 step handlers on a fixed synthetic topic (``media.render.samples``), then checks it
with :func:`production_package.build_package`:

* ``whatsapp``   message text (SANDBOX 1,000-char limit, disclaimer) + 1:1 image card (W06 static render)
* ``shorts``     9:16 H.264 MP4 + SRT/VTT + title/description/tags (A28 C027 handler) + 9:16 thumbnail + voiceover prep
* ``longform``   16:9 MP4 + chapters + SRT/VTT + metadata + 16:9 thumbnail + optional presenter slot (mock)
* ``static``     1:1 PNG (W10 design render) + caption + alt text + palette membership (G7)
* ``carousel``   N slide PNGs + contact sheet + sequence manifest + caption + alt texts + palette consistency (G7)
* ``presenter``  presenter (avatar) segment request (mock, nothing generated) + script + SRT/VTT + duration bound

No gateway is bound: every image / speech / presenter request is PREPARED and recorded with ``decision: NOT_SENT`` (zero
provider requests, zero network calls, zero spend). Every file is synthetic, ``publish: BLOCKED``; the packages are
demonstrations, never evidence. Output goes only to the directory given by the caller (the CLI refuses the
repository and ``.local``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from brain_nexus.agents.central_brain import production_package as pkg

AS_OF = "2026-12-21T00:00:00Z"
TENANT, BRAND = "demo-tenant-synthetic", "demo-brand-synthetic"
_EXT = {"video/mp4": "mp4", "image/png": "png", "image/jpeg": "jpg", "application/x-subrip": "srt", "text/vtt": "vtt",
        "audio/wav": "wav", "audio/x-wav": "wav", "application/json": "json"}


from brain_nexus.media.render.samples import _RT  # noqa: E402  (local synthetic runtime: no provider, no gateway)


def _ctx(root: Path) -> Any:
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.store import LocalAssetStore

    return P.RenderContext(store=LocalAssetStore(root / "_store"), tenant_id=TENANT, brand_id=BRAND, as_of=AS_OF,
                           recorded_by="demo_packages (home lane C)", correlation_id="demo-packages")


def _export(ctx: Any, bundles: list[Any], d: Path, prefix: str) -> list[dict[str, Any]]:
    """Write every asset of the bundles into ``d``; re-read and sha256-verify; return file records."""
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for b in bundles:
        for a in b.assets:
            data = ctx.store.get(ctx.tenant_id, ctx.brand_id, a.asset_sha256)
            name = f"{prefix}_{a.role}.{_EXT.get(a.mime_type, 'bin')}"
            (d / name).write_bytes(data)
            back = (d / name).read_bytes()
            rec = {"file": name, "role": a.role, "mime_type": a.mime_type, "sha256": a.asset_sha256,
                   "bytes": len(back), "sha256_verified": hashlib.sha256(back).hexdigest() == a.asset_sha256,
                   "width": a.width, "height": a.height, "duration_ms": a.duration_ms, "synthetic": a.synthetic,
                   "publish": a.publish_status}
            if a.mime_type in ("application/x-subrip", "text/vtt"):
                rec["text"] = back.decode("utf-8")
            out.append(rec)
    return out


def _w10(fmt: str) -> tuple[Any, Any, Any]:
    from brain_nexus.agents.central_brain import skills_creative as c
    from brain_nexus.media.render.samples import SYNTHETIC_TITLE, SYNTHETIC_TOPIC

    pts = (c.CopyPoint(item_id="k1", title="Interest on interest",
                       text="Compound interest adds each period's interest to the balance."),
           c.CopyPoint(item_id="k2", title="Time", text="A longer period gives compounding more steps."),
           c.CopyPoint(item_id="k3", title="Rate", text="A higher rate grows the balance faster each period."))
    prof = c.profile_for("whatsapp", fmt)
    concept = c.visual_concept(_RT(), c.ConceptInput(
        title=SYNTHETIC_TITLE, topic=SYNTHETIC_TOPIC, platform="whatsapp", format=fmt, profile=prof, brand_style=(),
        point_ids=tuple(p.item_id for p in pts), financial=True, audience_available=False)).output
    deck = c.copy_deck(_RT(), c.CopyInput(title=SYNTHETIC_TITLE, topic=SYNTHETIC_TOPIC, platform="whatsapp",
                                          format=fmt, slide_plan=concept.slide_plan, points=pts, financial=True,
                                          caption_limit_chars=1000)).output
    design = c.design_assets(_RT(), c.DesignInput(
        title=deck.title, format=fmt, profile=prof, palette=concept.palette, typography=concept.typography,
        mood=concept.mood, imagery=concept.imagery, slides=deck.slides, concept_sha256=concept.concept_sha256,
        copy_sha256=deck.copy_sha256)).output
    return concept, deck, design


def _metadata(title: str, topic: str, beats: Any, *, long_form: bool, chapters: tuple[dict[str, Any], ...] = (),
              assets: dict[str, str] | None = None) -> dict[str, Any]:
    from brain_nexus.agents.central_brain import skills_video as v

    out = v.youtube_metadata(_RT(), v.MetadataInput(
        title=title, topic=topic, keywords=("compound", "interest"), beats=tuple(beats), financial=True,
        format_limit_chars=5000, assets=assets or {}, max_rounds=1, long_form=long_form, chapters=chapters)).output
    return {"title": out.title, "description": out.description, "hashtags": list(out.hashtags),
            "checks": out.checks, "payload_sha256": out.payload_sha256}


def _chapters(shots: Any, *, min_s: float = pkg.MIN_CHAPTER_S) -> tuple[dict[str, Any], ...]:
    """Deterministic chapters from storyboard shots: merge consecutive shots until each chapter is >= ``min_s``."""
    out: list[dict[str, Any]] = []
    start, label = None, None
    total = max((float(s.end_s) for s in shots), default=0.0)
    for s in shots:
        if start is None:
            start, label = float(s.start_s), (" ".join(s.on_screen_lines) or s.layout)[:48]
        if float(s.end_s) - start >= min_s and total - float(s.end_s) >= min_s:
            out.append({"title": label, "start_s": int(start)})
            start = None
    if start is not None:
        out.append({"title": label, "start_s": int(start)})
    if out:
        out[0]["start_s"] = 0
    return tuple(out)


def _write_package(d: Path, package: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    doc = {**package, **extra, "network_calls": 0, "published": False}
    for f in doc.get("files", []):
        f.pop("text", None)
    (d / "package.json").write_text(json.dumps(doc, indent=2, sort_keys=True, default=str), encoding="utf-8")
    return doc


def _whatsapp(ctx: Any, d: Path, small: bool) -> dict[str, Any]:  # noqa: ARG001
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.media import provider_tasks
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render.pipelines import request_image

    title = "Compound interest in 3 points"
    text = (f"*{title}*\n\n• Interest is added to the balance each period.\n• The next period's interest is "
            "computed on the larger balance.\n• Time matters more than the starting amount.\n\n"
            f"_{FINANCE_DISCLAIMER}_\n\n(SYNTHETIC SAMPLE: not client content)")
    card = X.render_w06_static(ctx, headline=title, body="Interest earns interest over time.",
                               footer="Educational content only. Not financial advice.",
                               layout_name="gradient_brand",
                               compositor_template="editorial_news",
                               compositor_kwargs={"category": "Education", "source": "Inside Edge",
                                                  "pull_quote": "Interest earns interest over time"})
    w, h = provider_tasks.provider_image_size(1080, 1080)
    img = request_image(ctx, provider_tasks.ImageTask(task_id="demo-wa-card", brief="Flat abstract shapes, no text",
                                                      width=w, height=h, purpose="feed_visual"))
    files = _export(ctx, [card], d, "whatsapp")
    (d / "message.txt").write_text(text, encoding="utf-8")
    p = pkg.build_package("whatsapp", title=title, text=text, files=files, provider_tasks=[img],
                          render_status=[card.status])
    return _write_package(d, p, {"message_file": "message.txt", "delivery_frame": "1080x1080",
                                 "provider_image_size": f"{w}x{h}"})


def _video(ctx: Any, d: Path, small: bool, long: bool) -> dict[str, Any]:
    from brain_nexus.media import provider_tasks
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render import samples
    from brain_nexus.media.render.pipelines import request_image

    if long:
        sb, cap, cover = samples.w08_outputs()
        beats = samples._beats(True)
        video = P.render_longform_from_w08(ctx, sb, cap, dims=(480, 270) if small else None)
        thumb = P.render_thumbnail_from_cover(ctx, cover, fmt="long_video", workflow_id="W08",
                                              layout_name="gradient_brand")
        frame, wf, kind = (1280, 720), "W08", "longform"
    else:
        sb, cap, cover = samples.w09_outputs()
        beats = samples._beats(False)
        video = P.render_short_from_w09(ctx, sb, cap, dims=(270, 480) if small else None)
        thumb = P.render_thumbnail_from_cover(ctx, cover, fmt="short_video", workflow_id="W09",
                                              layout_name="dark_modern")
        frame, wf, kind = (1080, 1920), "W09", "shorts"
    vo = X.prepare_voiceover(ctx, segments=X.segments_from_shots(sb.shots), workflow_id=wf, task_id=f"demo-{kind}-vo")
    w, h = provider_tasks.provider_image_size(*frame)
    img = request_image(ctx, provider_tasks.ImageTask(task_id=f"demo-{kind}-img", brief="Calm abstract background",
                                                      width=w, height=h, purpose="thumbnail"))
    files = _export(ctx, [video, thumb], d, kind)
    shas = {f["role"]: f["sha256"] for f in files}
    chapters = _chapters(sb.shots) if long else ()
    meta = _metadata(samples.SYNTHETIC_TITLE, samples.SYNTHETIC_TOPIC, beats, long_form=long, chapters=chapters,
                     assets={"storyboard": sb.storyboard_sha256, "render_manifest": shas.get("video", ""),
                             "captions": shas.get("srt", ""),
                             "cover": shas.get("thumbnail_16x9" if long else "thumbnail_9x16", "")})
    (d / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    presenter = None
    if long:
        presenter = _presenter_task(ctx, "Welcome. In this lesson we look at how compound interest works. "
                                         "Educational content only. Not financial advice.", "W08", "long_form_intro")
    p = pkg.build_package(kind, title=meta["title"], text=meta["description"], files=files, metadata=meta,
                          presenter=presenter, voiceover={"status": vo.status, **vo.checks},
                          provider_tasks=[img, *vo.provider_tasks, *([presenter] if presenter else [])],
                          render_status=[video.status, thumb.status])
    return _write_package(d, p, {"metadata_file": "metadata.json", "workflow_id": wf,
                                 "delivery_frame": f"{frame[0]}x{frame[1]}", "provider_image_size": f"{w}x{h}",
                                 "render_status": video.status, "render_reason": video.reason,
                                 "voiceover_status": vo.status})


def _presenter_task(ctx: Any, script: str, wf: str, use: str) -> dict[str, Any]:
    from brain_nexus.media import video_tasks
    from brain_nexus.media.render.presenter_video import generate_presenter_video

    task = video_tasks.AvatarVideoTask(task_id=f"demo-presenter-{use}"[:64], script=script,
                                       avatar_id=video_tasks.MOCK_AVATAR, voice_id=video_tasks.MOCK_VOICE,
                                       aspect_ratio="16:9", use=use)  # type: ignore[arg-type]
    r = generate_presenter_video(ctx, task, provider_id="mock", workflow_id=wf, consents={})
    return {**r, "script": script, "provider_id": "mock"}


def _w10_pkg(ctx: Any, d: Path, small: bool, carousel: bool) -> dict[str, Any]:  # noqa: ARG001
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.render import production as X

    fmt = "carousel" if carousel else "static_post"
    concept, deck, design = _w10(fmt)
    b = (X.render_carousel(ctx, design, profile_key="whatsapp:carousel") if carousel
         else P.render_w10_design(ctx, design, profile_key="whatsapp:static_post"))
    kind = "carousel" if carousel else "static"
    files = _export(ctx, [b], d, kind)
    (d / "caption.txt").write_text(deck.caption, encoding="utf-8")
    p = pkg.build_package(kind, title=deck.title, text=deck.caption, files=files,
                          design=design.model_dump(mode="json"), palette=dict(concept.palette),
                          alt_texts=[a.alt_text for a in design.assets], render_status=[b.status])
    return _write_package(d, p, {"caption_file": "caption.txt", "render_status": b.status, "render_reason": b.reason,
                                 "palette_source": concept.palette_source})


def _presenter(ctx: Any, d: Path, small: bool) -> dict[str, Any]:  # noqa: ARG001
    from brain_nexus.media import subtitles
    from brain_nexus.media.render.pipelines import _store

    script = ("Hello. This is a short presenter segment about compound interest. Interest is added to the balance, "
              "and the next period's interest is computed on the larger balance. Educational content only. "
              "Not financial advice.")
    r = _presenter_task(ctx, script, "W08", "presenter_segment")
    segs = [subtitles.ScriptSegment(text=t.strip() + ".") for t in script.split(".") if t.strip()]
    cues = subtitles.cues_from_script(segs)
    srt = _store(ctx, "srt", subtitles.render_srt(cues).encode(), synthetic=True, text_kind="srt",
                 label="presenter captions (SRT, script timing)")
    vtt = _store(ctx, "vtt", subtitles.render_vtt(cues, language="en").encode(), synthetic=True, text_kind="vtt",
                 label="presenter captions (WebVTT, script timing)")
    from brain_nexus.media.render.pipelines import RenderBundle

    files = _export(ctx, [RenderBundle(kind="voiceover", workflow_id="W08", status="RENDERED", reason="captions",
                                       assets=(srt, vtt))], d, "presenter")
    (d / "script.txt").write_text(script, encoding="utf-8")
    (d / "presenter_request.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    p = pkg.build_package("presenter", title="Presenter segment (mock)", text=script, files=files, presenter=r,
                          provider_tasks=[r])
    return _write_package(d, p, {"script_file": "script.txt", "request_file": "presenter_request.json",
                                 "video_generated": False, "consent": "NOT_RECORDED (mock avatar; real use needs an "
                                                                      "owner-recorded consent)"})


BUILDERS = {"whatsapp": _whatsapp, "shorts": lambda c, d, s: _video(c, d, s, False),
            "longform": lambda c, d, s: _video(c, d, s, True), "static": lambda c, d, s: _w10_pkg(c, d, s, False),
            "carousel": lambda c, d, s: _w10_pkg(c, d, s, True), "presenter": _presenter}


def build_demo_packages(out_dir: Path, types: list[str] | tuple[str, ...] = pkg.CONTENT_TYPES, *,
                        small: bool = False) -> dict[str, Any]:
    """Render the packages into ``out_dir/<type>/`` and write ``out_dir/index.json``. Returns the index."""
    unknown = [t for t in types if t not in BUILDERS]
    if unknown:
        raise ValueError(f"unknown content type(s): {unknown}; choose from {list(BUILDERS)}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = _ctx(out_dir)
    index: dict[str, Any] = {"packages": {}, "synthetic": True, "publish": "BLOCKED", "evidence_effect": "NONE",
                             "network_calls": 0, "published": False, "as_of": AS_OF, "rules_version": pkg.RULES_VERSION}
    sent = 0
    try:
        for t in types:
            doc = BUILDERS[t](ctx, out_dir / t, small)
            tasks = doc.get("provider_tasks") or []
            sent += sum(1 for x in tasks if x.get("decision") not in ("NOT_SENT", "HOLD", None))
            index["packages"][t] = {"dir": t, "complete": doc["complete"], "missing": doc["missing"],
                                    "failing": doc["failing"], "files": len(doc["files"]),
                                    "provider_tasks_prepared": len(tasks), "synthetic": True}
    finally:
        ctx.cleanup()
    index["provider_requests_sent"] = sent
    index["all_complete"] = all(p["complete"] for p in index["packages"].values())
    (out_dir / "index.json").write_text(json.dumps(index, indent=2, sort_keys=True), encoding="utf-8")
    return index


COMPOSITOR_TEMPLATES = ("editorial_news", "premium_infographic", "step_explanation", "thumbnail_bold",
                        "carousel_cover", "carousel_content", "carousel_data", "carousel_takeaway")


def _whatsapp_for_topic(ctx: Any, d: Path, topic_entry: dict[str, Any], template: str) -> dict[str, Any]:
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.media import provider_tasks
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render.pipelines import request_image

    pts = topic_entry["copy_points"]
    title = topic_entry["title"].replace(" (SYNTHETIC SAMPLE)", "")
    body = " ".join(d for _, d in pts[:2])
    text = (f"*{title}*\n\n" + "\n".join(f"• {d}" for _, d in pts) +
            f"\n\n_{FINANCE_DISCLAIMER}_\n\n(SYNTHETIC SAMPLE: not client content)")
    card = X.render_w06_static(ctx, headline=title, body=body,
                               footer="Educational content only. Not financial advice.",
                               layout_name="gradient_brand", compositor_template=template,
                               compositor_kwargs={"category": "Education", "source": "Inside Edge",
                                                  "pull_quote": pts[0][1] if pts else ""})
    w, h = provider_tasks.provider_image_size(1080, 1080)
    img = request_image(ctx, provider_tasks.ImageTask(task_id=f"bench-wa-{_slug(topic_entry['topic'])}",
                                                      brief="Abstract shapes", width=w, height=h, purpose="feed_visual"))
    files = _export(ctx, [card], d, "whatsapp")
    (d / "message.txt").write_text(text, encoding="utf-8")
    p = pkg.build_package("whatsapp", title=title, text=text, files=files, provider_tasks=[img],
                          render_status=[card.status])
    return _write_package(d, p, {"topic": topic_entry["topic"], "template": template})


def _static_for_topic(ctx: Any, d: Path, topic_entry: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.render import samples

    design = samples.w10_for_topic(topic_entry, "static_post")
    b = P.render_w10_design(ctx, design, profile_key="whatsapp:static_post")
    files = _export(ctx, [b], d, "static")
    caption = topic_entry["title"]
    if design.layouts:
        for el in design.layouts[0].elements:
            if el.role == "headline" and el.text:
                caption = el.text
                break
    (d / "caption.txt").write_text(caption, encoding="utf-8")
    p = pkg.build_package("static", title=topic_entry["title"], text=caption, files=files, render_status=[b.status])
    return _write_package(d, p, {"topic": topic_entry["topic"]})


def _carousel_for_topic(ctx: Any, d: Path, topic_entry: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render import samples

    design = samples.w10_for_topic(topic_entry, "carousel")
    b = X.render_carousel(ctx, design, profile_key="whatsapp:carousel")
    files = _export(ctx, [b], d, "carousel")
    p = pkg.build_package("carousel", title=topic_entry["title"], text="", files=files, render_status=[b.status])
    return _write_package(d, p, {"topic": topic_entry["topic"]})


def _shorts_for_topic(ctx: Any, d: Path, topic_entry: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.media import provider_tasks
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render import samples
    from brain_nexus.media.render.pipelines import request_image

    sb, cap, cover = samples.w09_for_topic(topic_entry)
    beats = samples._topic_beats(topic_entry, False)
    video = P.render_short_from_w09(ctx, sb, cap)
    thumb = P.render_thumbnail_from_cover(ctx, cover, fmt="short_video", workflow_id="W09",
                                          layout_name="dark_modern")
    vo = X.prepare_voiceover(ctx, segments=X.segments_from_shots(sb.shots), workflow_id="W09",
                             task_id=f"bench-shorts-{_slug(topic_entry['topic'])}")
    w, h = provider_tasks.provider_image_size(1080, 1920)
    img = request_image(ctx, provider_tasks.ImageTask(task_id=f"bench-shorts-img-{_slug(topic_entry['topic'])}",
                                                      brief="Abstract background", width=w, height=h,
                                                      purpose="thumbnail"))
    files = _export(ctx, [video, thumb], d, "shorts")
    shas = {f["role"]: f["sha256"] for f in files}
    meta = _metadata(topic_entry["title"], topic_entry["topic"], beats, long_form=False,
                     assets={"storyboard": sb.storyboard_sha256, "render_manifest": shas.get("video", ""),
                             "captions": shas.get("srt", ""),
                             "cover": shas.get("thumbnail_9x16", "")})
    (d / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    p = pkg.build_package("shorts", title=meta["title"], text=meta["description"], files=files, metadata=meta,
                          voiceover={"status": vo.status, **vo.checks}, provider_tasks=[img, *vo.provider_tasks],
                          render_status=[video.status, thumb.status])
    return _write_package(d, p, {"topic": topic_entry["topic"]})


def _longform_for_topic(ctx: Any, d: Path, topic_entry: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.media import provider_tasks
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render import samples
    from brain_nexus.media.render.pipelines import request_image

    sb, cap, cover = samples.w08_for_topic(topic_entry)
    beats = samples._topic_beats(topic_entry, True)
    video = P.render_longform_from_w08(ctx, sb, cap)
    thumb = P.render_thumbnail_from_cover(ctx, cover, fmt="long_video", workflow_id="W08",
                                          layout_name="gradient_brand")
    vo = X.prepare_voiceover(ctx, segments=X.segments_from_shots(sb.shots), workflow_id="W08",
                             task_id=f"bench-lf-{_slug(topic_entry['topic'])}")
    w, h = provider_tasks.provider_image_size(1920, 1080)
    img = request_image(ctx, provider_tasks.ImageTask(task_id=f"bench-lf-img-{_slug(topic_entry['topic'])}",
                                                      brief="Background", width=w, height=h, purpose="thumbnail"))
    files = _export(ctx, [video, thumb], d, "longform")
    shas = {f["role"]: f["sha256"] for f in files}
    chapters = _chapters(sb.shots)
    meta = _metadata(topic_entry["title"], topic_entry["topic"], beats, long_form=True, chapters=chapters,
                     assets={"storyboard": sb.storyboard_sha256, "render_manifest": shas.get("video", ""),
                             "captions": shas.get("srt", ""),
                             "cover": shas.get("thumbnail_16x9", "")})
    (d / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    p = pkg.build_package("longform", title=meta["title"], text=meta["description"], files=files, metadata=meta,
                          voiceover={"status": vo.status, **vo.checks}, provider_tasks=[img, *vo.provider_tasks],
                          render_status=[video.status, thumb.status])
    return _write_package(d, p, {"topic": topic_entry["topic"]})


def _slug(topic: str) -> str:
    return topic.replace(" ", "-")[:20]


def build_benchmark(out_dir: Path) -> dict[str, Any]:
    """Generate the Phase E 26-deliverable benchmark across 5 topics and varied layouts."""
    from brain_nexus.media.render.samples import TOPIC_BANK

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = _ctx(out_dir)
    deliverables: list[dict[str, Any]] = []
    templates = list(COMPOSITOR_TEMPLATES)
    try:
        for i, te in enumerate(TOPIC_BANK[:5]):
            s = _slug(te["topic"])
            tmpl = templates[i % len(templates)]
            d = out_dir / f"whatsapp_{s}"
            deliverables.append({"type": "whatsapp", "topic": te["topic"],
                                 "package": _whatsapp_for_topic(ctx, d, te, tmpl)})

        for i, te in enumerate(TOPIC_BANK[:5]):
            s = _slug(te["topic"])
            d = out_dir / f"static_{s}"
            deliverables.append({"type": "static", "topic": te["topic"],
                                 "package": _static_for_topic(ctx, d, te)})

        for i, te in enumerate(TOPIC_BANK[:2]):
            s = _slug(te["topic"])
            d = out_dir / f"carousel_{s}"
            deliverables.append({"type": "carousel", "topic": te["topic"],
                                 "package": _carousel_for_topic(ctx, d, te)})

        for i, te in enumerate(TOPIC_BANK[:2]):
            s = _slug(te["topic"])
            d = out_dir / f"shorts_{s}"
            deliverables.append({"type": "shorts", "topic": te["topic"],
                                 "package": _shorts_for_topic(ctx, d, te)})

        for te in TOPIC_BANK[:1]:
            s = _slug(te["topic"])
            d = out_dir / f"longform_{s}"
            deliverables.append({"type": "longform", "topic": te["topic"],
                                 "package": _longform_for_topic(ctx, d, te)})

        from brain_nexus.media.render import samples, pipelines as P

        for te in TOPIC_BANK[:3]:
            s = _slug(te["topic"])
            for fmt, wf, layout, aspect in [("short_video", "W09", "dark_modern", "9x16"),
                                             ("long_video", "W08", "gradient_brand", "16x9")]:
                func = samples.w09_for_topic if fmt == "short_video" else samples.w08_for_topic
                _, _, cover = func(te)
                tb = P.render_thumbnail_from_cover(ctx, cover, fmt=fmt, workflow_id=wf, layout_name=layout)
                td = out_dir / f"thumb_{s}_{aspect}"
                files = _export(ctx, [tb], td, f"thumb_{aspect}")
                deliverables.append({"type": f"thumbnail_{aspect}", "topic": te["topic"], "files": files})
    finally:
        ctx.cleanup()

    index = {"deliverable_count": len(deliverables), "synthetic": True, "publish": "BLOCKED",
             "topics": [te["topic"] for te in TOPIC_BANK[:5]],
             "types": sorted({d["type"] for d in deliverables}),
             "deliverables": [{"type": d["type"], "topic": d["topic"]} for d in deliverables]}
    (out_dir / "benchmark_index.json").write_text(json.dumps(index, indent=2, sort_keys=True), encoding="utf-8")
    return index


__all__ = ["BUILDERS", "build_benchmark", "build_demo_packages"]
