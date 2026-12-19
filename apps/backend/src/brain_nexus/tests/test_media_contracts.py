"""Batch 5 lane C: multimodal asset contracts, media packages and the inline-blob guard (no DB, no network)."""

import base64
import hashlib
import uuid

import pytest

from brain_nexus.agents.central_brain import media_contracts as mc
from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain.contracts import FailureClass, StepDisposition
from brain_nexus.agents.central_brain.engine import StepEngine, StepFailure, StepRequest
from brain_nexus.agents.central_brain.planner import Planner
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills_longform import LONGFORM_PROFILE, THUMBNAIL_PROFILE
from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE
from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

SHA = hashlib.sha256(b"x").hexdigest()


def ref(kind=MediaKind.VIDEO, mime="video/mp4", w=1080, h=1920, dur=30_000, store="mock://assets/a1", synthetic=True,
        **kw):
    return MediaAssetRef(asset_id=kw.pop("asset_id", "a1"), kind=kind, mime_type=mime, sha256=SHA, byte_size=1234,
                         storage_ref=store, width=w, height=h, duration_ms=dur, synthetic=synthetic, **kw)


def test_specs_are_derived_from_the_w08_w09_profiles():
    s9, s8 = mc.w09_package_spec(), mc.w08_package_spec()
    v9, v8 = s9.optional["video"], s8.optional["video"]
    assert (v9.width, v9.height, v9.aspect) == (SHORTS_PROFILE["width"], SHORTS_PROFILE["height"], "9:16")
    assert v9.max_duration_ms == SHORTS_PROFILE["max_duration_s"] * 1000
    assert (v8.width, v8.height, v8.aspect) == (LONGFORM_PROFILE["width"], LONGFORM_PROFILE["height"], "16:9")
    assert v8.min_duration_ms == LONGFORM_PROFILE["min_duration_s"] * 1000
    assert v8.max_duration_ms == LONGFORM_PROFILE["max_duration_s"] * 1000
    th = s8.required["cover"]
    assert (th.width, th.height, th.aspect) == (THUMBNAIL_PROFILE["width"], THUMBNAIL_PROFILE["height"], "16:9")
    assert set(s9.required) == set(s8.required) == {"storyboard", "render_manifest", "captions", "cover"}
    assert all(s.checksum_required for s in (*s9.required.values(), *s9.optional.values()))
    assert s9.synthetic and mc.package_spec_for("text_post") is None


def test_valid_shorts_video_and_violations():
    spec = mc.w09_package_spec().optional["video"]
    assert mc.validate_asset(ref(), spec) == []
    errs = mc.validate_asset(ref(w=1920, h=1080), spec)
    assert any("aspect" in e for e in errs) and any("frame" in e for e in errs)
    assert any("duration" in e for e in mc.validate_asset(ref(dur=61_000), spec))
    assert any("duration_ms required" in e for e in mc.validate_asset(ref(dur=None), spec))
    assert any("mime" in e for e in mc.validate_asset(ref(mime="video/webm"), spec))
    assert any("kind" in e for e in mc.validate_asset(ref(kind=MediaKind.IMAGE), spec))


def test_long_form_needs_the_minimum_duration():
    spec = mc.w08_package_spec().optional["video"]
    assert mc.validate_asset(ref(w=1920, h=1080, dur=600_000), spec) == []
    assert mc.validate_asset(ref(w=1920, h=1080, dur=30_000), spec)


def test_provenance_and_storage_rules():
    spec = mc.w09_package_spec().optional["video"]
    assert any("mock://" in e for e in mc.validate_asset(ref(synthetic=False, provider_id="manual"), spec))
    s3 = "s3://bucket/brand/a1.mp4"
    assert any("provenance" in e for e in mc.validate_asset(ref(store=s3, synthetic=False), spec))
    assert any("provenance" in e for e in mc.validate_asset(ref(store=s3, synthetic=False, provider_id="openai"), spec))
    assert mc.validate_asset(ref(store=s3, synthetic=False, provider_id="manual"), spec) == []
    assert mc.validate_asset(ref(store=s3, synthetic=False, provider_id="openai", model_id="m", request_id="r"),
                             spec) == []


def test_media_package_manifest_hash_roles_and_tamper():
    spec = mc.w09_package_spec()
    j = dict(kind=MediaKind.TEXT, mime="application/json", w=None, h=None, dur=None)
    assets = {"storyboard": ref(asset_id="sb", **j), "render_manifest": ref(asset_id="rm", **j),
              "captions": ref(asset_id="cc", kind=MediaKind.TEXT, mime="application/x-subrip", w=None, h=None,
                              dur=None),
              "cover": ref(asset_id="cv", kind=MediaKind.IMAGE, mime="image/png", dur=None)}
    pkg = mc.MediaPackage.build("pkg-1", spec, assets)
    assert mc.validate_package(pkg, spec) == []
    assert mc.MediaPackage.build("pkg-2", spec, dict(reversed(list(assets.items())))).manifest_sha256 == \
        pkg.manifest_sha256  # canonical (order independent)
    tampered = pkg.model_copy(update={"assets": {**pkg.assets, "cover": ref(asset_id="cv2", kind=MediaKind.IMAGE,
                                                                             mime="image/png", dur=None)}})
    assert "manifest hash does not match the asset refs" in mc.validate_package(tampered, spec)
    partial = mc.MediaPackage.build("pkg-3", spec, {k: v for k, v in assets.items() if k != "cover"})
    assert "missing required asset 'cover'" in mc.validate_package(partial, spec)
    extra = mc.MediaPackage.build("pkg-4", spec, {**assets, "music": ref(asset_id="m", kind=MediaKind.AUDIO,
                                                                          mime="audio/aac", w=None, h=None)})
    assert any("not in the package spec" in e for e in mc.validate_package(extra, spec))


# ---- inline blob guard ------------------------------------------------------------------------------------
B64 = base64.b64encode(bytes(range(256)) * 8).decode()


@pytest.mark.parametrize("value", [
    {"image": B64}, {"nested": [{"x": "prefix " + B64}]}, {"audio": b"\x00\x01"},
    {"src": "data:image/png;base64,iVBORw0KGgo="}, ("ok", {"v": B64.replace("+", "-").replace("/", "_")}),
])
def test_inline_media_is_refused(value):
    with pytest.raises(mc.InlineMediaRefused) as e:
        mc.assert_no_inline_media(value)
    assert B64[:40] not in str(e.value)  # the message names the path, never the content


def test_ordinary_workflow_data_passes():
    mc.assert_no_inline_media({"body": "word " * 2000, "sha": SHA * 3, "srt": "1\n00:00:00,000 --> 00:00:02,000\nHi",
                               "ref": ref().model_dump(mode="json"), "spec": mc.w08_package_spec().model_dump(mode="json")})


def test_engine_refuses_a_step_input_with_a_base64_payload():
    from brain_nexus.tests.test_cb_standard_skills import _ctx, _obj

    reg = CentralRegistry(pinned_snapshot(), sk.IMPLEMENTATIONS, sk.SANDBOX_EXECUTION_POLICY)
    plan = Planner(reg).plan(_obj(), _ctx())
    step = next(s for s in plan.steps if s.disposition is StepDisposition.EXECUTE)
    eng = StepEngine(reg, gateway=None)  # the guard runs before any reservation
    req = StepRequest(execution_id=str(uuid.uuid4()), correlation_id="c", scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                      plan=plan, step=step, inputs={"topic": "x", "image": B64}, attempt=1, worker_id="w")
    with pytest.raises(StepFailure) as e:
        eng.execute(req)
    assert e.value.failure.failure_class is FailureClass.MISSING_CONTEXT and "inline base64" in e.value.failure.message
