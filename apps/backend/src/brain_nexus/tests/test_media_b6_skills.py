"""Batch 6 lane D media capabilities: one acceptance test per handler (registry refs), registration, step pins that
keep the existing W08/W09/W10/W12/W26 routes, and tool allowlists. Pure tests (no Postgres, Temporal, network or
provider)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_media_b6 import MEDIA_B6_IMPLEMENTATIONS
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.media_b6_fixtures import mp4_bytes, wav_bytes

AS_OF = "2026-12-20T00:00:00Z"
SHA_A, SHA_B = "a" * 64, "b" * 64


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected in media steps")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _impl(role, cap):
    return next(i for i in MEDIA_B6_IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap))


def _run(role, cap, inp):
    impl = _impl(role, cap)
    rt = FakeRT(impl.tools)
    res = impl.handler(rt, impl.input_model.model_validate(inp))
    impl.output_model.model_validate(res.output.model_dump())
    assert set(rt.used) <= impl.tools
    return res


def _sb(durs, sid="sb1", frame=(1080, 1920)):
    return {"storyboard_id": sid, "frame": frame, "fps": 30,
            "scenes": [{"scene_id": f"s{i}", "duration_ms": d, "on_screen_text": f"t{i}"} for i, d in enumerate(durs)]}


# ---- acceptance tests named in the registry ------------------------------------------------------------------
def test_c028_pacing_manifest_deterministic_and_issues():
    good = _run("A19", "C028", {"storyboard": _sb([1500, 2500, 3000, 2000])})
    again = _run("A19", "C028", {"storyboard": _sb([1500, 2500, 3000, 2000])})
    assert good.status is ResultStatus.COMPLETED
    m = good.output.manifest
    assert m == again.output.manifest and len(m["manifest_sha256"]) == 64
    assert m["rendered"] is False and m["render_status"] == "MANIFEST_ONLY" and m["duration_ms"] == 9000
    assert m["missing_assets"] == ["s0", "s1", "s2", "s3", "voice"]  # placeholders are explicit
    bad = _run("A19", "C028", {"storyboard": _sb([5000, 400, 9000, 2000, 2000, 2000, 2000])})
    assert bad.status is ResultStatus.NEEDS_REVIEW
    kinds = {i["issue"] for i in bad.output.pacing["issues"]}
    assert kinds == {"slow_hook", "shot_too_short", "shot_too_long", "monotone_rhythm"}
    assert len(bad.output.suggestions) == len(bad.output.pacing["issues"])


def test_c025_selection_rejects_clipped_bait_and_uncleared_imagery():
    cleared = {"source": "manual_upload", "license_status": "CLEARED", "license_evidence_ref": "lic:brand/0001",
               "uses": ["youtube"]}
    inp = {"format": "long_video", "as_of": AS_OF, "concepts": [
        {"concept_id": "bait", "headline": "You won't believe this shocking secret", "keywords": ["secret"]},
        {"concept_id": "long", "headline": "word " * 23, "keywords": ["word"]},
        {"concept_id": "unknown-rights", "headline": "Index funds", "imagery": "stored_asset",
         "asset_sha256": SHA_A, "keywords": ["index", "funds"]},
        {"concept_id": "ok", "headline": "Index funds explained", "keywords": ["index", "funds"]},
        {"concept_id": "ok-asset", "headline": "Index funds basics", "imagery": "stored_asset",
         "asset_sha256": SHA_B, "provenance": cleared, "keywords": ["index"]}]}
    res = _run("A20", "C025", inp)
    v = {x.concept_id: x for x in res.output.verdicts}
    assert v["bait"].misleading_signals and not v["bait"].eligible
    assert v["long"].clipped and not v["long"].eligible
    assert v["unknown-rights"].rights["status"] == "BLOCKED" and not v["unknown-rights"].eligible
    assert v["ok"].eligible and v["ok-asset"].eligible
    assert res.output.selected_concept_id == "ok-asset"  # cleared stored imagery is eligible; shorter wins
    assert res.status is ResultStatus.NEEDS_REVIEW and res.output.profile_status == "PROPOSED"
    assert res.output.final_thumbnail_rendered is False and len(res.output.layout_preview_sha256) == 64
    none = _run("A20", "C025", {**inp, "concepts": inp["concepts"][:3]})
    assert none.status is ResultStatus.HELD and none.output.selected_concept_id is None


def test_c029_voice_held_without_approved_voice_and_wav_qa():
    base = {"tenant_id": "tenant-a", "brand_id": "brand-a1", "correlation_id": "corr-1",
            "voice": {"task_id": "vo-1", "script": "Index funds spread risk.", "voice_id": "some-voice"}}
    real = _run("A21", "C029", {**base, "provider_id": "openai"})
    assert real.status is ResultStatus.HELD and "VOICE_PENDING_OWNER" in real.output.voiceover_task["reason"]
    assert real.output.voiceover_task["idempotency_key"] is None and real.output.speech_synthesized is False
    no_audio = _run("A21", "C029", base)
    assert no_audio.status is ResultStatus.HELD and no_audio.output.voiceover_task["status"] == "PREPARED"
    assert no_audio.output.voiceover_task["sent"] is False
    good = _run("A21", "C029", {**base, "measured": inspect_bytes(wav_bytes(2.0, amplitude=0.4)).model_dump()})
    assert good.status is ResultStatus.COMPLETED and good.output.qa["verdict"] == "PASS"
    loud = _run("A21", "C029", {**base, "measured": inspect_bytes(wav_bytes(2.0, amplitude=1.5)).model_dump()})
    assert loud.status is ResultStatus.NEEDS_REVIEW and any("clipping" in x for x in loud.output.qa["violations"])
    quiet = _run("A21", "C029", {**base, "measured": inspect_bytes(wav_bytes(2.0, 22050, 0.001)).model_dump()})
    qv = " | ".join(quiet.output.qa["violations"])
    assert quiet.status is ResultStatus.NEEDS_REVIEW and "sample rate 22050" in qv and "loudness" in qv


def test_c032_localization_human_only_glossary_and_timing():
    segs = [{"text": "Index funds track a market index.", "start_ms": 0, "end_ms": 3000},
            {"text": "Fees matter over time.", "start_ms": 3000, "end_ms": 5500}]
    gl = [{"source": "index funds", "target": {"hi-IN": "इंडेक्स फंड"}}]
    ok = {"locale": "hi-IN", "translator": "translator-ref-1", "method": "human",
          "lines": ["इंडेक्स फंड बाज़ार सूचकांक को ट्रैक करते हैं।", "समय के साथ फीस मायने रखती है।"]}
    res = _run("A21", "C032", {"source_segments": segs, "target_locales": ["hi-IN", "ta-IN"], "translations": [ok],
                               "glossary": gl})
    t = {x.locale: x for x in res.output.tracks}
    assert t["hi-IN"].status == "READY" and t["hi-IN"].vtt.startswith("WEBVTT\nLanguage: hi-IN")
    assert "00:00:03.000 --> 00:00:05.500" in t["hi-IN"].vtt  # source timing kept
    assert t["ta-IN"].status == "HELD" and res.status is ResultStatus.HELD
    assert res.output.machine_translation is False
    wrong = {**ok, "lines": ["बाज़ार सूचकांक", "फीस"]}
    res2 = _run("A21", "C032", {"source_segments": segs, "target_locales": ["hi-IN"], "translations": [wrong],
                                "glossary": gl})
    assert res2.status is ResultStatus.HELD and "glossary" in res2.output.tracks[0].reasons[0]
    only = _run("A21", "C032", {"source_segments": segs, "target_locales": ["hi-IN"], "translations": [ok]})
    assert only.status is ResultStatus.NEEDS_REVIEW
    with pytest.raises(ValueError):  # machine translation cannot be declared
        _run("A21", "C032", {"source_segments": segs, "target_locales": ["hi-IN"],
                             "translations": [{**ok, "method": "machine"}]})


def test_c063_encoding_qa_from_real_mp4_metadata():
    held = _run("A22", "C063", {"format": "short_video"})
    assert held.status is ResultStatus.HELD and "NO_RENDERED_MEDIA" in held.output.defects[0]
    good = inspect_bytes(mp4_bytes(1080, 1920, 45_000))
    assert (good.width, good.height, good.duration_ms, good.video_codec, good.audio_codec) == \
        (1080, 1920, 45_000, "h264", "aac")
    ok = _run("A22", "C063", {"format": "short_video", "measured": good.model_dump(), "manifest_duration_ms": 45_000})
    assert ok.status is ResultStatus.NEEDS_REVIEW and ok.output.defects == ()
    assert ok.output.playback_tested is False and ok.output.approval_effect == "NONE"
    bad = inspect_bytes(mp4_bytes(1920, 1080, 90_000, vcodec=b"hvc1"))
    res = _run("A22", "C063", {"format": "short_video", "measured": bad.model_dump(), "manifest_duration_ms": 45_000})
    d = " | ".join(res.output.defects)
    assert res.status is ResultStatus.HELD
    assert "frame 1920x1080" in d and "aspect 16:9" in d and "above 60000ms" in d and "hevc" in d
    assert "differs from the manifest" in d
    unknown = inspect_bytes(mp4_bytes(1920, 1080, 120_000, vcodec=b"xxxx", acodec=None))
    r3 = _run("A22", "C063", {"format": "long_video", "measured": unknown.model_dump()})
    assert r3.status is ResultStatus.HELD and any("unverifiable: video codec" in x for x in r3.output.defects)


def test_c030_unknown_licence_blocks_and_cleared_needs_human():
    cleared = {"source": "third_party", "license_status": "CLEARED", "license_evidence_ref": "lic:music/42",
               "uses": ["youtube"], "expires_at": "2027-06-01T00:00:00Z"}
    res = _run("A43", "C030", {"use": "youtube", "as_of": AS_OF, "assets": [
        {"asset_sha256": SHA_A, "role": "music"},
        {"asset_sha256": SHA_B, "role": "sfx", "provenance": cleared}]})
    assert res.status is ResultStatus.HELD and res.output.blocked == (SHA_A,)
    assert "no provenance record (licence UNKNOWN)" in res.output.decisions[0]["reasons"]
    ok = _run("A43", "C030", {"use": "youtube", "as_of": AS_OF,
                              "assets": [{"asset_sha256": SHA_B, "role": "sfx", "provenance": cleared}]})
    assert ok.status is ResultStatus.NEEDS_REVIEW and ok.output.all_cleared
    assert ok.output.approval == "INDEPENDENT_HUMAN_REQUIRED"
    for prov, why in (({**cleared, "expires_at": "2026-01-01T00:00:00Z"}, "licence expired"),
                      ({**cleared, "uses": ["instagram"]}, "does not cover use"),
                      ({**cleared, "license_evidence_ref": None}, "without licence evidence"),
                      ({"source": "synthetic", "license_status": "SYNTHETIC", "synthetic": True}, "synthetic")):
        r = _run("A43", "C030", {"use": "youtube", "as_of": AS_OF,
                                 "assets": [{"asset_sha256": SHA_B, "role": "music", "provenance": prov}]})
        assert r.status is ResultStatus.HELD and any(why in x for x in r.output.decisions[0]["reasons"]), why


# ---- registration and routing ----------------------------------------------------------------------------------
def test_media_pairs_are_executable_and_test_refs_exist(reg):
    import brain_nexus.tests.test_media_b6_skills as mod

    for i in MEDIA_B6_IMPLEMENTATIONS:
        assert reg.executable_pair(i.role_id, i.capability_id)
        assert i.uses_provider is False
        for ref in i.tests:
            module, name = ref.split("::")
            assert module == "test_media_b6_skills" and callable(getattr(mod, name))
        for w in i.workflows:
            assert reg.is_mapped(i.role_id, i.capability_id, w)


@pytest.mark.parametrize("wf,platform,fmt,expected", [
    ("W08", "youtube", "long_video", "C058 C022 C052 C031 C056 C027 C039"),
    ("W09", "youtube", "short_video", "C021 C022 C051 C031 C056 C027 C039"),
    ("W10", "whatsapp", "static_post", "C023 C026 C024 C033 C036 C034"),
    ("W12", "whatsapp", None, "C018 C096 C036 C034 None None"),
    ("W26", "whatsapp", None, "C046 C034 O41 O46 C040 C035"),
])
def test_existing_step_routes_unchanged_by_media_capabilities(reg, wf, platform, fmt, expected):
    p = Planner(reg)
    got = [p.route(wf, s.index, s.owner_id, platform, fmt) for s in reg.workflows[wf].steps]
    assert " ".join(str(r.capability_id) for r in got) == expected
    media = {i.capability_id for i in MEDIA_B6_IMPLEMENTATIONS}
    for r in got:
        for rej in r.rejected:
            if rej.capability_id in media:
                assert any(k in rej.reason for k in ("step pin", "declared for", "does not match")), rej.reason


def test_lane_d_pins_do_not_override_existing_pins():
    assert STEP_CAPABILITY[("W09", 3)] == "C051" and STEP_CAPABILITY[("W12", 4)] == "C034"


def test_media_handler_refuses_tool_outside_allowlist():
    impl = _impl("A19", "C028")
    with pytest.raises(PermissionError):
        impl.handler(FakeRT(set()), impl.input_model.model_validate({"storyboard": _sb([1500])}))
