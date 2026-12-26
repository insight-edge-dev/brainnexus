"""Mission 45 (T41): the word list of a brand. Pure rules, and a run whose words the brand never uses. Mock providers only."""

import pytest
from sqlalchemy import text

from brain_nexus.core import brand_words as bw
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, check_brand_settings
from brain_nexus.core.contracts import Scope
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m44_language import B, api, generated, stage, start  # noqa: F401 - one brand with approved knowledge


def never(*w: str) -> list[dict]:
    return bw.clean([{"word": x, "use": "never"} for x in w])


def test_whole_words_only_in_both_scripts():
    assert bw.look("A Cheap offer", never("cheap"))["never"] == [{"word": "cheap", "found": "Cheap", "instead": ""}]
    assert not bw.look("Cheaper, and cheapest", never("cheap"))["never"]
    assert bw.look("easy  money today", never("easy money"))["never"]
    assert bw.look("यह सस्ता है।", never("सस्ता"))["never"] and bw.look("सस्ता।", never("सस्ता"))["never"]
    assert not bw.look("काम करें", never("कर"))["never"]  # a vowel sign belongs to the word
    assert bw.look("C++ (basics)", never("C++"))["never"]


def test_another_way_of_writing_is_reported_and_not_refused():
    words = bw.clean([{"word": "BrightPath", "use": "write"}])
    assert bw.look("BrightPath helps", words) == {"never": [], "written": []}
    assert bw.look("Brightpath and BrightPath", words)["written"] == [{"word": "BrightPath", "found": "Brightpath"}]
    assert bw.look("Clear words", bw.clean([{"word": "clear", "use": "write"}]))["written"] == []  # the start of a sentence


@pytest.mark.parametrize("bad", ["text", [{"word": "x"}], [{"word": "", "use": "never"}], [{"word": "...", "use": "never"}], [{"word": "a" * 81, "use": "never"}],
                                 [{"word": "a", "use": "maybe"}], [{"word": "a", "use": "never", "more": 1}], [{"word": "Aa", "use": "never"}, {"word": "aA", "use": "write"}],
                                 [{"word": f"w{i}", "use": "never"} for i in range(201)]])
def test_a_list_that_cannot_be_used_is_refused(bad):
    with pytest.raises(ClientError) as e:
        check_brand_settings({"words": bad})
    assert (e.value.status, e.value.code) == (422, "VALIDATION_FAILED")


def test_an_empty_list_clears_it_and_spaces_are_tidied():
    assert check_brand_settings({"words": []}) == {"words": None}
    assert check_brand_settings({"words": [{"word": "  easy   money ", "use": "never", "instead": "a plan", "note": ""}]}) == {
        "words": [{"word": "easy money", "use": "never", "instead": "a plan"}]}


def test_a_piece_with_a_word_the_brand_never_uses_stops_before_anything_is_made(api, db, settings):  # noqa: F811
    def who(tenant: str, *roles: str) -> Principal:
        return Principal(actor_id="words-person", roles=frozenset(roles), scope=Scope(tenant_id=tenant, brand_id=None, property_id=None), human=True)

    def save(words: list[dict], p=who(T1, "tenant_admin")) -> dict:
        with db.scoped(T1, B) as conn:
            v = conn.execute(text("SELECT version FROM brands WHERE brand_id=:b"), {"b": B}).scalar_one()
        return clients.update_brand(p, T1, B, {"expected_version": v, "settings": {"words": words}})

    clients = ClientStore(db, settings)
    entry = {"word": "calm month", "use": "never", "instead": "quiet month"}  # in the subject, which nobody rewrites
    for p in (who(T1, "brand_editor"), who(T2, "tenant_admin")):
        with pytest.raises(ClientError):
            save([entry], p)
    assert bw.of_brand(db, T1, B) == []
    assert save([entry])["settings"]["words"] == [entry]
    assert bw.of_brand(db, T1, B) == [entry] and bw.of_brand(db, T2, B) == []
    topic = "Money habits for a calm month"
    run = start(api, "whatsapp", topic=topic)
    s = stage(run, "compliance")
    assert s["status"] == "HELD" and s["reason"].startswith("BRAND_WORD_NOT_ALLOWED") and "quiet month" in s["reason"], s
    assert stage(run, "video_composition")["status"] == "HELD" and stage(run, "approval")["status"] == "HELD"
    ex = generated(db, run)
    with db.scoped(T1, B) as conn:
        assert conn.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"), {"a": ex["approval_id"]}).scalar_one() == "REVOKED"
        assert conn.execute(text("SELECT status FROM content_calendar_entries WHERE content_execution_id=:e"), {"e": ex["execution_id"]}).scalar_one() == "CANCELLED"
    save([{"word": "SAVE this", "use": "write"}])  # a way of writing is a hint for the reviewer, no refusal
    s = stage(start(api, "whatsapp", topic="Money habits for a busy month"), "compliance")
    assert s["status"] == "PASS" and "writes it differently" in s["reason"], s
    assert "words" not in save([])["settings"]


def test_a_writer_knows_the_list_before_it_writes():
    from brain_nexus.agents.central_brain import brand_voice as bv

    words = bw.clean([{"word": "Cheap", "use": "never", "instead": "affordable"}, {"word": "sure profit", "use": "never", "instead": "guaranteed"},
                               {"word": "NovaTrack", "use": "write"}])
    line = bv._word_line(words)
    assert line == "never write: Cheap (write affordable), sure profit (write guaranteed), write exactly like this: NovaTrack"
    assert bv.lines_for_model({"settings": {"words": line}, "wishes": []}) == [f"Words of the brand: {line}"]
    v = bv._with_words(bv.HouseVoice(avoid=("old",)), words)
    assert v.avoid == ("cheap", "sure profit", "old")
    assert v.prefer == (("affordable", "Cheap"),)  # a promise is never put into a fixed line, whoever asked for it
    assert bv._with_words(bv.HouseVoice(), bw.clean([{"word": "NovaTrack", "use": "write"}])) == bv.HouseVoice()
