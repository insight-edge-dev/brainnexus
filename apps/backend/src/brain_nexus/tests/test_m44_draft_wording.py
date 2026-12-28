"""Mission 44 (beyond RC4): a required sentence in a draft wording may be shown in development and tests, never published.

Owner decision of 2026-12-25: the Hindi notice is a draft for testing; a financial reviewer still has to approve it.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.lifecycle import MediaAssetRegistry, publish_eligibility
from brain_nexus.media.rights import DRAFT_WORDING_MARK
from brain_nexus.tests.m44_copy import HINDI
from brain_nexus.tests.test_m41_lc_produce import _ctx
from brain_nexus.tests.test_m42_0046_media_rights import BR, TN, add, decide, drop_rights_rows, eff, world  # noqa: F401
from brain_nexus.tests.test_m44_media_quality import _brief, _ids, _pictures, _report

NOTICE = "Educational content only. Not financial advice. Trading involves risk of loss."


def _hindi():
    return _brief("carousel", "SIP की समझ", "whatsapp", units=4, language="hi", copy_override=HINDI)


def test_the_stored_hindi_notice_is_a_draft_and_nobody_has_approved_it():
    entry = lang._wording()["hi"][NOTICE]
    assert entry["status"] == lang.DRAFT and "approved_by" not in entry and "approved_at" not in entry
    assert lang.approved("hi", NOTICE) is None and lang.draft("hi", NOTICE) == entry["text"] == lang.shown("hi", NOTICE)
    assert lang.matches(entry["text"], "hi") and lang.draft("en", NOTICE) is None and lang.shown("en", NOTICE) == NOTICE


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("real", [False, True])
def test_a_deployed_system_refuses_the_draft_before_anything_is_rendered(tmp_path, monkeypatch, env, real):
    ctx, b = _ctx(tmp_path), _hindi()
    monkeypatch.setenv("BN_ENV", env)
    monkeypatch.setattr(P.R, "render_pages", lambda *a, **k: pytest.fail("rendered"))
    for run in (P.produce_brief, P.dispatch):
        with pytest.raises(P.CreativeProductionError) as e:
            run(ctx, b, require_real=real)
        assert e.value.code == "WORDING_NOT_APPROVED" and e.value.details == {"sentences": [NOTICE]}
    # the reviewer's approval of the same words opens it
    ok = {**lang._wording()["hi"][NOTICE], "approved_by": "test", "approved_at": "2026-12-25"}
    monkeypatch.setattr(lang, "_wording", lambda: {"hi": {NOTICE: ok}})
    assert P.draft_wording(b) == [] and lang.approved("hi", NOTICE) == ok["text"] and lang.drafts("hi") == {}


@pytest.mark.parametrize("env", ["staging", "production"])
def test_a_deployed_system_orders_no_picture_or_voice_for_a_piece_it_would_refuse_to_draw(monkeypatch, env):
    from contextlib import nullcontext

    from brain_nexus.media import generation as gen
    from brain_nexus.media.creative.brief import brief_digest

    b = _hindi()
    row = (b.model_dump(mode="json"), brief_digest(b))
    conn = SimpleNamespace(execute=lambda *a: SimpleNamespace(first=lambda: row))
    db = SimpleNamespace(scoped=lambda *a: nullcontext(conn))
    who = SimpleNamespace(scope=SimpleNamespace(tenant_id=b.tenant_id, brand_id=b.brand_id))
    monkeypatch.setattr(gen, "_gateway", lambda *a: pytest.fail("a provider was asked"))
    monkeypatch.setenv("BN_ENV", env)
    with pytest.raises(gen.GenerationRefused) as e:
        gen.open_order(db, None, who, brief_id="x", max_images=4, max_microcredits=1, confirm_spend=True)
    assert e.value.code == "WORDING_NOT_APPROVED"


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
def test_in_a_test_the_draft_is_shown_with_a_note_and_the_piece_stays_held(tmp_path):
    ctx, b = _ctx(tmp_path), _hindi()
    res = P.produce_brief(ctx, b, provider_inputs=_pictures(ctx, b, as_provider=True), require_real=True)
    assert res["draft_wording"] == [NOTICE] and res["rights"]["publishable"] is False
    # even with every right to the pictures decided
    res["rights"].update(not_cleared=[], inputs=[{**i, "cleared": True} for i in res["rights"]["inputs"]])
    rep = _report(b, res)
    assert rep.blocking_defects == (), rep.blocking_defects
    (note,) = rep.awaiting_decision
    assert note.check_id == "C-WORDING" and note.needs == "decision" and lang.DRAFT_NOTE in note.detail
    assert rep.verdict == "HELD" and [h["check_id"] for h in rep.mandatory_holds] == ["C-WORDING"]
    for a in res["assets"]:
        marked = DRAFT_WORDING_MARK in ctx.store.head(ctx.tenant_id, ctx.brand_id, a["asset_sha256"]).provenance.derived_from
        assert marked is not a["role"].startswith("layer:"), a["role"]
    assert "C-WORDING" not in _ids(rep.blocking_defects)


def test_cleared_pictures_do_not_make_a_piece_with_the_draft_publishable(db, admin_engine, add):  # noqa: F811
    picture = add()
    ready = add(source="sandbox_rendered", derived=[picture])
    draft = add(source="sandbox_rendered", derived=[DRAFT_WORDING_MARK, picture])
    recoded = add(source="sandbox_rendered", derived=[draft])
    try:
        decide(db, picture)
        assert eff(db, ready)["status"] == "CLEARED"
        for sha in (draft, recoded):
            got = eff(db, sha)
            assert got["status"] == "BLOCKED" and any("financial reviewer" in r for r in got["reasons"])
            assert publish_eligibility(MediaAssetRegistry(db).get(TN, BR, sha), rights=got)["status"] == "BLOCKED"
    finally:
        drop_rights_rows(admin_engine, [TN])
