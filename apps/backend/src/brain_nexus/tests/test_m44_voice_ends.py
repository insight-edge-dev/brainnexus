"""Mission 44 (beyond RC4): voices whose end is announced: said early, never taken by itself, refused after the day."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import studio_choice as ch
from brain_nexus.media import studio_library as sl
from brain_nexus.media import voice_ends as ve

DAY = ve.announced()["elevenlabs"]["premade"]
NOTE = "This voice is announced to end on 31 Dec 2026."


def at(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc)


def test_where_an_end_comes_from(tmp_path, monkeypatch):
    end = ve.end_of("elevenlabs", "premade", None, seen_at=at(DAY))
    assert end.note == NOTE and not ve.over(end, at(DAY)) and ve.over(end, at(DAY + timedelta(days=1)))
    assert ve.end_of("elevenlabs", "professional", None) is None and ve.end_of("heygen", "premade", None) is None
    assert ve.end_of("elevenlabs", "premade", None, seen_at=at(DAY + timedelta(days=2))) is None  # it still exists afterwards
    own = ve.end_of("elevenlabs", "premade", int(at(date(2027, 3, 1)).timestamp()))
    assert own.note == "Its owner ends this voice on 1 Mar 2027."
    (other := tmp_path / "ends.json").write_text('{"elevenlabs": {"premade": {"ends_on": "2027-06-30"}}}', encoding="utf-8")
    monkeypatch.setenv(ve.ENV, str(other))  # another date needs no release
    assert ve.end_of("elevenlabs", "premade", None).on == date(2027, 6, 30)


@pytest.mark.parametrize("read,now,codes", [(DAY - timedelta(days=2), DAY, []), (DAY, DAY + timedelta(days=1), ["VOICE_ENDED"]),
                                            (DAY + timedelta(days=1), DAY + timedelta(days=2), [])])
def test_real_orders_are_refused_after_the_day_unless_the_account_still_lists_it(read, now, codes):
    v = pa.VoiceFacts(voice_id="v_en", name="Bella", category="premade")
    f = pa.AccountFacts(read_at=at(read), elevenlabs=pa.SpeechAccount(plan="creator", status="active", voices={"en": v}))
    assert [c for c, *_ in pa.problems(f, ["elevenlabs"], voice_ids=["v_en"], now=at(now))] == codes
    assert pa.warnings(f, ["v_en"]) == ([] if read > DAY else [f"Bella: {NOTE}"])


def person(pid: str, kind: str, **over):
    return {"provider_id": "elevenlabs", "kind": "voice", "person_id": pid, "name": pid, "person_type": kind, "languages": ["en"],
            "facts": {}, "available": True, "last_seen_at": at(DAY - timedelta(days=3)), **over}


def ctx():
    st = sl.Standing(tenant_id="t", brand_id="b", all_open=True, offered=set(), collections={}, rights=[],
                     favourites={("elevenlabs", "voice", "ending")}, avatars={}, voices={}, facts=None, today=DAY)
    ask = ch.Ask(content_format="faceless_vertical", language="en", simulated=True)
    return ch._Ctx("t", "b", ask, "portrait", "", {}, st, set(), [])


def test_automatic_takes_a_lasting_voice_when_one_fits_and_warns_when_none_does():
    ending, lasting, other = person("ending", "premade"), person("lasting", "professional"), person("hindi", "professional",
                                                                                                     languages=["hi"])
    got = ctx().pick("voice", [ending, lasting], "automatic", "ending", "brand", None)
    assert got["choice"]["person_id"] == "lasting" and {c["warning"] for c in got["candidates"]} == {None, NOTE}
    got = ctx().pick("voice", [ending, other], "automatic", None, "brand", None)
    assert (got["choice"]["person_id"], got["choice"]["warning"]) == ("ending", NOTE)
    got = ctx().pick("voice", [ending, lasting], "manual", "ending", "brand", None)  # a person's own choice stays
    assert (got["choice"]["person_id"], got["choice"]["warning"]) == ("ending", NOTE)
