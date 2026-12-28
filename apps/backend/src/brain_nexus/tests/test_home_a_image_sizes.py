"""Home lane A: OpenAI GPT-image size rules on the gateway side + delivery frame -> provider size mapping (gap G1)."""

from __future__ import annotations

import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors.provider_types import Complexity, ContentPart, Message, Operation, ProviderRequest


def _img(provider: str = "openai", **opts) -> ProviderRequest:
    return ProviderRequest(idempotency_key="img-request-0001", correlation_id="c", tenant_id="t", brand_id=None,
                           provider_id=provider, model_id="gpt-image-2.6-flare", operation=Operation.IMAGE,
                           complexity=Complexity.STANDARD, options=opts,
                           messages=(Message(role="user", trusted=False, parts=(ContentPart(kind="text", text="x"),)),))


@pytest.mark.parametrize("size", ["auto", "1024x1024", "1536x1024", "1024x1536", "1536x864", "1280x720", "720x1280",
                                  "1920x1088", "3840x1280", "1088x1088", "2048x2048", "3840x2160"])
def test_docs_allowed_sizes_are_accepted(size):
    assert mr.openai_image_size_problem(size) is None
    assert gp.request_problem(_img(size=size, quality="low")) is None


@pytest.mark.parametrize("size,code", [
    ("1080x1080", "IMAGE_SIZE_NOT_MULTIPLE_OF_16"), ("1920x1080", "IMAGE_SIZE_NOT_MULTIPLE_OF_16"),
    ("256x256", "IMAGE_SIZE_PIXELS_OUT_OF_RANGE"), ("512x512", "IMAGE_SIZE_PIXELS_OUT_OF_RANGE"),
    ("4096x2048", "IMAGE_SIZE_EDGE_TOO_LARGE"), ("3840x1024", "IMAGE_SIZE_ASPECT_OUT_OF_RANGE"),
    ("3840x3840", "IMAGE_SIZE_PIXELS_OUT_OF_RANGE"), ("1024", "IMAGE_SIZE_FORMAT"), ("1024X1024", "IMAGE_SIZE_FORMAT"),
    ("-16x16", "IMAGE_SIZE_FORMAT"), (1024, "IMAGE_SIZE_FORMAT"), ("0x1024", "IMAGE_SIZE_FORMAT"),
])
def test_other_sizes_are_rejected_with_a_clear_reason(size, code):
    p = mr.openai_image_size_problem(size)
    assert p is not None and p.startswith(code)
    reason, msg = gp.request_problem(_img(size=size))
    assert reason == "REQUEST_INVALID" and msg.startswith(code)


def test_auto_can_be_refused_explicitly():
    assert mr.openai_image_size_problem("auto", allow_auto=False).startswith("IMAGE_SIZE_AUTO_NOT_ALLOWED")


@pytest.mark.parametrize("opts,code", [
    ({"quality": "ultra"}, "IMAGE_QUALITY_INVALID"), ({"quality": "hd"}, "IMAGE_QUALITY_INVALID"),
    ({"n": 0}, "IMAGE_COUNT_INVALID"), ({"n": 11}, "IMAGE_COUNT_INVALID"), ({"n": True}, "IMAGE_COUNT_INVALID"),
    ({"output_format": "svg"}, "IMAGE_OUTPUT_FORMAT_INVALID"), ({"output_format": "bmp"}, "IMAGE_OUTPUT_FORMAT_INVALID"),
    ({"response_format": "b64_json"}, "IMAGE_RESPONSE_FORMAT_UNSUPPORTED"),
])
def test_other_image_options_are_checked(opts, code):
    reason, msg = gp.request_problem(_img(**opts))
    assert reason == "REQUEST_INVALID" and msg.startswith(code)


@pytest.mark.parametrize("q", ["low", "medium", "high", "xhigh", "max", "auto"])
def test_documented_qualities_accepted(q):
    assert gp.request_problem(_img(size="1024x1024", quality=q)) is None


def test_mock_provider_is_not_subject_to_openai_size_rules():
    # the synthetic mock renders any frame; the OpenAI rules apply to the openai provider only
    assert gp.request_problem(_img(provider="mock", size="1080x1080")) is None


@pytest.mark.parametrize("frame,size,aspect,fit", [
    ((1080, 1080), "1024x1024", "1:1", "scale"),
    ((1024, 1024), "1024x1024", "1:1", "exact"),
    ((720, 1280), "1024x1536", "2:3", "cover_crop"),
    ((1080, 1920), "1024x1536", "2:3", "cover_crop"),
    ((1280, 720), "1536x1024", "3:2", "cover_crop"),
    ((1920, 1080), "1536x1024", "3:2", "cover_crop"),
    ((1080, 1350), "1024x1536", "2:3", "cover_crop"),
    ((1200, 628), "1536x1024", "3:2", "cover_crop"),
])
def test_frame_maps_to_nearest_standard_size(frame, size, aspect, fit):
    c = mr.provider_image_size_for_frame(*frame)
    assert (c.size, c.aspect_ratio, c.fit, c.standard) == (size, aspect, fit, True)
    assert mr.openai_image_size_problem(c.size) is None and c.size in mr.OPENAI_STANDARD_IMAGE_SIZES
    # covering scale (rounded to 4 dp): the provider image scaled by c.scale covers the whole frame
    assert c.width * c.scale >= frame[0] - 1 and c.height * c.scale >= frame[1] - 1
    assert c.upscale is (c.scale > 1)


@pytest.mark.parametrize("frame,size", [((1080, 1080), "1088x1088"), ((720, 1280), "720x1280"),
                                        ((1280, 720), "1280x720"), ((1920, 1080), "1920x1088"),
                                        ((4000, 1000), "3840x1280"), ((100, 100), "816x816"),
                                        ((7680, 4320), "3840x2160")])
def test_custom_mapping_is_always_docs_valid(frame, size):
    c = mr.provider_image_size_for_frame(*frame, allow_custom=True)
    assert c.size == size and mr.openai_image_size_problem(c.size) is None


def test_custom_mapping_valid_over_a_grid():
    for w in range(200, 4001, 220):
        for h in range(200, 4001, 330):
            c = mr.provider_image_size_for_frame(w, h, allow_custom=True)
            assert mr.openai_image_size_problem(c.size) is None, (w, h, c.size)


def test_mapping_is_deterministic_and_serialisable():
    a, b = mr.provider_image_size_for_frame(1080, 1920), mr.provider_image_size_for_frame(1080, 1920)
    assert a == b and a.as_dict()["frame_aspect_ratio"] == "9:16"


@pytest.mark.parametrize("bad", [(0, 10), (10, 0), (True, 10), (1.5, 10), (20000, 10)])
def test_mapping_rejects_bad_frames(bad):
    with pytest.raises(ValueError):
        mr.provider_image_size_for_frame(*bad)
    with pytest.raises(ValueError):
        mr.provider_image_size_for_frame(100, 100, provider_id="heygen")


def test_ceilings_still_required_for_custom_sizes():
    from brain_nexus.connectors.provider_types import RateSnapshot

    rate = RateSnapshot(provider_id="openai", model_id="gpt-image-2.6-flare", version="v", unit="image",
                        input_microcredits_per_unit=0, output_microcredits_per_unit=60_000, source="OWNER_VERIFIED")
    req = _img(size="1920x1088", quality="low")
    assert mr.image_ceiling_problem(req, {}, {("openai", "gpt-image-2.6-flare"): rate}) == "IMAGE_CEILING_UNKNOWN"
