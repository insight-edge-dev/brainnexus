"""Home lane C (2026-12-21): output packages, content-pipeline view, stage cost bounds, speech chunking and provider
image sizes (gaps G1/G2/G7). Pure tests: no Postgres, Temporal, network or provider."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import production_package as pkg
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.media import provider_tasks as pt

SRT = "1\n00:00:00,000 --> 00:00:02,000\nHello\n\n2\n00:00:02,000 --> 00:00:04,000\nWorld\n\n"
VTT = "WEBVTT\n\n1\n00:00:00.000 --> 00:00:02.000\nHello\n\n2\n00:00:02.000 --> 00:00:04.000\nWorld\n\n"
META = {"title": "Compound interest basics", "description": f"A short note.\n\n_{FINANCE_DISCLAIMER}_",
        "hashtags": ["#compound", "#interest"]}


def _video(w: int, h: int, ms: int) -> list[dict]:
    return [{"role": "video", "mime_type": "video/mp4", "width": w, "height": h, "duration_ms": ms, "sha256": "a" * 64,
             "synthetic": True},
            {"role": "srt", "mime_type": "application/x-subrip", "text": SRT, "sha256": "b" * 64},
            {"role": "vtt", "mime_type": "text/vtt", "text": VTT, "sha256": "c" * 64}]


def _thumb(w: int, h: int, role: str) -> dict:
    return {"role": role, "mime_type": "image/jpeg", "width": w, "height": h, "sha256": "d" * 64}


# ---- G1: provider image sizes --------------------------------------------------------------------------------------
@pytest.mark.parametrize("frame,size", [((1080, 1080), (1024, 1024)), ((1080, 1920), (1024, 1536)),
                                        ((720, 1280), (1024, 1536)), ((1280, 720), (1536, 1024)),
                                        ((1920, 1080), (1536, 1024))])
def test_delivery_frames_request_a_documented_provider_size(frame, size):
    got = pt.provider_image_size(*frame)
    assert got == size and got in pt.PROVIDER_IMAGE_SIZES.values() and got != frame
    assert pt.frame_orientation(*got) == pt.frame_orientation(*frame)


def test_provider_sizes_match_the_generated_ceiling_sizes():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "scripts" / "prepare_provider_config.py"
    spec = importlib.util.spec_from_file_location("ppc_home_c", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    assert {f"{w}x{h}" for w, h in pt.PROVIDER_IMAGE_SIZES.values()} == set(mod.IMAGE_SIZES)


# ---- G2: speech chunking -------------------------------------------------------------------------------------------
def test_chunks_keep_segments_whole_and_stay_within_the_realtime_limit():
    segs = [f"Segment {i}: " + "word " * 60 for i in range(40)]  # ~12,800 chars
    chunks = pt.chunk_script(segs)
    assert len(chunks) > 1 and all(c.chars <= pt.MAX_REALTIME_SCRIPT_CHARS for c in chunks)
    assert " ".join(c.text for c in chunks) == " ".join(" ".join(s.split()) for s in segs)
    flat = [i for c in chunks for i in c.segment_indices]
    assert flat == list(range(40))  # every segment exactly once, in order (none split: each fits)
    assert [c.index for c in chunks] == list(range(1, len(chunks) + 1))


def test_an_oversize_segment_is_split_at_sentences_without_losing_text():
    big = " ".join(f"Sentence number {i} explains one idea." for i in range(120))  # ~4,600 chars
    chunks = pt.chunk_script(["Intro.", big, "Outro."], max_chars=1000)
    assert all(c.chars <= 1000 for c in chunks)
    assert " ".join(c.text for c in chunks) == " ".join(["Intro.", big, "Outro."])
    assert {i for c in chunks for i in c.segment_indices} == {0, 1, 2}
    assert pt.chunk_script([]) == [] and len(pt.chunk_task_id("x" * 64, 7)) == 64


def test_chunks_pass_the_real_length_rule_the_whole_script_does_not():
    segs = ["Plain sentence about saving money regularly. " * 8] * 12  # > 2,000 chars in total
    whole = pt.VoiceTask(task_id="vo-1", script=" ".join(segs)[:pt.MAX_VOICE_CHARS], voice_id="v-approved")
    held = pt.prepare_voiceover(whole, tenant_id="t", brand_id="b", correlation_id="c", provider_id="openai",
                                approved_voices=frozenset({"v-approved"}))
    assert held.status == "HELD" and held.reason.startswith("SCRIPT_TOO_LONG")
    for c in pt.chunk_script(segs):
        prep = pt.prepare_voiceover(pt.VoiceTask(task_id=pt.chunk_task_id("vo-1", c.index), script=c.text,
                                                 voice_id="v-approved"), tenant_id="t", brand_id="b",
                                    correlation_id="c", provider_id="openai",
                                    approved_voices=frozenset({"v-approved"}))
        assert prep.status == "PREPARED" and prep.request.max_output_units <= 4096
        assert len(prep.request.input_texts[0]) <= pt.MAX_REALTIME_SCRIPT_CHARS


# ---- packages --------------------------------------------------------------------------------------------------
def _ok(p: dict) -> None:
    assert p["complete"], (p["missing"], p["failing"])
    assert p["synthetic"] is True and p["publish"] == "BLOCKED" and p["evidence_effect"] == "NONE"
    assert p["approval"] == "PENDING_INDEPENDENT_HUMAN"


def test_whatsapp_package_text_card_limit_and_disclaimer():
    card = [{"role": "static_creative", "mime_type": "image/png", "width": 1080, "height": 1080, "sha256": "e" * 64}]
    _ok(pkg.build_package("whatsapp", text=f"*Title*\n\nBody.\n\n_{FINANCE_DISCLAIMER}_", files=card))
    long = pkg.build_package("whatsapp", text="x" * 1001 + FINANCE_DISCLAIMER, files=card)
    assert not long["complete"] and "message_text" in long["failing"]
    nod = pkg.build_package("whatsapp", text="No disclaimer here.", files=card)
    assert nod["missing"] == ["disclaimer"]
    nocard = pkg.build_package("whatsapp", text=FINANCE_DISCLAIMER, files=[])
    assert nocard["missing"] == ["image_card"]


def test_shorts_package_needs_9x16_subtitles_metadata_and_thumbnail():
    files = _video(1080, 1920, 20_000) + [_thumb(1080, 1920, "thumbnail_9x16")]
    _ok(pkg.build_package("shorts", files=files, metadata=META, render_status=["RENDERED"]))
    wrong = pkg.build_package("shorts", files=_video(1920, 1080, 20_000) + [_thumb(1080, 1920, "thumbnail_9x16")],
                              metadata=META)
    assert "video" in wrong["failing"]
    too_long = pkg.build_package("shorts", files=_video(1080, 1920, 61_000) + [_thumb(1080, 1920, "thumbnail_9x16")],
                                 metadata=META)
    assert "video" in too_long["failing"]
    no_vtt = pkg.build_package("shorts", files=[f for f in files if f["role"] != "vtt"], metadata=META)
    assert no_vtt["missing"] == ["subtitles_vtt"]
    bad_meta = pkg.build_package("shorts", files=files, metadata={**META, "title": "t" * 101,
                                                                  "hashtags": ["#a", "#b", "#c", "#d"]})
    assert {"metadata_title", "metadata_tags"} <= set(bad_meta["failing"])
    no_meta = pkg.build_package("shorts", files=files, metadata=None)
    assert {"metadata_title", "metadata_description", "metadata_tags"} <= set(no_meta["missing"])
    issues = pkg.build_package("shorts", files=files, metadata=META, render_status=["RENDERED_WITH_ISSUES"])
    assert issues["failing"] == ["render_qa"]
    late = pkg.build_package("shorts", files=_video(1080, 1920, 3_000) + [_thumb(1080, 1920, "thumbnail_9x16")],
                             metadata=META)
    assert {"subtitles_srt", "subtitles_vtt"} <= set(late["failing"])  # last cue ends after the video


def test_longform_package_chapters_and_optional_presenter_slot():
    desc = (f"A learning video.\n\nChapters:\n0:00 Intro\n0:20 Rates\n0:45 Time\n\n_{FINANCE_DISCLAIMER}_")
    files = _video(1920, 1080, 72_000) + [_thumb(1280, 720, "thumbnail_16x9")]
    p = pkg.build_package("longform", files=files, metadata={**META, "description": desc})
    _ok(p)
    assert [c["start_s"] for c in p["checks"]["chapters"]] == [0, 20, 45]
    assert p["checks"]["presenter_slot"]["status"] == "EMPTY" and p["checks"]["presenter_slot"]["optional"]
    two = pkg.build_package("longform", files=files, metadata={**META, "description": "0:00 A\n0:30 B\n" +
                                                                                   FINANCE_DISCLAIMER})
    assert "chapters" in two["failing"]
    short = pkg.chapter_problems([{"start_s": 0, "title": "a"}, {"start_s": 5, "title": "b"},
                                  {"start_s": 30, "title": "c"}], 60_000)
    assert any("shorter than" in x for x in short)
    assert pkg.chapter_problems([{"start_s": 3, "title": "a"}], None)[1].startswith("the first chapter")
    mock = pkg.build_package("longform", files=files, metadata={**META, "description": desc},
                             presenter={"asset_is_mock": True, "decision": "ALLOW", "bound_seconds": 60})
    assert mock["checks"]["presenter_slot"]["status"] == "MOCK_REFERENCE" and mock["complete"]


def _design(colors: list[str], backgrounds: list[str]) -> dict:
    return {"layouts": [{"slide_no": i + 1, "background": bg,
                         "elements": [{"element_id": "h", "role": "headline", "color": c} for c in colors]}
                        for i, bg in enumerate(backgrounds)]}


PAL = {"primary": "#123456", "text": "#111111", "background": "#FFFFFF", "accent": "#FF8800"}


def test_static_and_carousel_palette_membership_g7():
    img = [{"role": "slide_1", "mime_type": "image/png", "width": 1080, "height": 1080, "sha256": "f" * 64}]
    text = f"Caption. {FINANCE_DISCLAIMER}"
    _ok(pkg.build_package("static", text=text, files=img, design=_design(["#123456", "#111111"], ["#FFFFFF"]),
                          palette=PAL, alt_texts=["a slide"]))
    off = pkg.build_package("static", text=text, files=img, design=_design(["#00FF00"], ["#FFFFFF"]), palette=PAL,
                            alt_texts=["a slide"])
    assert off["failing"] == ["palette_membership"] and off["checks"]["palette"]["off_palette"] == ["#00FF00"]
    assert off["checks"]["palette"]["rule_status"] == "PENDING_OWNER"
    slides = [{"role": f"slide_{i}", "mime_type": "image/png", "width": 1080, "height": 1080, "sha256": str(i) * 64}
              for i in range(1, 5)] + [{"role": "sequence_manifest", "mime_type": "application/json"}]
    good = pkg.build_package("carousel", text=text, files=slides, design=_design(["#111111"], ["#FFFFFF"] * 4),
                             palette=PAL, alt_texts=["s"] * 4)
    _ok(good)
    mixed = pkg.build_package("carousel", text=text, files=slides,
                              design=_design(["#111111"], ["#FFFFFF", "#123456", "#FFFFFF", "#FFFFFF"]), palette=PAL,
                              alt_texts=["s"] * 4)
    assert mixed["failing"] == ["palette_consistency"]
    two = pkg.build_package("carousel", text=text, files=slides[:2] + slides[-1:],
                            design=_design(["#111111"], ["#FFFFFF"] * 2), palette=PAL, alt_texts=["s"] * 2)
    assert "slides" in two["failing"]  # below the profile minimum (3)
    gap = pkg.build_package("carousel", text=text, files=[slides[0], slides[2], slides[3], slides[4]],
                            design=_design(["#111111"], ["#FFFFFF"] * 3), palette=PAL, alt_texts=["s"] * 3)
    assert "slides" in gap["failing"]  # numbering 1,3,4 is not 1..N


def test_presenter_package_is_mock_and_consent_gated():
    r = {"task_id": "p1", "decision": "NOT_SENT", "bound_seconds": 60, "billing_increment_s": 60,
         "script": f"Hello. {FINANCE_DISCLAIMER}", "provider_id": "mock", "consent_required": False}
    files = [{"role": "srt", "mime_type": "application/x-subrip", "text": SRT},
             {"role": "vtt", "mime_type": "text/vtt", "text": VTT}]
    p = pkg.build_package("presenter", files=files, presenter=r)
    _ok(p)
    assert p["checks"]["presenter_video_generated"] is False
    assert pkg.build_package("presenter", files=files, presenter={**r, "bound_seconds": None})["missing"] == [
        "duration_bound"]
    with pytest.raises(ValueError):
        pkg.build_package("podcast")


# ---- cost bounds and the pipeline view ---------------------------------------------------------------------------
def test_stage_cost_bounds_from_recorded_provenance():
    det = pkg.stage_cost({"key": "brand_memory", "provenance": {"kind": "deterministic"}})
    assert det["bound_status"] == "NO_PROVIDER_CALL" and det["estimated_upper_bound_microcredits"] == 0
    mock = pkg.stage_cost({"key": "topic_selection", "provenance": {
        "kind": "mock", "reservation": {"units": 900, "units_used": 120},
        "requests": [{"synthetic": True}, {"synthetic": True}]}})
    assert mock["bound_status"] == "MOCK_ZERO_COST" and mock["reserved_units"] == 900
    assert mock["mock_requests"] == 2 and mock["real_requests"] == 0 and mock["real_spent_microcredits"] == 0
    assert mock["estimated_upper_bound_microcredits"] is None  # UNKNOWN at real rates (no owner-verified rate)
    img = pkg.stage_cost({"key": "image_generation", "provenance": {"kind": "mock"},
                          "evidence": {"decision": "ALLOW", "asset_is_mock": True}})
    assert img["provider_requests"] == 1 and img["mock_requests"] == 1 and "IMAGE_CEILING_UNKNOWN" in img["basis"]
    vo = pkg.stage_cost({"key": "voiceover", "provenance": {"kind": "mock"},
                         "evidence": {"provider_tasks": [{"synthetic": True}] * 2,
                                      "speech_chunks": [{"chars": 2000}, {"chars": 100}]}})
    assert vo["provider_requests"] == 2 and vo["estimated_upper_bound_units"] == (3064 + 214)
    real = pkg.stage_cost({"key": "script_generation", "provenance": {
        "kind": "real", "requests": [{"synthetic": False, "cost_microcredits": 42}]}})
    assert real["bound_status"] == "REAL_SPEND_RECORDED" and real["real_spent_microcredits"] == 42


def _stages(status: dict[int, str]) -> list[dict]:
    from brain_nexus.agents.central_brain.production_b9c import STAGES

    return [{"index": i, "key": k, "name": n, "status": status.get(i, "PASS"), "reason": "r"} for i, k, n in STAGES]


def test_pipeline_view_has_fifteen_named_stages_and_aggregates_honestly():
    v = pkg.pipeline_view(_stages({8: "HELD", 16: "WAITING", 17: "PENDING"}), None, "whatsapp")
    assert [s["key"] for s in v] == [k for _, k, _, _ in pkg.PIPELINE_STAGES] and len(v) == 15
    by = {s["key"]: s for s in v}
    assert by["claim_validation"]["status"] == "HELD" and by["human_approval"]["status"] == "WAITING"
    assert by["subtitles"]["status"] == "NOT_APPLICABLE" and by["scheduling_preparation"]["status"] == "PENDING"
    assert by["quality_checks"]["status"] == "PENDING"  # no package yet
    complete = pkg.build_package("whatsapp", text=FINANCE_DISCLAIMER, files=[
        {"role": "static_creative", "mime_type": "image/png", "width": 1080, "height": 1080}])
    by2 = {s["key"]: s for s in pkg.pipeline_view(_stages({}), complete, "whatsapp")}
    assert by2["quality_checks"]["status"] == "PASS" and by2["metadata"]["status"] == "PASS"
    shorts = pkg.build_package("shorts", files=_video(1080, 1920, 20_000), metadata=None)
    by3 = {s["key"]: s for s in pkg.pipeline_view(_stages({}), shorts, "shorts")}
    assert by3["subtitles"]["status"] == "PASS" and by3["metadata"]["status"] == "HELD"
    assert by3["quality_checks"]["status"] == "HELD"
    failed = {s["key"]: s for s in pkg.pipeline_view(_stages({14: "FAILED"}), None, "shorts")}
    assert failed["rendering"]["status"] == "FAILED" and failed["subtitles"]["status"] == "FAILED"


def test_stage_errors_carry_a_code_and_a_recovery_path():
    from brain_nexus.agents.central_brain.production_b9c import _Stage, _stage_error

    held = _stage_error(_Stage(12, "image_generation", "x", status="HELD", reason="IMAGE_GENERATION_REFUSED: no"), {})
    assert held["code"] == "IMAGE_GENERATION_REFUSED" and held["recoverable"] and "never forced" in held["recovery"]
    failed = _stage_error(_Stage(14, "video_composition", "x", status="FAILED", reason="expectation failed: y"),
                          {"run": {"execution_id": "e1"}})
    assert failed["code"] == "STAGE_FAILED" and "/recovery" in failed["recovery"]
    assert _stage_error(_Stage(1, "research", "x", status="PASS"), {}) is None
