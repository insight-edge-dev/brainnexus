"""Mission 45 (C032, C051): a translation a person writes, and a Short from a long video (throwaway database; nothing is rendered)."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.core import derived_versions as D
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def clean(admin_engine):
    yield
    S.wipe(admin_engine)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM client_content_requests WHERE brand_id = :b"), {"b": S.A})
        x.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%'"))


def derived(c, who, p, path="", body=None, **kw):
    return S.call(c, who, f"content/items/{p['id']}/derived{path}", body, **kw)


def hindi(c, p, **change):
    lines = derived(c, "maker", p)["lines"]
    return {"language": "hi", "translator": "A person of the client", "terms": [], "words": {x["key"]: "हिंदी पाठ " + "क" * (i + 1) if not D.numbers(x["text"]) else x["text"] for i, x in enumerate(lines)}} | change


def test_the_rules_of_a_translation():
    lines = [{"key": "hook", "label": "First sentence", "text": "Risk 2 percent."}]
    assert D.check_translation(lines, {"hook": ""}, "hi", [], "A person")[0] == ["First sentence is not translated."]
    assert D.check_translation(lines, {"hook": "3 प्रतिशत जोखिम।"}, "hi", [], "A person")[0] == ["First sentence: the numbers are not the same."]
    bad, vtt = D.check_translation(lines, {"hook": "२ प्रतिशत जोखिम।"}, "hi", [], "A person")
    assert not bad and vtt and vtt.startswith("WEBVTT") and "जोखिम" in vtt
    assert D.check_translation(lines, {"hook": "२ प्रतिशत जोखिम।"}, "hi", [{"source": "risk", "target": "रिस्क"}], "A person")[0]


def test_a_short_takes_whole_points_and_keeps_the_notice():
    src = {"title": "T", "hook": "What first?", "points": [{"heading": "One", "text": "word " * 100}, {"heading": "Two", "text": "word " * 90}, {"heading": "Three", "text": "word " * 30}],
           "notice": "For education only.", "language": "en"}
    p = D.short_plan(src)
    assert p["points"] == [1, 3] and p["seconds"] <= p["most_seconds"] and p["parts"][-1]["key"] == "notice" and not p["problems"]
    assert "Leave a point out" in D.short_plan(src, [1, 2])["problems"][0] and D.short_plan(src, [])["problems"]


def test_a_translation_is_written_checked_accepted_and_used(c, admin_engine):
    p = S.finished(admin_engine, "Weekly review")
    body = hindi(c, p)
    first = {**body, "words": {**body["words"], "closing": ""}}
    (t,) = derived(c, "maker", p, "/translation", first)["translations"]
    assert t["problems"] == ["Last sentence is not translated."]
    decide = {"revision": 1, "accept": True, "note": "Read it aloud."}
    derived(c, "editor", p, f"/{t['derived_id']}/decision", decide, code=409, error="NOT_FINISHED")
    (t,) = derived(c, "maker", p, "/translation", body)["translations"]
    assert t["revision"] == 2 and not t["problems"] and t["decide_blocked"] == "Another person decides about it."
    S.call(c, "maker", f"content/items/{p['id']}/native", {"platform": "whatsapp", "format": "text", "language": "hi"}, code=409, error="TRANSLATION_MISSING")
    derived(c, "editor", p, f"/{t['derived_id']}/decision", decide, code=409, error="VERSION_CHANGED")
    derived(c, "maker", p, f"/{t['derived_id']}/decision", {**decide, "revision": 2}, code=409, error="SECOND_PERSON")
    (t,) = derived(c, "editor", p, f"/{t['derived_id']}/decision", {**decide, "revision": 2})["translations"]
    assert t["state"] == "accepted" and t["body"]["subtitles"].startswith("WEBVTT")
    v = S.call(c, "maker", f"content/items/{p['id']}/native", {"platform": "whatsapp", "format": "text", "language": "hi"})
    (n,) = v["versions"]
    assert n["language"] == "hi" and body["words"]["title"] in n["body"]["text"] and n["approval"] is None  # its own approval comes later
    # the English version is another one, and a changed piece makes the translation out of date
    assert len(S.call(c, "maker", f"content/items/{p['id']}/native", {"platform": "whatsapp", "format": "text"})["versions"]) == 2
    S.change(admin_engine, p, script=S.words("Weekly review, new words"))
    (t,) = derived(c, "maker", p)["translations"]
    assert t["outdated"]


def test_the_word_list_of_a_brand_grows_with_accepted_translations_only(c, admin_engine):
    first, second = S.finished(admin_engine, "Weekly review"), S.finished(admin_engine, "Weekly plan")
    term = {"source": "zinnia", "target": "ज़िनिया"}  # a word this piece does not use, so nothing is wrong without it
    (t,) = derived(c, "maker", first, "/translation", hindi(c, first, terms=[term]))["translations"]
    assert not t["problems"] and derived(c, "maker", second)["word_lists"] == {}
    derived(c, "editor", first, f"/{t['derived_id']}/decision", {"revision": 1, "accept": True, "note": "Read it aloud."})
    assert derived(c, "maker", second)["word_lists"] == {"hi": [term]}
    later = {**term, "target": "ज़ीनिया"}
    (t,) = derived(c, "maker", second, "/translation", hindi(c, second, terms=[later]))["translations"]
    assert derived(c, "editor", second, f"/{t['derived_id']}/decision", {"revision": 1, "accept": True, "note": "The newer spelling."})["word_lists"] == {"hi": [later]}
    other = S.finished(admin_engine, "Another brand", brand=S.B2, prop=None)
    assert derived(c, "neighbour", other)["word_lists"] == {}  # nothing of the first brand


def test_an_accepted_short_becomes_one_ordinary_request(c, db, admin_engine):
    p = S.finished(admin_engine, "Spread explained", pipeline="longform")
    (s,) = derived(c, "maker", p, "/short", {"points": None})["shorts"]
    assert s["body"]["points"] == [1, 2] and s["state"] == "draft"
    derived(c, "maker", p, "/short", {"points": [9]}, code=422, error="VALIDATION_FAILED")
    (s,) = derived(c, "maker", p, "/short", {"points": [2]})["shorts"]
    (s,) = derived(c, "editor", p, f"/{s['derived_id']}/decision", {"revision": s["revision"], "accept": True, "note": "Good and short."})["shorts"]
    with db.scoped(T1, S.A) as conn:
        (r,) = conn.execute(text("SELECT request_id::text AS id, format, state, topic, details FROM client_content_requests WHERE brand_id = :b"), {"b": S.A}).mappings()
        assert r["id"] == s["request_id"] and (r["format"], r["state"], r["topic"]) == ("shorts", "SUBMITTED", "Spread explained") and "Look at it every week." in r["details"]
        assert "Write the limit down." not in r["details"]
    derived(c, "editor", p, f"/{s['derived_id']}/decision", {"revision": s["revision"], "accept": True, "note": "Once more please."}, code=409, error="ALREADY_DECIDED")
    other = S.finished(admin_engine, "A picture")
    derived(c, "maker", other, "/short", {"points": None}, code=409, error="FORMAT_NOT_POSSIBLE")


def test_who_may_not(c, admin_engine):
    p, sample = S.finished(admin_engine, "Pip explained"), S.finished(admin_engine, "Sample", real=False)
    body = hindi(c, p)
    for who, code in (("viewer", 403), ("bot", 403), ("padmin", 403), ("neighbour", 404), ("stranger", 404)):
        derived(c, who, p, "/translation", body, code=code)
    derived(c, "maker", p, "/translation", {**body, "language": "en"}, code=422, error="VALIDATION_FAILED")
    derived(c, "maker", p, "/translation", {**body, "words": {**body["words"], "other": "x"}}, code=422, error="VALIDATION_FAILED")
    derived(c, "maker", sample, "/translation", body, code=409, error="NO_WORDS")
