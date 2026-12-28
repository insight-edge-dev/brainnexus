"""Mission 45, T08: the content passport over the API. An approval counts for exactly one passport; a change makes a new version."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import approval_decision as AD
from brain_nexus.core import content_passport as CP
from brain_nexus.media.rights import Provenance, rights_decision
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


def test_the_reasons_about_rights_are_plain_words_and_each_one_once():
    test = "synthetic sandbox media: never publishable"
    assert CP.rights_words([test, "no real source asset with a rights decision", test], "youtube") == [
        "it is test material, which can never be published", "no original file with a decision about its rights is recorded"]
    # every reason the rule for one file can give, as ``rights_records`` writes it down
    at, base = "2026-12-28T00:00:00.000Z", {"source": "provider_generated", "synthetic": False}
    cleared = {**base, "license_status": "CLEARED", "provider_id": "p", "request_id": "r"}
    said = []
    for prov in (None, {"source": "synthetic", "synthetic": True, "license_status": "SYNTHETIC"}, {**base, "license_status": "EXPIRED"}, {**base, "license_status": "PENDING"},
                 cleared, {**cleared, "license_evidence_ref": "doc-1", "uses": ("whatsapp",), "expires_at": "2026-01-01T00:00:00.000Z"},
                 {**cleared, "license_evidence_ref": "doc-1", "uses": ("youtube",), "expires_at": "soon"}):
        why = rights_decision("a" * 64, Provenance(**prov) if prov else None, use="youtube", as_of=at).reasons
        assert why
        said += CP.rights_words([f"source {'a' * 12}: {'; '.join(why)}"], "youtube")
    said += CP.rights_words(["2 source asset(s) are not registered (rights unknown)", "too many source assets to check", "the sources are not cleared for a common platform"], "youtube")
    assert "a licence does not cover YouTube" in said and "a licence has ended" in said and "2 of the files it is made of are not recorded" in said
    for bad in ("sandbox", "asset", "synthetic", "licence status", "UNKNOWN", "CLEARED", "source a"):
        assert not [x for x in said if bad in x], bad
    assert CP.rights_words(["something new"], "youtube") == ["something new"]
    assert (CP.platform_name("youtube"), CP.platform_name("whatsapp"), CP.platform_name("telegram")) == ("YouTube", "WhatsApp", "Telegram")


def test_a_client_reads_no_technical_word_about_test_material(c, admin_engine):
    p = S.finished(admin_engine, pipeline="shorts", real=False)  # two files, both of them stand-ins
    v = passport(c, p)
    rules = next(k for k in v["checks"] if k["key"] == "rules")
    words = " ".join([*rules["reasons"], *(k["summary"] for k in v["components"])])
    assert rules["state"] == "fail" and rules["reasons"][-1].count("test material") == 1 and "YouTube" in words, words
    assert not [w for w in ("sandbox", "synthetic", "Whatsapp", "Youtube") if w in words], words


def passport(c, piece, who="maker"):
    return S.call(c, who, f"content/items/{piece['id']}/passport")


def usable(db, piece) -> str | None:
    """What every use of the approval asks (gate, schedule, release)."""
    with db.scoped(T1, S.A) as conn:
        return AD.publish_authorization(conn, AD.load(conn, piece["approval"]), None)


def test_it_names_every_part_with_its_hash_and_seven_checks(c, admin_engine):
    p = S.finished(admin_engine, pipeline="shorts")
    v = passport(c, p)
    part = {x["key"]: x for x in v["components"]}
    assert set(part) == {"words", "title", "description", "media", "thumbnail", "voice", "captions", "sources", "claims", "rights",
                         "ai_disclosure", "cta", "destination"}
    assert all(len(x["sha256"]) == 64 for x in part.values()) and part["media"]["detail"]["files"] == [p["main"]]
    assert part["sources"]["detail"]["memory_ids"] == ["k1", "k2"] and part["claims"]["detail"]["claims"][0]["claim_id"] == "c1"
    assert part["rights"]["detail"]["files"][0]["status"] == "CLEARED" and part["ai_disclosure"]["summary"] == "Made with AI."
    assert part["destination"]["detail"]["platform"] == "youtube" and not part["captions"]["present"]
    assert [x["key"] for x in v["checks"]] == ["facts", "words", "picture", "technical", "platform", "rules", "delivery"]
    assert {x["state"] for x in v["checks"]} == {"pass"}, v["checks"]
    assert (v["recorded_version"], v["is_recorded"], v["approval"]["state"]) == (None, False, "open")


def test_somebody_listens_to_names_and_figures_before_a_piece_with_a_voice_goes_out(c, db, admin_engine):
    """The level and the timing are measured, but no measurement hears a name that is said wrong."""
    p = S.finished(admin_engine, pipeline="shorts", voice=True)
    v = passport(c, p)
    sound = next(x for x in v["checks"] if x["key"] == "picture")
    assert sound["state"] == "open" and "names, figures" in sound["reasons"][0]
    assert next(x for x in v["components"] if x["key"] == "voice")["present"]
    S.approve(c, "approver", p, code=409, error="PASSPORT_CHECKS_OPEN")
    assert usable(db, p) == "APPROVAL_NOT_GO"
    S.approve(c, "approver", p, confirmed_checks=["picture"])
    assert usable(db, p) is None
    bad = S.finished(admin_engine, pipeline="shorts", voice=True, holds=("sound: The voice is too quiet.",))  # a measured defect cannot be confirmed away
    S.approve(c, "approver", bad, code=409, confirmed_checks=["picture"])


def test_an_approval_counts_only_for_exactly_this_passport(c, db, admin_engine):
    p = S.finished(admin_engine)
    seen = passport(c, p, "approver")["passport_sha256"]
    S.approve(c, "approver", p, code=409, error="CONTENT_CHANGED", passport_sha256="0" * 64)
    S.approve(c, "approver", p, passport_sha256=seen)
    v = passport(c, p)
    assert (v["approval"]["state"], v["approval"]["passport_version"], v["approval"]["for_publication"], v["is_recorded"]) == ("covers", 1, True, True)
    assert usable(db, p) is None
    S.change(admin_engine, p, title="x", script={**p["script"], "closing": "Something nobody approved."})
    assert usable(db, p) == "PASSPORT_CHANGED"
    v = passport(c, p)
    assert v["approval"]["state"] == "changed" and v["approval"]["stopped_by"] == "PASSPORT_CHANGED" and "Words" in v["changed"]


def test_a_change_makes_a_new_version_and_voids_the_approval(c, db, admin_engine):
    p = S.finished(admin_engine)
    S.approve(c, "approver", p)
    S.call(c, "maker", f"content/items/{p['id']}/passport", {"passport_sha256": passport(c, p)["passport_sha256"]}, code=409, error="NOTHING_CHANGED")
    S.change(admin_engine, p, channel="another-channel")
    now = passport(c, p)["passport_sha256"]
    S.call(c, "maker", f"content/items/{p['id']}/passport", {"passport_sha256": "1" * 64}, code=409, error="CONTENT_CHANGED")
    v = S.call(c, "maker", f"content/items/{p['id']}/passport", {"passport_sha256": now}, key="same-key-1")
    assert (v["recorded_version"], v["history"][0]["changed"], v["approval"]["decision"]) == (2, ["Where it goes"], "PENDING")
    assert v["approval"]["voided_because"].startswith("PASSPORT_CHANGED") and usable(db, p) == "APPROVAL_NOT_GO"
    assert S.call(c, "maker", f"content/items/{p['id']}/passport", {"passport_sha256": now}, key="same-key-1") == v  # a repeated click
    S.approve(c, "approver", p)  # the same request, the new version
    assert usable(db, p) is None and passport(c, p)["approval"]["passport_version"] == 2


def test_two_people_sign_the_same_passport_or_none(c, db, admin_engine):
    with admin_engine.begin() as x:
        was = x.execute(text("SELECT settings FROM brands WHERE brand_id=:b"), {"b": S.A}).scalar()
        x.execute(text("UPDATE brands SET settings = coalesce(settings, '{}'::jsonb) || '{\"approval_policy\": \"dual_independent\"}' WHERE brand_id=:b"), {"b": S.A})
    try:
        p = S.finished(admin_engine)
        assert S.approve(c, "approver", p)["approval_decision"] == "PENDING"
        S.change(admin_engine, p, channel="moved")
        S.approve(c, "second", p, code=409, error="CONTENT_CHANGED")
        S.change(admin_engine, p, channel=f"{S.A}-channel")
        assert S.approve(c, "second", p)["approval_decision"] == "GO" and usable(db, p) is None
    finally:
        with admin_engine.begin() as x:
            import json

            x.execute(text("UPDATE brands SET settings = CAST(:s AS jsonb) WHERE brand_id=:b"), {"s": json.dumps(was) if was is not None else None, "b": S.A})


@pytest.mark.parametrize(("make", "check"), [
    ({"verdicts": {"SUPPORTED": 9, "PROHIBITED": 1}}, "facts"), ({"draft": ["notice"]}, "words"), ({"holds": ["R-CONTRAST: the text is hard to read"]}, "picture"),
    ({"missing": ["captions"]}, "technical"), ({"uses": ()}, "rules"), ({"uses": ("youtube",)}, "rules"), ({"compliance": "FAILED"}, "rules"),
    ({"title": "x" * 101, "pipeline": "shorts"}, "platform")])
def test_one_failed_check_is_enough_and_nothing_makes_up_for_it(c, admin_engine, make, check):
    p = S.finished(admin_engine, **make)
    v = passport(c, p)
    assert [x["key"] for x in v["checks"] if x["state"] == "fail"] == [check], v["checks"]
    r = S.approve(c, "approver", p, code=409)
    assert r["error_code"] in ("PASSPORT_CHECKS_FAILED", "DRAFT_WORDING")
    if check != "words":
        assert r["details"]["checks"] == [check]
    S.approve(c, "approver", p, publication=False)  # a rehearsal says nothing about a publication


def test_rights_findings_of_the_render_are_asked_again_today(c, admin_engine):
    p = S.finished(admin_engine, holds=["R-MANIFEST: rights manifest: not cleared", "R-ARTWORK: its rights need a human decision"])
    assert {x["state"] for x in passport(c, p)["checks"]} == {"pass"}


def test_a_finished_piece_from_before_the_passport_needs_the_rights_and_the_open_point_and_nothing_else(c, admin_engine):
    """The shape of the real pieces that waited for approval when the passport was added: rights never decided, the findings of
    the render about them stored, one statement to look at. No part of an older record is missing for good."""
    p = S.finished(admin_engine, prop=None, uses=(), verdicts={"SUPPORTED": 9, "CONTRADICTED": 1},
                   holds=["R-MANIFEST: rights manifest: 7 record(s), not cleared", "R-ARTWORK: its rights need a human decision"])
    S.change(admin_engine, p, package={"complete": False, "missing": [], "failing": ["design_quality", "render_qa"], "files": []})
    assert S.approve(c, "approver", p, code=409, error="PASSPORT_CHECKS_FAILED")["details"]["checks"] == ["rules"]
    S.call(c, "approver", f"creative/assets/{p['main']}/rights", {
        "brand_id": S.A, "decision": "CLEARED", "uses": ["whatsapp"], "evidence_ref": "vault:rights/1", "licensor": "the client",
        "reason": "own picture"})
    assert S.approve(c, "approver", p, code=409, error="PASSPORT_CHECKS_OPEN")["details"]["checks"] == ["facts"]
    S.approve(c, "approver", p, confirmed_checks=["facts"])
    assert passport(c, p)["approval"]["state"] == "covers"


def test_an_open_point_is_confirmed_by_name(c, admin_engine):
    p = S.finished(admin_engine, verdicts={"SUPPORTED": 9, "CONTRADICTED": 1})
    assert next(x for x in passport(c, p)["checks"] if x["key"] == "facts")["state"] == "open"
    r = S.approve(c, "approver", p, code=409, error="PASSPORT_CHECKS_OPEN")
    assert r["details"]["checks"] == ["facts"]
    S.approve(c, "approver", p, confirmed_checks=["facts", "rules"])
    assert passport(c, p)["approval"]["confirmed"] == ["Facts"]  # only what was really open


def test_a_practice_run_can_be_rehearsed_and_never_published(c, admin_engine):
    p = S.finished(admin_engine, real=False)
    assert "words" in [x["key"] for x in passport(c, p)["checks"] if x["state"] == "fail"]
    S.approve(c, "approver", p, code=409, error="TEST_FIXTURE_NOT_PUBLISHABLE")
    S.approve(c, "approver", p, publication=False)
    assert passport(c, p)["approval"]["state"] == "covers"


def test_a_person_of_the_whole_client_binds_the_same_passport(c, db, admin_engine):
    """Without a brand in the session row security hides the records of the brand: the binding must still be made and asked."""
    p = S.finished(admin_engine)
    S.approve(c, "boss", p)
    assert passport(c, p)["approval"]["state"] == "covers"
    S.change(admin_engine, p, channel="elsewhere")
    with db.scoped(T1) as conn:  # no brand
        assert AD.publish_authorization(conn, AD.load(conn, p["approval"]), None) == "PASSPORT_CHANGED"


def test_an_older_approval_stays_valid_and_is_named_so(c, db, admin_engine):
    p = S.finished(admin_engine)
    S.approve(c, "approver", p)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM content_passport_approvals WHERE approval_id=:a"), {"a": uuid.UUID(p["approval"])})
    assert passport(c, p)["approval"]["state"] == "older" and usable(db, p) is None


def test_who_may_read_and_who_may_record(c, admin_engine):
    p = S.finished(admin_engine)
    now = passport(c, p, "viewer")
    assert now["can_record"] is False and now["why_not"]
    for who in ("neighbour", "stranger"):
        S.call(c, who, f"content/items/{p['id']}/passport", code=404)
        S.call(c, who, f"content/items/{p['id']}/passport", {"passport_sha256": now["passport_sha256"]}, code=404)
    for who in ("viewer", "approver", "bot"):
        S.call(c, who, f"content/items/{p['id']}/passport", {"passport_sha256": now["passport_sha256"]}, code=403, error="FORBIDDEN")
    assert S.call(c, "padmin", f"content/items/{p['id']}/passport", tenant_id=T1)["passport_sha256"] == now["passport_sha256"]
    S.call(c, "padmin", f"content/items/{p['id']}/passport", {"passport_sha256": now["passport_sha256"]}, code=403)
    assert S.call(c, "maker", f"content/items/{p['id']}/passport", {"passport_sha256": now["passport_sha256"]})["recorded_version"] == 1


def test_a_record_cannot_be_changed_or_deleted(c, db, admin_engine):
    p = S.finished(admin_engine)
    S.approve(c, "approver", p)
    for sql in ("UPDATE content_passports SET version = 9", "DELETE FROM content_passports", "UPDATE content_passport_approvals SET content_version = 9",
                "DELETE FROM content_passport_approvals"):
        with pytest.raises(DBAPIError), db.scoped(T1, S.A) as conn:
            conn.execute(text(sql))
    with db.scoped(T1, S.B2) as conn:
        assert conn.execute(text("SELECT count(*) FROM content_passports")).scalar() == 0
    with db.scoped(T1) as conn:
        assert conn.execute(text("SELECT count(*) FROM content_passport_approvals")).scalar() == 0


def test_a_receipt_counts_only_for_exactly_the_approved_piece(c, admin_engine):
    """COV-02: another hash or another property is named so, a practice run is no publication, another piece's receipt is not shown."""
    p, other = S.finished(admin_engine), S.finished(admin_engine, "Another piece")
    S.approve(c, "approver", p)
    good = S.job(admin_engine, p)
    wrong = {S.job(admin_engine, p, asset_sha="0" * 64), S.job(admin_engine, p, prop=S.PROP2)}
    practice, theirs = S.job(admin_engine, p, synthetic=True), S.job(admin_engine, other)
    got = {x["job_id"]: x for x in passport(c, p)["publications"]}
    assert set(got) == {good, *wrong, practice} and theirs not in got
    assert got[good]["exact"] and got[good]["has_receipt"] and not got[good]["practice"] and got[practice]["practice"]
    assert not any(got[x]["exact"] for x in wrong)
