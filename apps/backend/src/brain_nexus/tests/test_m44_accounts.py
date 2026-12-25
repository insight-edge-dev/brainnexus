"""Mission 44 (OP-11): reading the provider accounts and recommending presenters. No network, no database: a scripted
transport stands for the providers, and the command itself stays closed for an AI or CI session."""

from __future__ import annotations

import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from brain_nexus.connectors.adapters.elevenlabs_adapter import ElevenLabsClient, elevenlabs_config_from
from brain_nexus.connectors.adapters.heygen_adapter import HeyGenClient, heygen_config_from
from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media.presenter_recommend import GIVEN_NAME_NOTE, by_given_name, recommend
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


MODELS = [{"model_id": "eleven_multilingual_v2", "can_do_text_to_speech": True, "maximum_text_length_per_request": 10000,
           "languages": [{"language_id": "en"}, {"language_id": "hi"}]}]


def refused(status, code, field="code"):
    return ok({"detail": {field: code, "message": "text with a secret: el-SECRET"}}, status)


def speech_routes(tier="creator", status="active", **voice):
    return FakeTransport({("GET", "/v1/user/subscription"): [ok({"tier": tier, "status": status, "character_count": 5,
                                                                 "character_limit": 100000})],
                          ("GET", "/v1/models"): [ok(MODELS)],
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
    # documented: the request was valid, HeyGen only cannot price this account in advance. Named, but no failure.
    assert (f.not_read, f.not_estimable, f.estimates) == ({}, ("video_1",), ()) and f.elevenlabs and f.heygen
    assert any("NOT ESTIMABLE" in x and "upper bounds" in x for x in cmd.account_lines(f))
    s, v, *_ = clients(tmp_path, video=routes({("POST", "/v3/pricing/estimate"): [err(400, "invalid_parameter")]}))
    f = pa.read(s, v, voices={"en": "v_en"}, now=NOW, clips=[("video_1", 15, "9:16")])
    assert list(f.not_read) == ["heygen price video_1"] and f.not_estimable == () and f.elevenlabs and f.heygen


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
    env = {k: str(tmp_path / n) for k, n in (("BN_HEYGEN_CATALOG", "cat.json"), ("BN_PROVIDER_ACCOUNTS", "acc.json"),
                                             ("BN_PROVIDER_CONFIG", "none.json"), ("BN_BENCHMARK_APPROVAL", "approval.json"))}
    for k, v_ in env.items():
        monkeypatch.setenv(k, v_)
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
    page = (tmp_path / "presenter-previews.html").read_text(encoding="utf-8")
    assert "look_3" in page and "judge from the picture" in page and "Ravi Business Front" in page
    (tmp_path / "presenter-previews.html").unlink()
    assert cmd.main(["--previews"], io={**io_, "stdout": _Tty()}) == 0 and (tmp_path / "presenter-previews.html").is_file()


# ---- which settings are really used ----------------------------------------------------------------------------------
def project(tmp_path, en="old_en", hi="old_hi", name="main"):
    root = tmp_path / name
    (root / ".local").mkdir(parents=True, exist_ok=True)
    (root / ".env").write_text(f"ELEVENLABS_VOICE_ID_EN={en}\nELEVENLABS_VOICE_ID_HI={hi}\nELEVENLABS_API_KEY="
                               f"{ENV['ELEVENLABS_API_KEY']}\nHEYGEN_API_KEY={ENV['HEYGEN_API_KEY']}\n", encoding="utf-8")
    return root


def run_reading(root, voices, **environ):
    """The whole command as a person would run it in a worktree, with the main project's folder as ``--root``."""
    speech = FakeTransport({("GET", "/v1/user/subscription"): [ok({"tier": "creator", "status": "active"})],
                            ("GET", "/v1/models"): [ok(MODELS)],
                            ("GET", "/v2/voices"): [ok({"voices": [{"voice_id": v} for v in voices], "has_more": False})],
                            **{("GET", f"/v1/voices/{v}"): [ok({**VOICE, "voice_id": v})] for v in voices},
                            ("GET", "/v1/voices/"): [refused(400, "voice_not_found")]})
    video, out, env = routes(), _Tty(), {"BN_ENV": "dev", **environ}

    def make(cfg, got):
        return (ElevenLabsClient(elevenlabs_config_from(cfg, environ=got), transport=speech, environ=got),
                HeyGenClient(heygen_config_from(cfg), transport=video, environ=got))

    rc = cmd.main(["--read-accounts", "--root", str(root)], io={"stdin": _Tty(), "stdout": out, "environ": env, "clients": make})
    text = out.getvalue()
    assert not [k for k in ENV.values() if k in text] and "SECRET" not in text
    return rc, text, pa.load(root / ".local" / "provider_accounts.json"), speech


def test_a_file_that_was_not_saved_is_seen_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(tmp_path / "cat.json"))
    root = project(tmp_path)  # the editor shows new_en, but the file on disk still has old_en
    os.utime(root / ".env", (1_766_534_760, 1_766_534_760))
    rc, text, facts, sent = run_reading(root, ["new_en", "new_hi"])
    saved = datetime.fromtimestamp(1_766_534_760).strftime("%d %b %Y %H:%M:%S")
    assert rc == 2 and str(root / ".env") in text and f"Last saved: {saved}" in text and "Ctrl+S" in text
    assert text.index("English voice: old_en   <- settings file") < text.index("VOICE_NOT_FOUND")
    assert "voice ID old_en, HTTP 400, provider code voice_not_found" in text
    assert "not among the 2 voices of the account this key belongs to" in text and "My Voices" in text
    assert facts.asked["en"].model_dump() == {"voice_id": "old_en", "source": "settings file", "result": "VOICE_NOT_FOUND"}
    assert facts.account_voices == 2 and [f.voice_id for f in facts.failures] == ["old_en", "old_hi"]
    assert sum("/v2/voices" in c["url"] for c in sent.calls) == 1  # one list for both
    assert {c for c, p in codes(facts, voices=("old_en",), now=facts.read_at) if p == "elevenlabs"} == {"VOICE_NOT_FOUND"}
    project(tmp_path, "new_en", "new_hi")  # saved
    rc, text, facts, sent = run_reading(root, ["new_en", "new_hi"])
    assert rc == 0 and "English voice: new_en   <- settings file" in text and "old_en" not in text
    assert facts.asked["hi"].result == "FOUND" and facts.model.problems == () and facts.account_voices is None
    assert "listed, makes speech, lists English and Hindi" in text


def test_an_inherited_value_and_the_approval_file_are_marked(tmp_path, monkeypatch):
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(tmp_path / "cat.json"))
    root = project(tmp_path, "file_en", "file_hi")
    (root / ".local" / "benchmark_approval.json").write_text(json.dumps({"rights": {"hindi_voice_id": "form_hi"}}),
                                                             encoding="utf-8")
    rc, text, facts, _ = run_reading(root, ["shell_en", "form_hi"], ELEVENLABS_VOICE_ID_EN="shell_en",
                                     ELEVENLABS_API_KEY=ENV["ELEVENLABS_API_KEY"])
    assert rc == 0 and "English voice: shell_en   <- inherited from this terminal window, NOT from the settings file" in text
    assert "Hindi voice: form_hi   <- approval file (rights.hindi_voice_id) overrides the settings; settings file: file_hi" in text
    assert "ELEVENLABS_API_KEY: the key is inherited" in text and "HEYGEN_API_KEY: the key" not in text
    assert "Speech model: eleven_multilingual_v2   <- built-in default; ELEVENLABS_MODEL_ID is not set" in text
    assert facts.asked["hi"].voice_id == "form_hi" and "approval file" in facts.asked["hi"].source


def test_a_worktree_uses_the_main_projects_files_and_copies_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(tmp_path / "cat.json"))
    root = project(tmp_path, "file_en", "file_hi")
    env = {"BN_ENV": "dev"}
    seen = cmd.load_settings(env, root)
    assert seen["file"] == root / ".env" and seen["origin"]["ELEVENLABS_VOICE_ID_EN"] == "root .env"
    assert {k: Path(env[k]).parent for k in cmd.LOCAL_FILES} == dict.fromkeys(cmd.LOCAL_FILES, root / ".local")
    assert cmd.main(["--read-accounts", "--root", str(tmp_path / "nowhere")], io={"environ": {}}) == 2
    assert "SETTINGS_FILE_NOT_FOUND" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cmd.main(["--check", "--root", str(root)], io={"environ": {}})


@pytest.mark.parametrize("status,sent,field,code", [
    (400, "voice_not_found", "code", "VOICE_NOT_FOUND"), (404, "voice_not_found", "status", "VOICE_NOT_FOUND"),
    (403, "voice_access_denied", "code", "VOICE_ACCESS_DENIED"),
    (403, "insufficient_permissions", "code", "KEY_LACKS_PERMISSION"),
    (401, "missing_permissions", "status", "KEY_LACKS_PERMISSION"), (401, "invalid_api_key", "code", "KEY_REJECTED"),
    (401, None, "code", "KEY_REJECTED"), (403, "subscription_required", "code", "PLAN_DOES_NOT_ALLOW"),
    (429, "rate_limit_exceeded", "code", "RATE_LIMITED"), (429, "system_busy", "code", "RATE_LIMITED")])
def test_every_refusal_has_its_own_code_and_names_the_voice(tmp_path, status, sent, field, code):
    speech = FakeTransport({("GET", "/v1/user/subscription"): [ok({"tier": "creator", "status": "active"})],
                            ("GET", "/v2/voices"): [ok({"voices": [], "has_more": False})],
                            ("GET", "/v1/voices/v_x"): [refused(status, sent, field)]})
    s, v, *_ = clients(tmp_path, speech=speech)
    f = pa.read(s, v, voices={"en": "v_x"}, now=NOW)
    said = f.not_read["elevenlabs voice en"]
    assert f.failures[0].code == f.asked["en"].result == code and f"voice ID v_x, HTTP {status}" in said
    assert (sent or "HTTP") in said and "SECRET" not in f.model_dump_json()
    assert any("/v2/voices" in c["url"] for c in speech.calls) == (code == "VOICE_NOT_FOUND")


def test_the_voice_requests_are_exactly_the_documented_ones(tmp_path):
    pages = [ok({"voices": [{"voice_id": f"v{i}"} for i in range(100)], "has_more": True, "next_page_token": "a b&c"}),
             ok({"voices": [{"voice_id": "last"}, {"voice_id": "bad id"}, "x"], "has_more": False, "next_page_token": None})]
    speech = FakeTransport({("GET", "/v2/voices"): pages, ("GET", "/v1/voices/v_en"): [ok(VOICE)]})
    s, *_ = clients(tmp_path, speech=speech)
    ids, whole = s.account_voices()
    s.get_voice("v_en")
    base = "https://api.elevenlabs.io"
    assert whole and len(ids) == 101 and [c["url"] for c in speech.calls] == [
        f"{base}/v2/voices?page_size=100&include_total_count=false",
        f"{base}/v2/voices?page_size=100&include_total_count=false&next_page_token=a%20b%26c", f"{base}/v1/voices/v_en"]
    assert all(c["method"] == "GET" and c["body"] is None and c["headers"]["xi-api-key"] == ENV["ELEVENLABS_API_KEY"]
               for c in speech.calls)
    speech.routes[("GET", "/v2/voices")] = [ok({"voices": [], "has_more": True, "next_page_token": "again"})]
    assert s.account_voices(max_pages=3) == (set(), False)


def test_a_model_that_cannot_do_the_work_is_named(tmp_path):
    speech = speech_routes()
    speech.routes[("GET", "/v1/models")] = [ok([{**MODELS[0], "languages": [{"language_id": "en"}]}])]
    s, v, *_ = clients(tmp_path, speech=speech)
    f = pa.read(s, v, voices={"en": "v_en"}, now=NOW, model_id="eleven_multilingual_v2")
    assert f.model.problems == ("MODEL_LANGUAGE_MISSING: eleven_multilingual_v2 does not list 'hi'",)
    assert codes(f) == {("SPEECH_MODEL_NOT_READY", "elevenlabs")}
    f = pa.read(s, v, voices={"en": "v_en"}, now=NOW, model_id="eleven_other")
    assert f.model.problems == ("MODEL_NOT_LISTED: eleven_other",)


# ---- a long avatar list ----------------------------------------------------------------------------------------------
class Long(FakeTransport):
    """``pages`` pages of 50 looks without tags, as HeyGen's account answered; page ``slow`` is refused once with 429."""

    def __init__(self, pages, slow=0, broken=0):
        super().__init__({})
        self.pages, self.slow, self.broken = pages, slow, broken

    def request(self, method, url, **kw):
        n = int(url.split("token=p")[1].split("&")[0]) if "token=p" in url else 1
        self.calls.append(n)
        if n == self.broken or (n == self.slow and self.calls.count(n) == 1):
            return err(429, "rate_limited", {"retry-after": "2"})
        rows = [look(n * 100 + i, "Nikhil L6 Front" if (n, i) == (150, 0) else f"Person {i}") for i in range(50)]
        return ok({"data": rows, "has_more": n < self.pages, "next_token": f"p{n + 1}" if n < self.pages else None})


def test_more_than_a_hundred_pages_are_read_and_a_cut_list_says_so(tmp_path):
    _s, video, *_ = clients(tmp_path, video=(sent := Long(160, slow=120)))
    waits, seen = [], []
    video._sleep = waits.append
    looks, bad, more = video.read_avatar_looks(ownership="public", progress=lambda p, n: seen.append((p, n)))
    assert (len(looks), bad, more) == (8000, 0, False) and waits == [2.0] and seen[-1] == (160, 8000)
    rows, odd = pc.keep_valid("avatars", [vars(x) for x in looks])
    assert odd == 0
    cache = pc.write_cache("avatars", rows, scope="public", path=tmp_path / "c.json", complete=True) and \
        pc.load_cache(tmp_path / "c.json")
    assert cache["avatars"]["complete"] is True and len(cache["avatars"]["items"]) == 8000
    assert len(pc.catalog_view(cache, {}, brand_id="b", use="short_presenter")["avatars"]) <= pc.MAX_VIEW
    r = recommend(rows, complete=True)
    assert r["items"] == [] and any("no tags" in n for n in r["notes"])  # a word like Front is no business evidence
    named = by_given_name(rows)
    assert [x["name"] for x in named] == ["Nikhil L6 Front"] and "does not state" in GIVEN_NAME_NOTE
    # our own limit
    _s, video, *_ = clients(tmp_path, video=(sent := Long(500)))
    looks, _bad, more = video.read_avatar_looks(ownership="public")
    assert (len(looks), more, len(sent.calls)) == (20_000, True, 400) and len(looks) <= pc.MAX_ITEMS
    # a page that stays refused: what was read is kept, and the answer says that it is not the whole list
    _s, video, *_ = clients(tmp_path, video=Long(160, broken=130))
    video._sleep = waits.append
    looks, _bad, more = video.read_avatar_looks(ownership="public", progress=lambda *_a: None)
    assert (len(looks), more) == (129 * 50, True)
    assert "Chosen from the 6,450 looks" in recommend([vars(x) for x in looks], complete=False)["notes"][0]


def test_the_preview_page_escapes_what_a_provider_wrote(tmp_path):
    rows = [{**vars_, "name": "Priya <script>alert(1)</script>"} for vars_ in pc.keep_valid("avatars", [
        {"avatar_id": "x1", **{k: v for k, v in look(1, "Priya").items() if k in pc.AVATAR_FIELDS}}])[0]]
    text = cmd.write_previews(rows, False, tmp_path / "p.html").read_text(encoding="utf-8")
    assert "<script" not in text and "&lt;script&gt;" in text and "HeyGen has more" in text and "default-src 'none'" in text
