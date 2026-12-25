"""Avatar & Voice Studio without a database: the reading client cannot order anything, preview addresses, the words taken from
the provider, the estimate, and the studio's workflow steps."""

from __future__ import annotations

import ast
import copy
import inspect
import json

import pytest

from brain_nexus.connectors import catalogue_client as cc
from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import studio_catalogue as cat
from brain_nexus.media import studio_choice as sc
from brain_nexus.media import studio_estimate as se
from brain_nexus.media import studio_minors as minors
from brain_nexus.workflows.automation import definition as D


class Net:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def request(self, method, url, *, headers, body, **_kw):
        self.sent.append((method, url, body))
        status, data, *h = self.answers.pop(0)
        return HttpResponse(status=status, headers=h[0] if h else {}, body=json.dumps(data).encode())


def client(provider, *answers, key="k-test"):
    net = Net(*answers)
    slept = []
    return cc.CatalogueClient(provider, {cc.KEY_NAME[provider]: key}, transport=net, sleep=slept.append, clock=lambda: 0.0), net, slept


@pytest.mark.parametrize("provider,path", [
    ("heygen", "/v3/videos"), ("heygen", "/v2/video/generate"), ("heygen", "/v3/avatars"), ("heygen", "/v3/avatars/looks/a/b"),
    ("heygen", "/v3/avatars/looks/../../videos"), ("heygen", "/v3/avatars/looks/a?x=1"), ("heygen", "/v1/voices/x"),
    ("elevenlabs", "/v1/text-to-speech/abc"), ("elevenlabs", "/v1/voices/add/x"), ("elevenlabs", "/v1/voices"),
    ("elevenlabs", "/v1/sound-generation"), ("elevenlabs", "https://api.elevenlabs.io/v2/voices")])
def test_the_reading_client_reaches_no_generation_address(provider, path):
    c, net, _ = client(provider)
    with pytest.raises(cc.CatalogueError) as e:
        c._get(path)
    assert e.value.code == "ADDRESS_NOT_ALLOWED" and net.sent == []


def test_the_reading_client_only_ever_uses_get_and_never_shows_its_key():
    tree = ast.parse(inspect.getsource(cc))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "request"]
    assert len(calls) == 2 and all(n.args[0].value == "GET" for n in calls)
    assert all(next(k.value.value for k in n.keywords if k.arg == "body") is None for n in calls)
    c, net, slept = client("elevenlabs", (429, {}, {"retry-after": "2"}), (200, {"voices": [], "has_more": False}), key="very-secret")
    assert "very-secret" not in repr(c) + str(vars(c)) and list(c.pages()) == [([], True, None)]
    assert 2.0 in slept and [m for m, _u, _b in net.sent] == ["GET", "GET"]
    with pytest.raises(cc.CatalogueError, match="ADDRESS_NOT_ALLOWED"):
        c.one("../user")
    with pytest.raises(cc.CatalogueError, match="KEY_NOT_CONFIGURED"):
        client("heygen", key="")[0].one("abc")


@pytest.mark.parametrize("url,ok", [
    ("https://files2.heygen.ai/a.png?sig=1", True), ("https://heygen.ai/a.png", True), ("http://files2.heygen.ai/a.png", False),
    ("https://files2.heygen.ai.evil.example/a.png", False), ("https://evilheygen.ai/a.png", False),
    ("https://files2.heygen.ai@evil.example/a.png", False), ("https://files2.heygen.ai:8443/a.png", False),
    ("https://api.heygen.com/v3/videos", False), ("https://127.0.0.1/a.png", False), ("file:///etc/passwd", False),
    ("https://files2.heygen.ai/a b.png", False), ("https://files2.heygen.ai/x/../../y", False), (None, False)])
def test_only_the_providers_own_file_hosts_are_opened(url, ok):
    assert cc.preview_allowed("heygen", url) is ok


def test_an_elevenlabs_preview_must_be_in_the_providers_own_folder():
    assert cc.preview_allowed("elevenlabs", "https://storage.googleapis.com/eleven-public-prod/a.mp3")
    assert not cc.preview_allowed("elevenlabs", "https://storage.googleapis.com/somebody-else/a.mp3")


def test_style_words_come_from_the_provider_and_never_say_where_somebody_is_from():
    r = cat.avatar_row({"id": "x-1", "name": "Priya Suit Office Front", "gender": "Woman", "tags": ["Indian", "Business"],
                        "supported_api_engines": ["heygen-avatar-6"], "avatar_type": "studio_avatar"})
    assert "business" in r["styles"] and r["clothing"] == ["suit"] and r["backgrounds"] == ["office"]
    words = {w for group in cat.WORDS.values() for k, v in group.items() for w in (k, *v)}
    assert not words & {"indian", "asian", "african", "european", "arab", "hindu", "latino", "white", "black", "ethnic"}
    assert "indian" not in {*r["styles"], *r["clothing"], *r["backgrounds"]}


def test_labels_of_two_providers_are_compared_by_meaning():
    assert sc._alike("woman", "female") and sc._alike("male", "man") and sc._alike("female", "man") is False
    assert sc._alike(None, "man") is None and sc._alike("neutral", "man") is False


def test_the_estimate_says_not_known_instead_of_zero():
    sel = pp.ProviderPipeline(narration="heygen")
    e = se.estimate(sel, sc.Ask("youtube_short", seconds=30), rates={})
    n = next(x for x in e["lines"] if x["part"] == "narration")
    assert n["highest_microcredits"] is None and not e["complete"] and e["not_known"] == ["Narration"] and e["within_budget"] is None
    assert se.estimate(pp.ProviderPipeline(), sc.Ask("static_graphic"), rates={}, pictures=1)["highest_microcredits"] == 75_000


# ---- workflow steps --------------------------------------------------------------------------------------------------
def issues(d):
    return {i["code"] for i in D.validate(d)["issues"]}


def studio(**cfg):
    d = copy.deepcopy(D.template_definition("youtube_short_studio"))
    for n in d["nodes"]:
        n["config"] |= cfg.get(n["type"], {})
    return d


def test_every_studio_step_is_explained_and_every_template_is_valid():
    view = {n["type"]: n for n in D.catalog_view()}
    assert len(D.STUDIO) == 10 and set(D.STUDIO) <= set(view)
    for t in D.TEMPLATES:
        assert issues(D.template_definition(t)) == set(), t


def test_the_steps_become_the_lowest_level_of_the_preferences():
    d = studio(select_avatar={"mode": "manual", "avatar_id": "look-1"}, select_voice={"mode": "manual", "voice_id": "voice-1"},
               generate_presenter_video={"engine": "avatar_3"})
    s = D.studio_plan(D.Definition.model_validate(d))["preferences"]
    assert (s["mode"], s["avatar"], s["presenter_engine"]) == ("manual", "look-1", "avatar_3")
    assert s["voices"] == {"en": "voice-1"}
    assert "SELECTION_MODES_DIFFER" in issues(studio(select_avatar={"mode": "manual", "avatar_id": "look-1"}, select_voice={"mode": "automatic"}))


@pytest.mark.parametrize("name", ["girl", "Girl", "A realistic selfie of a girl in", "Low-quality selfie of a girl nex", "Girl with a book",
                                  "a young girl", "Little boy", "Boys", "16 year old avatar wearing red h", "9-year-old", "17 yo",
                                  "Aged 12", "Playground Star Kid 4", "Cheerful Lunchbox Kid 1", "TEEN", "Teenager in class",
                                  "Baby", "Toddler", "schoolgirl", "School boy", "The child"])
def test_a_label_of_a_minor_is_recognised_in_the_name_the_type_and_the_tags(name):
    assert minors.is_minor(name)
    assert minors.is_minor("Ana", name) and minors.is_minor("Ana", "studio_avatar", ["Business", name])


@pytest.mark.parametrize("name", ["Cowboy", "Cowboy at the bar", "Kidman Office", "Boyd Lee", "Childress", "Luna Student T-Shirt",
                                  "Teena", "Babette", "Baby Blue Suit", "Baby pink blazer", "18 year old", "25 year old man",
                                  "116 years", "Office 16", "Woman 30s", "Girlie Smith", "Avatar IV", "Photo 17", "Gym Girlfriend",
                                  "Schooling", "Kidderminster News", "", None])
def test_ordinary_names_are_not_hit_by_accident(name):
    assert not minors.is_minor(name) and not minors.is_minor("Ana", None, [name or ""])


def test_a_voice_is_not_judged_by_the_words_for_a_look():
    assert not minors.labelled({"kind": "voice", "name": "Girl"}) and minors.labelled({"name": "Kid", "avatar_type": "x"})
