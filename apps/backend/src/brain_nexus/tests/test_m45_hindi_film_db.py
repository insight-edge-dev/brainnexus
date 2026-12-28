"""Mission 45: a person asks for a Hindi Short on the page and gets a film that can be played, heard and read there.

request -> accepted -> script, voice, pictures, film -> stored files -> the addresses the players of the page read. Once as a
simulated piece and once as a paid one, whose providers are the stand-ins of ``m44_real``: no key, no provider, no money."""

from __future__ import annotations

import json

import pytest

from brain_nexus.agents.central_brain import wording
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.media.creative import render
from brain_nexus.media.creative.language import HI_MIN
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, fakes, inputs, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_language import HINDI
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture

pytestmark = pytest.mark.skipif(not render.available(), reason="Node.js with Playwright/Chromium is not installed")
ITEMS, REQUESTS = "/sandbox/v1/content/items", "/sandbox/v1/content/requests"


def hindi_words(x, db) -> None:
    editor = Principal(actor_id=f"maker-{x.tn}", roles=frozenset({"brand_editor"}), human=True,
                       scope=Scope(tenant_id=x.tn, brand_id=x.b, property_id=None))
    for title, content in HINDI:
        BrandMemory(db).add_knowledge(editor, x.b, kind="knowledge", title=title, content=content,
                                      source_ref="synthetic:m45-hindi-film", tags=["hindi"])


@pytest.mark.parametrize("paid,topic", [(False, "हर महीने की बचत"), (True, "लीवरेज क्या करता है")], ids=["simulated", "paid"])
def test_a_hindi_short_is_played_heard_and_read_where_it_was_asked_for(client, monkeypatch, db, settings, paid, topic):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, f"hi{int(paid)}")
    if paid:
        x.allow("openai", most=10_000_000)
        x.allow("elevenlabs", most=10_000_000)
    else:  # nothing is translated for a simulated piece: it says the approved Hindi words of the brand
        hindi_words(x, db)
    rid = x.call("reader", "POST", REQUESTS, {"brand_id": x.b, "topic": topic, "format": "shorts", "language": "hi"}, 201)["request_id"]
    body = {}
    if paid:
        offer = x.call("maker", "POST", f"{REQUESTS}/{rid}/offer", {})
        assert offer["missing"] == [], offer
        body = {"paid": {"confirm": True, "max_microcredits": offer["max_microcredits"], "code": x.codes["maker"]}}
    cid = x.call("maker", "POST", f"{REQUESTS}/{rid}/accept", body)["content_id"]
    if paid:
        x.work(cid.removeprefix("pr-"))
    run = x.get_run(cid.removeprefix("pr-"))
    why = [(s["key"], s["status"], s["reason"]) for s in run["stages"] if s["status"] not in ("PASS", "NOT_APPLICABLE")]
    it = x.call("reader", "GET", f"{ITEMS}/{cid}")
    assert it["status"] == "awaiting_approval" and run["language"] == "hi", why
    assert bool(x.fake.calls) is paid

    # every file the page has a player or a picture for is read where the page reads it, by the person who asked
    head = {"Authorization": x.http_head("reader")}
    files = {k: [a for a in it["assets"] if a["kind"] == k and a["previewable"]] for k in ("video", "audio", "image")}
    assert all(files.values()), [(a["kind"], a["role"], a["mime_type"], a["previewable"]) for a in it["assets"]]
    for kind in ("video", "audio"):
        for a in files[kind]:
            url = f"{ITEMS}/{cid}/media/{a['sha256']}/preview"
            whole = x.http.get(url, headers=head)
            assert whole.status_code == 200 and whole.headers["content-type"].split(";")[0] == a["mime_type"]
            part = x.http.get(url, headers={**head, "Range": "bytes=100-199"})  # a jump in the player
            assert part.status_code == 206 and part.content == whole.content[100:200]
            seen = inspect_bytes(whole.content)
            assert seen.kind == kind and (seen.duration_ms or 0) > 3000, (a["role"], seen)
            if kind == "video":
                assert {t.kind for t in seen.tracks} >= {"video", "audio"}, (a["role"], seen.tracks)
            if seen.audio_stats:
                assert seen.audio_stats["silence_ratio"] < 0.9, (a["role"], seen.audio_stats)

    # the captions of the player are the Hindi words that are said
    words = [a for a in it["assets"] if a["mime_type"] in ("text/vtt", "application/x-subrip")]
    assert words, [(a["role"], a["mime_type"]) for a in it["assets"]]
    for a in words:
        said = x.call("reader", "GET", f"{ITEMS}/{cid}/media/{a['sha256']}/text")["text"]
        lines = [s for s in said.splitlines() if s.strip() and "-->" not in s and not s.strip().isdigit() and not s.startswith(("WEBVTT", "Language", "Kind", "NOTE"))]
        assert lines and wording.share(" ".join(lines)) >= HI_MIN, said[:600]
    assert wording.share(it["script"]["text"]) >= 0.3, it["script"]["text"]
    if paid:  # the voice was asked for Hindi words
        spoken = [json.loads(body)["text"] for _, url, body in x.fake.http if "/v1/text-to-speech/" in url]
        assert spoken and all(wording.share(s) >= HI_MIN for s in spoken), spoken


@pytest.mark.parametrize("fmt", ["static", "carousel"])
def test_a_hindi_picture_post_is_seen_where_it_was_asked_for(client, monkeypatch, db, settings, fmt):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, f"hi{fmt[:2]}")
    hindi_words(x, db)
    rid = x.call("reader", "POST", REQUESTS, {"brand_id": x.b, "topic": "बचत का आसान तरीका", "format": fmt, "language": "hi"}, 201)["request_id"]
    cid = x.call("maker", "POST", f"{REQUESTS}/{rid}/accept", {})["content_id"]
    run = x.get_run(cid.removeprefix("pr-"))
    why = [(s["key"], s["status"], s["reason"]) for s in run["stages"] if s["status"] not in ("PASS", "NOT_APPLICABLE")]
    it = x.call("reader", "GET", f"{ITEMS}/{cid}")
    assert it["status"] == "awaiting_approval" and run["language"] == "hi" and not x.fake.calls, why
    pictures = [a for a in it["assets"] if a["kind"] == "image" and a["previewable"]]
    assert len(pictures) >= (3 if fmt == "carousel" else 1), [(a["role"], a["mime_type"]) for a in it["assets"]]
    for a in pictures:
        got = x.http.get(f"{ITEMS}/{cid}/media/{a['sha256']}/preview", headers={"Authorization": x.http_head("reader")})
        assert got.status_code == 200 and inspect_bytes(got.content).kind == "image", a["role"]
    # what a reader sees: the message under the post and the words on each picture; the notice of the brand stays English
    said, _, plan = it["script"]["text"].partition("\n---\n")
    shown = [" ".join(line.split(" | ")[:2]) for line in plan.splitlines() if line.startswith("[") and " | " in line]
    assert len(shown) >= (3 if fmt == "carousel" else 0), plan
    for words in (said.partition("_Educational")[0], *shown):
        assert wording.share(words) >= HI_MIN, it["script"]["text"]
