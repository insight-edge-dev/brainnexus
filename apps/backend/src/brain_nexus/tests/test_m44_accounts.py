"""Mission 44 (OP-11): reading the provider accounts and recommending presenters. No network, no database: a scripted
transport stands for the providers, and the command itself stays closed for an AI or CI session."""

from __future__ import annotations

import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from brain_nexus.connectors.adapters.elevenlabs_adapter import ElevenLabsClient, elevenlabs_config_from
from brain_nexus.connectors.adapters.heygen_adapter import HeyGenClient, heygen_config_from
from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media.presenter_recommend import recommend
from brain_nexus.tests.test_heygen_adapter import FakeTransport, err, ok

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import activate_benchmark as cmd  # noqa: E402

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
ENV = {"HEYGEN_API_KEY": "hg-" + "Qx7" * 12, "ELEVENLABS_API_KEY": "el-" + "Zp4" * 12}
BOTH = ["heygen-avatar-6", "heygen-avatar-6-turbo", "avatar_iii"]


def look(i, name, tags=(), engines=BOTH, **kw):
    return {"id": f"look_{i}", "name": name, "avatar_type": "studio_avatar", "group_id": f"person_{i}", "tags": list(tags),
            "gender": "female", "supported_api_engines": list(engines), "default_voice_id": None, "status": None,
            "preferred_orientation": "portrait", "preview_image_url": f"https://files2.heygen.ai/a/{i}.webp",
            "preview_video_url": f"https://files2.heygen.ai/a/{i}.mp4", "image_width": 1080, "error": None, **kw}


LOOKS = [look(1, "Anna in Blazer", ["Business", "Office"]), look(2, "Bruce", ["Casual"]),
         look(3, "Ravi Business Front", ["Professional", "Indian"]),
         look(4, "Carla Suit", ["Professional"], engines=["heygen-avatar-6"]),
         look(5, "Dina News Anchor"), look(6, "Priya Office", ["Office"]),
         look(7, "Business Kid", ["Business", "Kid"]), look(8, "Old Studio", ["Business"], engines=["avatar_iii"])]
VOICE = {"voice_id": "v_en", "name": "Narrator", "category": "professional", "available_for_tiers": ["creator"],
         "preview_url": "https://storage.googleapis.com/x/p.mp3", "labels": {"accent": "indian"},
         "sharing": {"status": "copied", "notice_period": 730, "disable_at_unix": None, "public_owner_id": "own_secret"}}


class Heygen(FakeTransport):
    """Prices a call as its documentation describes: Avatar 6 at USD 0.05 and Video 1 at USD 0.02 a second."""

    def request(self, method, url, **kw):
        r = super().request(method, url, **kw)
        if "pricing/estimate" not in url or r.status != 200:
            return r
        b = json.loads(kw["body"])
        usd = 0.05 * b["duration_seconds"] if b["type"].endswith("avatars") else 0.02 * b["body"]["duration"]
        return ok({"data": {"cost_unit": "api_credit", "estimated_cost": usd}})


def routes(over=()):
    r = {("GET", "/v3/avatars/looks"): [ok({"data": [*LOOKS[:4], "not a row", {"id": "bad id!"}], "has_more": True,
                                             "next_token": "t2"}),
                                         ok({"data": [*LOOKS[4:], {**look(9, "Odd\x07"), "gender": "?" * 200}], "has_more": False,
                                             "next_token": None})],
         ("GET", "/v3/users/me"): [ok({"data": {"username": "acct-name", "email": "someone@example.com",
                                                "billing_type": "wallet", "wallet": {"currency": "usd",
                                                                                     "remaining_balance": 100.0}}})],
         ("POST", "/v3/pricing/estimate"): [ok({})]}
    return Heygen({**r, **dict(over)})


def speech_routes(tier="creator", status="active", **voice):
    return FakeTransport({("GET", "/v1/user/subscription"): [ok({"tier": tier, "status": status, "character_count": 5,
                                                                 "character_limit": 100000})],
                          ("GET", "/v1/voices/v_en"): [ok({**VOICE, **voice})],
                          ("GET", "/v1/voices/v_hi"): [ok({**VOICE, "voice_id": "v_hi", "sharing": None})]})


def clients(tmp_path, video=None, speech=None):
    data = {"providers": {"heygen": {"enabled": False}, "elevenlabs": {"enabled": False}}}
    video, speech = video or routes(), speech or speech_routes()
    return (ElevenLabsClient(elevenlabs_config_from(data, environ=ENV), transport=speech, environ=ENV),
            HeyGenClient(heygen_config_from(data), transport=video, environ=ENV), video, speech)


def test_a_broken_row_is_counted_and_never_costs_the_list(tmp_path):
    _s, video, sent, _ = clients(tmp_path)
    looks, bad, more = video.read_avatar_looks(ownership="public")
    assert (len(looks), bad, more) == (9, 2, False)
    assert "ownership=public" in sent.calls[0]["url"] and "token=t2" in sent.calls[1]["url"]
    items, skipped = pc.keep_valid("avatars", [vars(x) for x in looks] + [vars(looks[0])])
    assert (len(items), skipped) == (9, 1)  # a repeated look is counted; an odd word only empties its own field
    pc.write_cache("avatars", items, scope="public", path=tmp_path / "c.json")
    first = pc.load_cache(tmp_path / "c.json")["avatars"]["items"][0]
    assert first["tags"] == ["Business", "Office"] and first["group_id"] == "person_1"
    assert first["preview_image_url"].endswith("/1.webp") and "heygen-avatar-6" in first["supported_api_engines"]


def test_a_preview_from_another_host_is_not_kept(tmp_path):
    bad = look(1, "Anna", preview_image_url="https://evil.example/x.png", preview_video_url="javascript:alert(1)")
    _s, video, *_ = clients(tmp_path, video=FakeTransport({
        ("GET", "/v3/avatars/looks"): [ok({"data": [bad], "has_more": False, "next_token": None})]}))
    a = video.list_avatar_looks()[0]
    assert a.preview_image_url is None and a.preview_video_url is None
    assert pc.keep_valid("avatars", [{**vars(a), "preview_image_url": "https://heygen.ai.evil.example/x"}]) == ([], 1)


def test_the_recommendation_uses_only_what_heygen_says():
    rows, _ = pc.keep_valid("avatars", [{"avatar_id": x["id"], **{k: v for k, v in x.items() if k in pc.AVATAR_FIELDS}}
                                        for x in LOOKS])
    r = recommend(rows)
    assert [x["avatar_id"] for x in r["items"]] == ["look_3", "look_1", "look_6"]
    assert r["items"][0]["indian_evidence"] == ['tag "Indian"'] and r["items"][1]["indian_evidence"] == []
    ids = {x["avatar_id"] for x in recommend(rows, count=9)["items"]}
    # a first name states nothing; not business, a child, or no Avatar 6: not a candidate
    assert ids == {"look_1", "look_3", "look_4", "look_5", "look_6"}
    assert next(x for x in recommend(rows, count=9)["items"] if x["avatar_id"] == "look_6")["indian_evidence"] == []
    r = recommend([x for x in rows if x["avatar_id"] != "look_3"])
    assert any("none is claimed" in n for n in r["notes"]) and recommend(rows) == recommend(list(reversed(rows)))
    assert recommend([{**rows[0], "name": "American Indian Business"}])["items"][0]["indian_evidence"] == []
    only6 = recommend([x for x in rows if x["avatar_id"] == "look_4"])
    assert only6["items"][0]["avatar_3"] is False and len(only6["notes"]) == 3


def test_one_person_is_recommended_once():
    rows = [{"avatar_id": f"a{i}", "name": "Anna", "tags": ["Business"], "group_id": "p1", "supported_api_engines": BOTH}
            for i in range(4)]
    assert len(recommend(rows)["items"]) == 1


def test_reading_keeps_what_matters_and_no_account_detail(tmp_path):
    s, v, sent, _ = clients(tmp_path)
    f = pa.read(s, v, voices={"en": "v_en", "hi": "v_hi"}, now=NOW, reference_image="https://files2.heygen.ai/a/3.webp",
                clips=[("avatar_6", 30, ""), ("avatar_6", 31, ""), ("video_1", 15, "9:16"), ("avatar_3", 60, "16:9"),
                       ("hyperframes", 30, "9:16")])
    assert f.not_read == {} and f.elevenlabs.plan == "creator" and f.heygen.balance == 100.0
    assert f.elevenlabs.voices["en"].shared and f.elevenlabs.voices["en"].notice_days == 730
    assert not f.elevenlabs.voices["hi"].shared
    asked = [c["body"] for c in sent.calls if c["method"] == "POST"]
    assert [x["type"] for x in asked] == ["POST /v3/models/avatars"] * 2 + ["POST /v3/models/videos"]
    assert asked[0]["duration_seconds"] == 30 and "duration_seconds" not in asked[2] and asked[2]["body"]["duration"] == 15
    assert not any(c["method"] == "POST" and "pricing/estimate" not in c["url"] for c in sent.calls)  # only free calls
    assert pa.per_second(f, "avatar_6") == (pytest.approx(0.05), True) and pa.per_second(f, "video_1") == (0.02, False)
    assert pa.per_second(f, "avatar_3") is None
    pa.save(f, tmp_path / "a.json")
    text = (tmp_path / "a.json").read_text(encoding="utf-8")
    assert pa.load(tmp_path / "a.json") == f
    for secret in ("acct-name", "someone@example.com", "own_secret", *ENV.values()):
        assert secret not in text


def test_a_part_that_fails_is_named_and_the_rest_is_kept(tmp_path):
    s, v, *_ = clients(tmp_path, video=routes({("POST", "/v3/pricing/estimate"): [err(422, "not_estimable")]}),
                       speech=speech_routes())
    f = pa.read(s, v, voices={"en": "v_en"}, now=NOW, clips=[("video_1", 15, "9:16")])
    assert list(f.not_read) == ["heygen price video_1"] and f.estimates == () and f.elevenlabs and f.heygen


def codes(f, voices=("v_en",), now=NOW):
    return {(c, p) for c, p, _t in pa.problems(f, ["openai", "elevenlabs", "heygen"], voice_ids=voices, now=now)}


def test_commercial_use_needs_a_paid_plan_and_a_fresh_reading(tmp_path):
    def facts(heygen=None, **speech):
        s, v, *_ = clients(tmp_path, speech=speech_routes(**speech), video=routes(
            {("GET", "/v3/users/me"): [ok({"data": heygen})]} if heygen else {}))
        return pa.read(s, v, voices={"en": "v_en", "hi": "v_hi"}, now=NOW)

    good = facts()
    assert codes(good) == set() and pa.problems(None, ["openai"]) == []
    assert codes(None) == {("ACCOUNT_NOT_READ", "elevenlabs"), ("ACCOUNT_NOT_READ", "heygen")}
    assert codes(good, now=NOW + timedelta(days=8)) == {("ACCOUNT_READ_TOO_OLD", "elevenlabs"),
                                                        ("ACCOUNT_READ_TOO_OLD", "heygen")}
    assert codes(facts(tier="free", status="free")) == {("PAID_PLAN_REQUIRED", "elevenlabs")}
    assert codes(facts(status="past_due")) == {("PAID_PLAN_REQUIRED", "elevenlabs")}
    assert codes(good, voices=("v_other",)) == {("VOICE_NOT_READ", "elevenlabs")}
    gone = facts(sharing={"notice_period": 30, "disable_at_unix": int(NOW.timestamp()) - 1})
    assert codes(gone) == {("VOICE_WITHDRAWN", "elevenlabs")}
    free = facts(heygen={"billing_type": "subscription", "subscription": {"plan": "free"}})
    assert codes(free) == {("PAID_PLAN_REQUIRED", "heygen")}
    assert codes(facts(heygen={"billing_type": None})) == {("PLAN_NOT_KNOWN", "heygen")}


class _Tty(io.StringIO):
    def isatty(self):
        return True


def test_the_command_is_closed_for_an_ai_session_and_reads_everything_for_a_person(tmp_path, monkeypatch, capsys):
    s, v, sent, said = clients(tmp_path)
    for k, name in (("BN_HEYGEN_CATALOG", "cat.json"), ("BN_PROVIDER_ACCOUNTS", "acc.json"),
                    ("BN_PROVIDER_CONFIG", "none.json"), ("BN_BENCHMARK_APPROVAL", "approval.json")):
        monkeypatch.setenv(k, str(tmp_path / name))
    env = {k: str(tmp_path / n) for k, n in (("BN_BENCHMARK_APPROVAL", "approval.json"), ("BN_PROVIDER_CONFIG", "none.json"))}
    env |= {"ELEVENLABS_VOICE_ID_EN": "v_en", "ELEVENLABS_VOICE_ID_HI": "v_hi", **ENV}
    out = _Tty()
    io_ = {"stdin": _Tty(), "stdout": out, "environ": {**env, "CLAUDECODE": "1"}, "clients": lambda *_a: (s, v)}
    assert cmd.main(["--read-accounts"], io=io_) == 2 and "AGENT_OR_CI_SESSION" in capsys.readouterr().out
    assert sent.calls == [] and said.calls == []
    assert cmd.main(["--read-accounts"], io={**io_, "environ": env}) == 0
    text = out.getvalue()
    assert "Ravi Business Front" in text and "https://files2.heygen.ai/a/3.webp" in text and "look_3" in text
    assert "paid plan" in text.lower() and "USD 0.05" in text and "2 rows" in text
    for secret in ("acct-name", "someone@example.com", "own_secret", *ENV.values()):
        assert secret not in text + capsys.readouterr().out
    assert json.loads((tmp_path / "cat.json").read_text(encoding="utf-8"))["avatars"]["scope"] == "public"
    n = len(sent.calls)
    out2 = _Tty()  # the recommendation can be shown again without asking anybody
    assert cmd.main(["--presenters"], io={**io_, "stdout": out2}) == 0 and "look_3" in out2.getvalue() and len(sent.calls) == n
