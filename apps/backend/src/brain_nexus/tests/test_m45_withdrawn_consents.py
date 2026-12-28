"""Mission 45 (QA501-Q07-03): a consent that was withdrawn for a brand counts on every path that asks for one, also when the owner's
registry file still names the voice or the avatar. No provider is asked. (The start of an automation: test_m44_studio_run_db.py.)"""

from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.media import generation as gen
from brain_nexus.media import subtitles
from brain_nexus.media import video_jobs as vj
from brain_nexus.media.provider_pipeline import ProviderPipeline
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.render import presenter_video as pv
from brain_nexus.media.render import production
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.memory import revocation as rv
from brain_nexus.tests.conftest import B1, T1
from brain_nexus.tests.test_b8c_media_api import B, H, M, client  # noqa: F401 - module-scoped app fixture
from brain_nexus.tests.test_home_b_video_jobs_db import _store_dir, body, consent  # noqa: F401 - the store of a test is its own

VOICE = "voice-withdrawn-en"


@pytest.fixture
def withdraw(db, admin_engine):
    done: list[tuple[str, str]] = []

    def go(brand: str, subject: str) -> None:
        with db.scoped(T1, brand) as conn:
            rv.record(conn, tenant_id=T1, brand_id=brand, kind="presenter_consent", subject_id=subject, content_sha256=None,
                      source_event="presenter.consent_revoked", reason="withdrawn", actor_id="a-test")
        done.append((brand, subject))

    yield go
    with admin_engine.begin() as x:  # the rows of these tests only
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for brand, subject in done:
            x.execute(text("DELETE FROM revocation_tombstones WHERE brand_id = :b AND subject_id = :s"), {"b": brand, "s": subject})


@pytest.fixture
def voice(tmp_path, monkeypatch):
    """The owner's registry names a voice for this brand."""
    (tmp_path / "providers.json").write_text(json.dumps({"providers": {"elevenlabs": {
        "enabled": True, "output_format": "wav_22050", "voice_ids": {"en": VOICE}, "max_chars_per_request": 80}}}), encoding="utf-8")
    (tmp_path / "voices.json").write_text(json.dumps({"voices": [{
        "voice_id": VOICE, "consent_ref": "a test", "subject": "self", "recorded_by": "Test Person", "brands": [B1], "languages": ["en"],
        "expires_on": (date.today() + timedelta(days=30)).isoformat()}]}), encoding="utf-8")
    for k, f in (("BN_PROVIDER_CONFIG", "providers.json"), ("BN_ELEVENLABS_VOICES", "voices.json"), ("BN_VOICE_CACHE_DIR", "cache"),
                 ("BN_PROVIDER_PIPELINES", "absent.json")):
        monkeypatch.setenv(k, str(tmp_path / f))


def test_the_narration_of_a_film(db, tmp_path, voice, withdraw):
    def reason(db=db) -> str:
        ctx = P.RenderContext(store=LocalAssetStore(tmp_path / "s"), tenant_id=T1, brand_id=B1, as_of=date.today().isoformat() + "T00:00:00Z", db=db,
                              correlation_id="corr-withdrawn")  # no gateway: nothing can be sent
        out = production.prepare_voiceover(ctx, segments=[subtitles.ScriptSegment(text="Diversification spreads risk.")], workflow_id="W09",
                                           task_id="vo-w", provider_id="elevenlabs", language="en")
        return out.provider_tasks[0]["reason"]

    assert reason() == "no gateway bound to this render"  # it was prepared: the consent stands
    withdraw(B1, VOICE)
    assert reason().startswith("VOICE_CONSENT_MISSING") and "withdrawn" in reason()
    # a preview without the records does not take the registry for an answer, and says that nobody was asked
    assert reason(None).startswith("VOICE_CONSENT_NOT_CHECKED") and "placeholder" in reason(None)


def test_the_plan_of_an_order(db, voice, withdraw):
    """Also where nobody hands the consents over, as for the speech sample of a benchmark."""
    need = gen.AssetNeed(need_id="say:one", role="narration", purpose="voice_over",
                         text="Diversification spreads risk.", language="en")
    chosen = ProviderPipeline(narration="elevenlabs")

    def planned(gw=SimpleNamespace(db=db)):  # noqa: B008
        return gen.prepare([need], tenant=T1, brand=B1, brief_id="bf-" + "0" * 16, correlation_id="corr-withdrawn", selection=chosen,
                           choices=gen.Choices(voices={"en": VOICE}), gw=gw, long_form=True)["say:one"]

    before = planned()
    assert before.request is not None and before.status == "PREPARED", before.reason
    unasked = planned(gw=None)  # nobody can be asked: the registry alone is no answer
    assert unasked.request is None and unasked.reason.startswith("VOICE_CONSENT_MISSING")
    withdraw(B1, VOICE)
    after = planned()
    assert after.request is None and after.reason.startswith("VOICE_CONSENT_MISSING") and "withdrawn" in after.reason


def test_a_presenter_clip_is_not_ordered(client, monkeypatch, withdraw):  # noqa: F811
    monkeypatch.setattr(pv, "_consents", lambda: {"look_abc": consent(brands=(B,))})

    def order() -> dict:
        return client.post(f"{M}/video/presenter", headers=H, json=body(provider_id="heygen", submit=True, video={
            "avatar_id": "look_abc", "voice_id": "voice_xyz"})).json()

    before = order()
    assert "AVATAR_CONSENT" not in str(before)  # held for another reason: real orders are off
    withdraw(B, "look_abc")
    after = order()
    assert after["job"]["state"] == "HELD" and "AVATAR_CONSENT_MISSING" in str(after) and "withdrawn" in str(after)


def test_a_finished_render_is_not_used(client, monkeypatch, withdraw):  # noqa: F811
    monkeypatch.setattr(pv, "_consents", lambda: {"look_abc": consent(brands=(B,))})
    asked: list = []
    monkeypatch.setattr(vj, "reconcile", lambda *_a, consent_check, **_k: asked.append(consent_check) or {"items": [], "count": 0, "resubmitted": 0})
    job = {"provider_id": "heygen", "synthetic": False, "brand_id": B, "avatar_id": "look_abc", "voice_id": "voice_xyz", "settings": {}}

    def why() -> str | None:
        assert client.post(f"{M}/video/presenter/jobs/reconcile", headers=H, json={}).status_code == 200
        return asked[-1](job)

    assert why() is None
    withdraw(B, "look_abc")
    said = why()
    assert said and said.startswith("AVATAR_CONSENT_MISSING") and "withdrawn" in said


def test_the_pages_do_not_show_it_as_standing(client, monkeypatch, withdraw):  # noqa: F811
    monkeypatch.setattr(pv, "_consents", lambda: {"look_abc": consent(brands=(B,))})

    def shown() -> list[str]:
        r = client.get(f"{M}/video/presenter/readiness", headers=H, params={"brand_id": B})
        assert r.status_code == 200, r.text
        return [c["avatar_id"] for c in r.json()["consents"]]

    assert "look_abc" in shown()
    withdraw(B, "look_abc")
    assert "look_abc" not in shown()


def test_another_brand_keeps_its_own_consent(client, db, monkeypatch, withdraw):  # noqa: F811
    """And the open transaction that asks goes on as it was."""
    from brain_nexus.media.studio_library import in_force_in

    monkeypatch.setattr(pv, "_consents", lambda: {"look_abc": consent(brands=(B, B1))})
    withdraw(B, "look_abc")
    with db.scoped(T1) as conn:
        assert "look_abc" not in in_force_in(conn, T1, B)[0] and "look_abc" in in_force_in(conn, T1, B1)[0]
        assert conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() == ""
    assert "look_abc" in pv.consents_for(db, T1, B1, "heygen") and pv.consents_for(db, T1, B, "mock") == {}
    assert pv.consents_for(None, T1, B1, "heygen") == {}  # nobody can be asked: the registry alone is no answer
