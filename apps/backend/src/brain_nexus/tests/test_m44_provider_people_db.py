"""Mission 44 (OP-11/OP-01, DB): avatars and voices in both dashboards. The Super Admin sees the provider's list with
previews and consent and opens some of it; a client sees and chooses only that; the consent still decides before money."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from brain_nexus.media import generation as gen
from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.tests.test_m44_provider_choices_db import ADMIN, MINE, env, make, ok, preview, put  # noqa: F401

SIX = ["heygen-avatar-6", "avatar_iii"]
EXP = date.today() + timedelta(days=30)


def look(i, name, tags, engines=SIX):
    return {"avatar_id": f"look_{i}", "name": name, "avatar_type": "studio_avatar", "group_id": f"g{i}", "tags": tags,
            "supported_api_engines": engines, "preview_image_url": f"https://files2.heygen.ai/{i}.webp"}


@pytest.fixture
def lists(env, monkeypatch, tmp_path):  # noqa: F811
    from brain_nexus.media.render import presenter_video as pv

    c, w = env
    one = f"{w.clients[0]}-one"
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(tmp_path / "cat.json"))
    monkeypatch.setenv("BN_PROVIDER_ACCOUNTS", str(tmp_path / "acc.json"))
    pc.write_cache("avatars", [look(1, "Anna Office", ["Business"]), look(2, "Bruno", ["Casual"]),
                               look(3, "Chandra News", ["Professional", "Indian"], ["heygen-avatar-6"])], scope="public")
    pa.save(pa.AccountFacts(read_at=datetime.now(timezone.utc), heygen=pa.VideoAccount(billing="wallet", balance=77.5),
                            elevenlabs=pa.SpeechAccount(plan="creator", status="active", voices={
                                "en": pa.VoiceFacts(voice_id="v_en", name="Nora", shared=True, notice_days=90,
                                                    preview_url="https://storage.googleapis.com/p.mp3"),
                                "hi": pa.VoiceFacts(voice_id="v_hi", name="Hari")})))
    faces = {"look_1": vt.AvatarConsent(avatar_id="look_1", consent_ref="consent:secret-ref", subject="stock",
                                        recorded_by="Olga Owner", brands=(one,), voice_ids=("v_en",), expires_on=EXP,
                                        allowed_uses=("short_presenter",))}
    voices = {"v_en": vo.VoiceConsent(voice_id="v_en", consent_ref="consent:secret-ref", subject="provider_library",
                                      recorded_by="Olga Owner", brands=(one,), languages=("en",), expires_on=EXP,
                                      allowed_uses=("short_narration", "presenter_audio"))}
    monkeypatch.setattr(pv, "_consents", lambda: faces)
    monkeypatch.setattr(vo, "load_consents_safe", lambda *_a: voices)
    return c, w, one, faces, voices


def test_the_admin_sees_the_list_and_the_client_only_what_was_opened(lists, db):
    c, w, one, faces, voices = lists
    a, b = w.clients
    admin, boss = f"{a}:admin1", w.h("padmin1")
    q = {"tenant_id": a, "brand_id": one}
    seen = ok(c.get(f"{ADMIN}/presenters", headers=boss, params=q), 200)
    by = {x["avatar_id"]: x for x in seen["presenters"]}
    assert seen["total_presenters"] == 3 and by["look_1"]["preview_image_url"].endswith("/1.webp")
    assert by["look_1"]["consent"]["status"] == "IN_FORCE" and by["look_2"]["consent"]["status"] == "MISSING"
    assert by["look_1"]["engines"] == ["avatar_6", "avatar_3"] and by["look_3"]["engines"] == ["avatar_6"]
    assert [x["avatar_id"] for x in seen["recommended"]] == ["look_3", "look_1"]
    sound = {x["voice_id"]: x for x in seen["voices"]}
    assert sound["v_en"]["consent"]["status"] == "IN_FORCE" and "90 days" in sound["v_en"]["note"]
    assert sound["v_hi"]["consent"]["status"] == "VOICE_CONSENT_MISSING"
    assert len(ok(c.get(f"{ADMIN}/presenters", headers=boss, params={**q, "q": "indian news"}), 200)["presenters"]) == 1
    assert ok(c.get(f"{ADMIN}/presenters", headers=boss, params={**q, "avatar_3": True}), 200)["total_presenters"] == 2
    assert c.get(f"{ADMIN}/presenters", headers=w.h(admin), params=q).status_code == 403
    # nothing is open yet
    nothing = ok(c.get(f"{MINE}/presenters", headers=w.h(admin)), 200)
    assert nothing["presenters"] == [] and nothing["voices"] == []
    ok(make(c, w, "People", {"narration": "elevenlabs", "avatar": "look_3", "voices": {"en": "v_en"}, "client_may": {
        "avatar": ["look_1", "look_3"], "voice_en": ["v_en"]}}, tenant_id=a))
    mine = ok(c.get(f"{MINE}/presenters", headers=w.h(admin), params={"brand_id": one}), 200)
    assert [x["avatar_id"] for x in mine["presenters"]] == ["look_1", "look_3"] and mine["accounts_read_at"] is None
    assert [x["voice_id"] for x in mine["voices"]] == ["v_en"] and mine["presenters"][1]["in_use"] is True
    raw = c.get(f"{MINE}/presenters", headers=w.h(admin), params={"brand_id": one}).text
    for private in ("look_2", "Bruno", "v_hi", "secret-ref", "77.5", "creator", "Olga"):
        assert private not in raw
    # another client's settings page stays its own
    assert ok(c.get(f"{MINE}/presenters", headers=w.h(f"{b}:admin1")), 200)["presenters"] == []
    assert c.get(f"{MINE}/presenters", headers=w.h(f"{b}:admin1"), params={"tenant_id": a}).status_code == 403
    # choosing
    assert put(c, w, admin, {"avatar": "look_2"}, 0, brand_id=one).json()["error_code"] == "OPTION_NOT_ALLOWED"
    assert put(c, w, admin, {"voice_en": "v_hi"}, 0, brand_id=one).json()["error_code"] == "OPTION_NOT_ALLOWED"
    done = ok(put(c, w, admin, {"avatar": "look_1", "voice_en": "v_en"}, 0, brand_id=one), 200)
    assert {s["key"]: s["in_use"] for s in done["settings"]} == {"avatar": "look_1", "voice_en": "v_en"}
    assert preview(c, w, a, one)["avatar"] == "look_1" and preview(c, w, a, f"{a}-two")["avatar"] == "look_3"
    sel, problem = pp.resolve_safe(one, tenant_id=a, db=db)
    assert problem is None and sel.avatar == "look_1" and sel.voices == {"en": "v_en"}

    # the order uses the choice, and an avatar without a recorded consent is held, chosen or not
    def order(brand):
        s = pp.resolve_safe(brand, tenant_id=a, db=db)[0]
        need = AssetNeed(need_id="pres:one", role="presenter", purpose="presenter", text="Plan the trade first.",
                         language="en", max_seconds=10)
        return gen.prepare([need], tenant=a, brand=brand, brief_id="bf-" + "0" * 16, correlation_id="c", selection=s,
                           choices=gen.Choices(avatar_consents=faces, voice_consents=voices))["pres:one"]

    assert order(one).request.options["avatar_id"] == "look_1"
    held = order(f"{a}-two")
    assert held.request is None and "no recorded consent" in held.reason


def test_an_unknown_person_is_refused_when_it_is_written(lists):
    c, w, *_ = lists
    b = w.clients[1]
    for sel in ({"avatar": "look_99"}, {"client_may": {"avatar": ["look_1", "look_x"]}}, {"client_may": {"voice_hi": ["v_zz"]}}):
        r = make(c, w, "Wrong", sel, tenant_id=b)
        assert r.status_code == 422 and r.json()["error_code"] == "PERSON_UNKNOWN", r.text
    assert make(c, w, "Wrong", {"client_may": {"avatar": ["no spaces allowed"]}}, tenant_id=b).status_code == 422
