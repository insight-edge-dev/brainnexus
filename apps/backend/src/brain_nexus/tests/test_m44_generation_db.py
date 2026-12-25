"""Mission 44 (operator OP-11, beyond RC4, DB): real media for one piece through the sole gateway, on fake transports.

Throwaway database, in-process fake adapters (no SDK, no socket, no key, no spend), activation records written through
the same functions as the human command. The needs are hand-made. Covers: a refusal without records names everything and
sends nothing (never a mock); pictures, speech and a presenter clip become verified production inputs and their cost is
readable; a repeat buys nothing; optional needs go first when the budget is short; an uncertain charge stops the piece
and is never retried; another brand cannot use the result; a clip that is lip-synced to the narrator's voice.
"""

from __future__ import annotations

import io
import secrets
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, Operation, ProviderError
from brain_nexus.media import generation as gen
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.creative.provider_media import ProviderMediaRefused, authorize
from brain_nexus.media.provider_pipeline import ProviderPipeline
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.media_b6_fixtures import mp4_bytes, wav_bytes
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    AVATAR, NVOICE, PROVIDERS, PVOICE, _no_network, activate, calls, fakes, live_gw, operator, rows, scope)

@pytest.fixture(scope="module", autouse=True)
def _clean(admin_engine):
    yield
    drop_m44_rows(admin_engine)


SEL = ProviderPipeline(text="openai", narration="elevenlabs", presenter="heygen", voices={"en": NVOICE, "hi": NVOICE})


def need(kind: str, name: str, unit: str | None = None, *, required: bool = True, lang: str = "en", **kw) -> AssetNeed:
    role = {"art": "artwork", "say": "narration", "pres": "presenter"}[kind]
    purpose = {"art": "scene", "say": "voice_over", "pres": "presenter"}[kind]
    text = kw.pop("text", f"{name}: a calm desk with a closed notebook, soft morning light" if kind == "art" else
                  f"Decide the loss you accept before you open a trade. Point {name}.")
    return AssetNeed(need_id=f"{kind}:{name}", role=role, unit_id=unit, purpose=kw.pop("purpose", purpose), text=text,
                     language=None if kind == "art" else lang, required=required, **kw)


NEEDS = (need("art", "hero", purpose="hero", width=1080, height=1920),
         need("art", "u02", "u02", required=False, width=1080, height=1920),
         need("say", "u01", "u01"), need("say", "u02", "u02", lang="hi", text="पहले तय करें कि आप कितना नुकसान सह सकते हैं।"),
         need("pres", "u03", "u03", width=1080, height=1920))


def choices(b: str, **kw) -> gen.Choices:
    exp = date.today() + timedelta(days=30)
    return gen.Choices(
        avatar_consents={AVATAR: vt.AvatarConsent(avatar_id=AVATAR, consent_ref="consent:m44-avatar", subject="stock",
                                                  recorded_by="Olga Owner", brands=(b,), voice_ids=(PVOICE,),
                                                  expires_on=exp, allowed_uses=("short_presenter",))},
        voice_consents={NVOICE: vo.VoiceConsent(voice_id=NVOICE, consent_ref="consent:m44-voice",
                                                subject="provider_library", recorded_by="Olga Owner", brands=(b,),
                                                languages=("en", "hi"), expires_on=exp,
                                                allowed_uses=("short_narration", "presenter_audio"))}, **kw)


def different_files(adapters) -> None:
    """Each request gets its own bytes, as a provider's answers do."""
    from PIL import Image

    def image(n: int) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (1024, 1536), (20 * n % 255, 64, 112)).save(buf, "PNG")
        return buf.getvalue()

    for prov, make in (("openai", image), ("elevenlabs", lambda n: wav_bytes(1.5 + n / 10))):
        a = adapters[prov]
        run = a.execute

        def execute(request, *, timeout_s, cancel, a=a, run=run, make=make):
            a.data = make(len(a.calls) + 1)
            return run(request, timeout_s=timeout_s, cancel=cancel)

        a.execute = execute


NOTE = "Voice and pictures made with AI. Educational content only."


def piece(gw, op, b, needs=NEEDS, brief=None, *, ceiling=400_000, confirm=True, sel=SEL, **kw):
    kw.setdefault("disclosure", NOTE)
    return gen.plan(gw, op, needs, brief_id=brief, max_microcredits=ceiling, confirm_spend=confirm, choices=choices(b),
                    content_type="faceless_short", selection=sel, **kw)


def bf() -> str:
    return f"bf-{secrets.token_hex(8)}"


def test_without_records_everything_is_named_and_nothing_is_sent(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("norec")
    adapters, brief = fakes(), bf()
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    pl = piece(gw, op, b, brief=brief)
    codes = {(p["provider_id"], p["code"]) for p in pl.check["problems"]}
    for code in ("OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING", "HUMAN_GO_MISSING"):
        assert {p for p, c in codes if c == code} == set(PROVIDERS), code
    with pytest.raises(gen.GenerationRefused) as e:
        gen.generate(gw, op, LocalAssetStore(tmp_path), pl, brief_id=brief, choices=choices(b))
    assert e.value.code == "GENERATION_NOT_AUTHORIZED" and len(e.value.problems) == len(pl.check["problems"])
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 0) and gw.real_adapter_constructions == 0
    assert rows(admin_engine, "SELECT 1 FROM provider_requests WHERE tenant_id=:t", t=tn) == []
    robot = piece(gw, operator(tn, b, human=False), b, brief=brief, confirm=False)
    assert {"HUMAN_OPERATOR_REQUIRED", "CONFIRM_SPEND_REQUIRED"} <= set(robot.check["codes"])
    # a selection without a real provider is a refusal, never a mock answer
    none = piece(gw, op, b, brief=brief, sel=SEL.for_mode("mock"))
    assert none.check["codes"] == ["MOCK_PROVIDER_IN_LIVE_MODE"] and not none.check["ok"]
    off = piece(gw, op, b, brief=brief, sel=SEL.model_copy(update={"presenter": "none"}))
    assert "PROVIDER_NOT_SELECTED" in off.check["codes"]
    # an artificial voice or presenter only in a piece that says so; a picture alone needs no such note
    for note in (None, "Educational content only.", "Paid with care."):
        assert "AI_DISCLOSURE_MISSING" in piece(gw, op, b, brief=brief, disclosure=note).check["codes"], note
    assert "AI_DISCLOSURE_MISSING" not in piece(gw, op, b, NEEDS[:1], brief=brief, disclosure=None).check["codes"]
    # nobody read the accounts, or the plan is a free one: commercial use is not allowed
    gw.account_facts = lambda: None
    assert "ACCOUNT_NOT_READ" in piece(gw, op, b, brief=brief).check["codes"]


def test_the_media_of_a_piece_become_verified_inputs_and_are_bought_once(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("ok")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov, go_requests=8)
    adapters, brief, store = fakes(), bf(), LocalAssetStore(tmp_path)
    different_files(adapters)
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    pl = piece(gw, op, b, brief=brief)
    assert pl.check["ok"], pl.check["problems"]
    chars = sum(len(n.text) for n in NEEDS if n.role == "narration")
    assert pl.max_microcredits == 2 * 40_000 + 80 * chars + 60 * 500
    res = gen.generate(gw, op, store, pl, brief_id=brief, choices=choices(b))
    assert res.status == "COMPLETE" and [i.status for i in res.items] == ["READY"] * 5, res.view()
    assert calls(adapters) == {"openai": 2, "elevenlabs": 2, "heygen": 1}
    assert {(i.role, i.unit_id) for i in res.inputs} == {("artwork", None), ("artwork", "u02"), ("narration", "u01"),
                                                         ("narration", "u02"), ("presenter", "u03")}
    assert all(i.receipt and i.provider_id != "mock" for i in res.inputs)
    body = gen.provider_media_body(res.inputs)
    assert body["artwork_sha256"] and set(body["narration"]) == {"u01", "u02"} and set(body["presenter"]) == {"u03"}
    roles = rows(admin_engine, "SELECT asset_role, synthetic FROM media_assets WHERE brand_id=:b", b=b)
    assert sorted(roles) == sorted([("provider_artwork_image", False)] * 2 + [("provider_narration", False)] * 2
                                   + [("provider_presenter_video", False)])

    # the same order again, also from a new process without the first one's files: nothing is sent, nothing is paid
    gw2 = live_gw(db, settings, adapters)
    pl2 = piece(gw2, op, b, brief=brief)
    assert pl2.check["ok"] and pl2.max_microcredits == 0
    res2 = gen.generate(gw2, op, store, pl2, brief_id=brief, choices=choices(b))
    assert res2.status == "COMPLETE" and all(i.replayed for i in res2.items)
    assert [i.asset_sha256 for i in res2.items] == [i.asset_sha256 for i in res.items]
    assert calls(adapters) == {"openai": 2, "elevenlabs": 2, "heygen": 1}
    # a retake is a new purchase that a person asked for, and it is bounded
    again = piece(gw2, op, b, brief=brief, retakes={"art:hero": 1})
    assert again.max_microcredits == 40_000
    with pytest.raises(gen.GenerationRefused, match="TOO_MANY_RETAKES"):
        piece(gw2, op, b, brief=brief, retakes={"art:hero": 3})

    use = gen.usage(db, tn, b, [brief])
    assert sorted(x["kind"] for x in use["items"]) == ["clip", "picture", "picture", "voice", "voice"]
    assert all(x["status"] == "SETTLED" for x in use["items"]) and use["cost_microcredits"] == pl.max_microcredits
    assert {x["provider_id"] for x in use["by_provider"]} == set(PROVIDERS)
    # another brand of the same client can neither read the cost nor use the files
    tn2, b2 = scope("other")
    assert gen.usage(db, tn2, b2, [brief])["items"] == []
    with pytest.raises(ProviderMediaRefused):
        authorize(db, store, tn2, b2, [("artwork", None, res.items[0].asset_sha256)])


def test_a_short_budget_drops_optional_needs_first(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("budget")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov, go_requests=8)
    adapters, brief = fakes(), bf()
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    needs = (NEEDS[1], NEEDS[0])
    pl = piece(gw, op, b, needs, brief, ceiling=60_000)
    assert [n.need_id for n in pl.needs] == ["art:hero"] and pl.check["ok"]
    assert [(d.need_id, d.status) for d in pl.dropped] == [("art:u02", "DROPPED")] and "BUDGET" in pl.dropped[0].reason
    res = gen.generate(gw, op, LocalAssetStore(tmp_path), pl, brief_id=brief, choices=choices(b))
    assert res.status == "COMPLETE" and calls(adapters)["openai"] == 1
    # the required ones alone do not fit: nothing is sent
    poor = piece(gw, op, b, (need("art", "a"), need("art", "b")), bf(), ceiling=60_000)
    assert "STAGE_CEILING_BELOW_ESTIMATE" in poor.check["codes"] and calls(adapters)["openai"] == 1
    # an optional need nobody consented to is left out, a required one refuses the piece
    ch = replace(choices(b), avatar_consents={})
    opt = gen.plan(gw, op, (NEEDS[0], NEEDS[4].model_copy(update={"required": False})), brief_id=bf(),
                   max_microcredits=400_000, confirm_spend=True, choices=ch, selection=SEL, disclosure=NOTE)
    assert opt.check["ok"] and opt.dropped[0].need_id == "pres:u03"
    must = gen.plan(gw, op, (NEEDS[0], NEEDS[4]), brief_id=bf(), max_microcredits=400_000, confirm_spend=True,
                    choices=ch, selection=SEL, disclosure=NOTE)
    assert "AVATAR_OR_VOICE_PENDING_OWNER" in must.check["codes"]


def test_an_uncertain_charge_stops_the_piece_and_is_never_retried(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("unc")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov, go_requests=8)
    adapters = fakes(openai=[ProviderError(ErrorKind.READ_TIMEOUT, "no answer", charge=ChargeStatus.UNKNOWN)])
    gw, op, brief, store = live_gw(db, settings, adapters), operator(tn, b), bf(), LocalAssetStore(tmp_path)
    pl = piece(gw, op, b, brief=brief)
    res = gen.generate(gw, op, store, pl, brief_id=brief, choices=choices(b))
    assert res.status == "INCOMPLETE" and res.items[0].status == "UNCERTAIN" and res.stopped_by == "art:hero UNCERTAIN"
    assert {i.status for i in res.items[1:]} == {"NOT_SENT"} and res.inputs == []
    assert calls(adapters) == {"openai": 1, "elevenlabs": 0, "heygen": 0}
    again = piece(gw, op, b, brief=brief)
    assert "RECONCILIATION_REQUIRED" in again.check["codes"]
    with pytest.raises(gen.GenerationRefused):
        gen.generate(gw, op, store, again, brief_id=brief, choices=choices(b))
    assert calls(adapters)["openai"] == 1
    assert gen.usage(db, tn, b, [brief])["unsettled"] == 1


def test_a_failed_optional_picture_does_not_stop_the_piece(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("opt")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov, go_requests=8)
    adapters = fakes(openai=[ProviderError(ErrorKind.INVALID_REQUEST, "refused", charge=ChargeStatus.NONE)])
    gw, op, brief = live_gw(db, settings, adapters), operator(tn, b), bf()
    needs = (NEEDS[1], NEEDS[2])
    res = gen.generate(gw, op, LocalAssetStore(tmp_path), piece(gw, op, b, needs, brief), brief_id=brief,
                       choices=choices(b))
    assert [i.status for i in res.items] == ["FAILED", "READY"] and res.status == "COMPLETE"
    # the next order leaves it out instead of being refused for it
    nxt = piece(gw, op, b, needs, brief)
    assert nxt.check["ok"], (nxt.check["problems"], nxt.dropped)
    assert "EARLIER_REQUEST_FAILED" in nxt.dropped[0].reason


def test_a_clip_can_speak_with_the_narrators_voice(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("lip")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov, go_requests=8)
    adapters, brief = fakes(), bf()
    seen = []
    run = adapters["heygen"].execute
    adapters["heygen"].execute = lambda r, **k: (seen.append(r), run(r, **k))[1]
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    sel = SEL.model_copy(update={"presenter_audio": "external_audio_lipsync"})
    pl = piece(gw, op, b, (need("pres", "u01", "u01", lang="hi", text="पहले नुकसान की सीमा तय करें।"),), brief, sel=sel)
    assert pl.check["ok"], pl.check["problems"]
    res = gen.generate(gw, op, LocalAssetStore(tmp_path), pl, brief_id=brief, choices=choices(b))
    assert res.status == "COMPLETE", [(i.status, i.reason) for i in res.items]
    assert seen[0].operation is Operation.VIDEO and seen[0].options["audio_sha256"] and "voice_id" not in seen[0].options
    assert calls(adapters) == {"openai": 0, "elevenlabs": 1, "heygen": 1}


def test_scenes_and_motion_graphics_are_bought_linked_and_never_twice(db, settings, admin_engine, scope, tmp_path):
    from brain_nexus.media.clip_tasks import ClipNeed
    from brain_nexus.tests.test_m44_heygen_studio import STORY

    tn, b = scope("clips")
    activate(db, settings, tn, "heygen", go_requests=8)
    adapters, brief, store = fakes(), bf(), LocalAssetStore(tmp_path)
    seen, run = [], adapters["heygen"].execute

    def execute(r, **k):
        seen.append(r)
        adapters["heygen"].data = mp4_bytes(360, 640, 1000 * (len(seen) + 1))
        return run(r, **k)

    adapters["heygen"].execute = execute
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    sel = SEL.model_copy(update={"broll": "video_1", "motion": "hyperframes"})
    needs = (ClipNeed(need_id="roll:desk", role="b_roll", text="A quiet desk at sunrise", seconds=15),
             ClipNeed(need_id="motion:loss", role="motion", text="Loss and recovery", seconds=30, story=STORY))
    pl = piece(gw, op, b, needs, brief, sel=sel)
    assert pl.check["ok"], pl.check["problems"]
    res = gen.generate(gw, op, store, pl, brief_id=brief, choices=choices(b), execution_id="run-m44-clips")
    assert res.status == "COMPLETE", [(i.need_id, i.status, i.reason) for i in res.items]
    assert [r.options["clip_kind"] for r in seen] == ["generated", "composition"]
    assert store.get(tn, b, seen[1].options["project_sha256"])[:2] == b"PK"           # the page is kept with the piece
    assert [(c["role"], c["need_id"]) for c in res.view()["clips"]] == [("b_roll", "roll:desk"), ("motion", "motion:loss")]
    got = gen.links(db, tn, b, execution_id="run-m44-clips")
    assert [(x["need_id"], x["route"]["engine"], bool(x["asset_sha256"])) for x in got] == [
        ("roll:desk", "video_1", True), ("motion:loss", "hyperframes", True)]
    use = gen.usage(db, tn, b, [brief])["items"]
    assert {x["execution_id"] for x in use} == {"run-m44-clips"} and {x["role"] for x in use} == {"b_roll", "motion"}
    again = gen.generate(gw, op, store, piece(gw, op, b, needs, brief, sel=sel), brief_id=brief, choices=choices(b))
    assert again.status == "COMPLETE" and all(i.replayed for i in again.items) and len(seen) == 2
    # by default nothing of this is bought: our own engine makes it and the piece says so
    own = piece(gw, op, b, (*needs, NEEDS[2]), bf())
    assert {d.need_id: d.reason.split(":")[0] for d in own.dropped} == {"roll:desk": "OWN_ENGINE", "motion:loss": "OWN_ENGINE"}


def test_the_creative_engine_decides_the_needs(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "brain_nexus.media.creative.asset_plan",
                        SimpleNamespace(plan_assets=lambda brief, *, max_images: [need("art", "hero")][:max_images]))
    assert [n.need_id for n in gen.needs_of(object(), max_images=3)] == ["art:hero"]
    monkeypatch.setitem(sys.modules, "brain_nexus.media.creative.asset_plan", None)
    with pytest.raises(gen.GenerationRefused, match="ASSET_PLAN_MISSING"):
        gen.needs_of(object(), max_images=3)
