"""Avatar & Voice Studio (operator-approved 2026-12-25, beyond RC4; migration 0055): catalogue, collections, favourites,
rights, preferences with their origin, automatic choice, override, estimate, reading switch and previews. No provider is
called: the reader gets a transport that answers from memory."""

from __future__ import annotations

import dataclasses
import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse, TransportError
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import claim, operator_tenant
from brain_nexus.media import studio_catalogue as cat
from brain_nexus.media import studio_minors as minors
from brain_nexus.media.studio_choice import Ask, Studio
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m43_provider_selection import drop_selections, ok

URL = "/sandbox/v1/studio"
FACE = [("look-office", "Mira Office Front", "Woman", "portrait", ["heygen-avatar-6", "avatar_iii"], ["Business", "Suit"]),
        ("look-sofa", "Leo Sofa Side", "Man", "landscape", ["heygen-avatar-6"], ["Casual"]),
        ("look-gym", "Ana Gym", "Woman", "portrait", ["avatar_iii"], ["Fitness"])]


def look(pid, name, gender, orient, engines, tags, **kw):
    return {"id": pid, "name": name, "gender": gender, "preferred_orientation": orient, "supported_api_engines": engines,
            "tags": tags, "avatar_type": "studio_avatar", "group_id": pid.split("-")[0],
            "preview_image_url": f"https://files2.heygen.ai/{pid}.png?sig=SECRET-{pid}",
            "preview_video_url": f"https://files2.heygen.ai/{pid}.mp4?sig=SECRET-{pid}", **kw}


def voice(vid, name, lang, gender, use, **kw):
    return {"voice_id": vid, "name": name, "category": "premade", "labels": {"gender": gender, "accent": "neutral",
            "language": lang, "use_case": use}, "preview_url": f"https://storage.googleapis.com/eleven-public-prod/{vid}.mp3", **kw}


VOICES = [voice("voice-en-w", "Vera", "en", "female", "informative_educational"),
          voice("voice-en-m", "Otto", "en", "male", "conversational"), voice("voice-hi-w", "Tara", "hi", "female", "narration")]


def put_people(db):
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        now = datetime.now(timezone.utc)
        rows = [cat.avatar_row(look(*f)) for f in FACE] + [cat.voice_row(v) for v in VOICES] + [
            cat.avatar_row(look("look-own", "Owner Look", "Man", "portrait", ["heygen-avatar-6"], [], status="completed"))]
        cat.upsert(conn, [*rows, *cat.MOCK], source="provider", seen_at=now)


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    d = tmp_path_factory.mktemp("studio")
    for k in ("BN_PROVIDER_PIPELINES", "BN_HEYGEN_CATALOG", "BN_PROVIDER_ACCOUNTS", "BN_AVATAR_CONSENTS", "BN_VOICE_CONSENTS",
              "BN_PROVIDER_CONFIG"):
        mp.setenv(k, str(d / f"{k}.json"))
    for k in ("ELEVENLABS_VOICE_ID_EN", "ELEVENLABS_VOICE_ID_HI", "ELEVENLABS_MODEL_ID"):
        mp.delenv(k, raising=False)
    w = S.world("m44st")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    put_people(db)
    yield c, w
    mp.undo()
    drop_m44_rows(admin_engine)
    drop_selections(admin_engine)


def wire(v, at="$"):
    """The rule of the dashboards (``apps/frontend/src/lib/contract.ts``): snake_case keys, times in UTC milliseconds."""
    if isinstance(v, list):
        for i, x in enumerate(v):
            wire(x, f"{at}[{i}]")
    elif isinstance(v, dict):
        for k, x in v.items():
            assert re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", k), f"{at}.{k}"
            if k.endswith(("_at", "_until")) and x is not None:
                assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", str(x)), f"{at}.{k}: {x}"
            wire(x, f"{at}.{k}")
    return v


def get(c, w, who, path, code=200, **q):
    return wire(ok(c.get(URL + path, headers=w.h(who), params=q), code))


def collection(c, w, name, ids, clients):
    return ok(c.post(f"{URL}/collections", headers=w.h("padmin1"), json={"name": name, "clients": clients, "add": [
        {"provider_id": "elevenlabs" if i.startswith("voice") else "heygen", "kind": "voice" if i.startswith("voice") else "avatar",
         "person_id": i} for i in ids]}))


def pref(c, w, who, changes, code=200, version=None, client_may=None, **at):
    v = version if version is not None else get(c, w, who, "/preferences", **at)["version"]
    return ok(c.put(f"{URL}/preferences", headers=w.h(who), params=at, json={
        "changes": changes, "expected_version": v, "reason": "a test", **({"client_may": client_may} if client_may else {})}), code)


def setting(out, key):
    return next(s for s in out["settings"] if s["key"] == key)


def test_the_catalogue_is_paged_searched_and_filtered_by_what_the_provider_says(env):
    c, w = env
    who = f"{w.clients[0]}:viewer"
    first = get(c, w, who, "/people", kind="avatar", limit=2)
    assert first["total"] >= 3 and len(first["items"]) == 2 and first["tenant_id"] == w.clients[0]
    assert "SECRET" not in json.dumps(first) and "heygen.ai" not in json.dumps(first)
    hit = get(c, w, who, "/people", kind="avatar", style="business", clothing="suit", background="office")["items"]
    assert [x["person_id"] for x in hit] == ["look-office"] and hit[0]["engines"] == ["avatar_6", "avatar_3"]
    assert hit[0]["previews"] == ["image", "video"] and not hit[0]["selectable"]
    assert hit[0]["blocked_by"][0]["code"] == "NOT_OFFERED_TO_THIS_CLIENT"
    assert {n["code"] for n in hit[0]["needed_for_real"]} == {"RIGHTS_NOT_RECORDED", "PLAN_NOT_READ"}
    assert [x["person_id"] for x in get(c, w, who, "/people", kind="avatar", q="sofa leo")["items"]] == ["look-sofa"]
    assert get(c, w, who, "/people", kind="avatar", q="100%_")["total"] == 0  # not a pattern
    assert {x["person_id"] for x in get(c, w, who, "/people", kind="avatar", engine="avatar_3")["items"]} >= {"look-gym"}
    assert {x["person_id"] for x in get(c, w, who, "/people", kind="voice", language="hi")["items"]} >= {"voice-hi-w"}
    f = get(c, w, who, "/people/filters", kind="avatar")["filters"]
    assert not any(k in f for k in ("ethnicity", "nationality", "origin")) and "business" in {x["value"] for x in f["style"]}
    assert c.get(f"{URL}/people", headers=w.h(who), params={"kind": "avatar", "tenant_id": w.clients[1]}).status_code == 403
    # an avatar of the account itself is not public: only the Super Admin sees it
    assert c.get(f"{URL}/people/heygen/avatar/look-own", headers=w.h(who)).status_code == 404
    assert get(c, w, "padmin1", "/people/heygen/avatar/look-own", tenant_id=w.clients[0])["own"] is True


def test_collections_open_people_to_their_clients_only(env):
    c, w = env
    a, b = w.clients
    col = collection(c, w, "Finance presenters", ["look-office", "look-sofa", "voice-en-w", "voice-hi-w"], [a])
    assert (col["avatars"], col["voices"], col["clients"]) == (2, 2, [a])
    mine = get(c, w, f"{a}:viewer", "/people", kind="avatar", only="selectable")["items"]
    assert {x["person_id"] for x in mine} == {"look-office", "look-sofa", "mock-avatar"} and all(x["selectable"] for x in mine)
    assert get(c, w, f"{b}:viewer", "/people", kind="avatar", only="selectable")["total"] == 1  # the simulated one
    assert [x["name"] for x in get(c, w, f"{a}:viewer", "/collections")["items"]] == ["Finance presenters"]
    assert get(c, w, f"{b}:viewer", "/collections")["items"] == []
    assert get(c, w, f"{b}:viewer", "/people", kind="avatar", only=col["collection_id"])["total"] == 0
    for who in (f"{a}:admin1", "pbot"):
        assert c.post(f"{URL}/collections", headers=w.h(who), json={"name": "Mine"}).status_code == 403
    path = f"{URL}/collections/{col['collection_id']}"
    assert c.patch(path, headers=w.h("padmin1"), json={"expected_version": 9}).json()["error_code"] == "VERSION_CONFLICT"
    bad = c.patch(path, headers=w.h("padmin1"), json={"expected_version": 1, "add": [
        {"provider_id": "heygen", "kind": "avatar", "person_id": "nobody"}]})
    assert bad.status_code == 422 and bad.json()["error_code"] == "PERSON_UNKNOWN"


def test_favourites_belong_to_one_client(env):
    c, w = env
    a, b = w.clients
    body = {"provider_id": "heygen", "kind": "avatar", "person_id": "look-gym", "favourite": True}
    ok(c.put(f"{URL}/favourites", headers=w.h(f"{a}-one:editor"), json=body), 200)
    assert [x["person_id"] for x in get(c, w, f"{a}:viewer", "/people", kind="avatar", only="favourites")["items"]] == ["look-gym"]
    assert get(c, w, f"{b}:viewer", "/people", kind="avatar", only="favourites")["total"] == 0
    assert c.put(f"{URL}/favourites", headers=w.h(f"{b}:admin1"), params={"tenant_id": a}, json=body).status_code == 403
    ok(c.put(f"{URL}/favourites", headers=w.h(f"{a}:admin1"), json={**body, "favourite": False}), 200)
    assert get(c, w, f"{a}:viewer", "/people", kind="avatar", only="favourites")["total"] == 0


def test_the_voice_list_and_the_preferences_agree_on_what_a_client_may_choose(env):
    """D-24: what the library calls selectable can be stored, and a setting with such a choice is open."""
    c, w = env
    a, b = w.clients
    admin = f"{a}:admin1"
    voices = get(c, w, "padmin1", "/people", kind="voice", tenant_id=a, limit=100)["items"]
    real = next(v["person_id"] for v in voices if v["provider_id"] == "elevenlabs")
    pref(c, w, "padmin1", {"voice_en": real}, tenant_id=a)
    try:
        mine = get(c, w, admin, "/people", kind="voice", limit=100)["items"]
        assert next(v for v in mine if v["person_id"] == real)["selectable"]
        for key in ("voice_en", "voice_hi"):
            assert setting(get(c, w, admin, "/preferences"), key)["may_change"], key
            for v in mine:
                out = pref(c, w, admin, {key: v["person_id"]}, 200 if v["selectable"] else 403)
                assert not v["selectable"] or setting(out, key)["value"] == v["person_id"]
            pref(c, w, admin, {key: None})
        assert not setting(get(c, w, f"{a}:viewer", "/preferences"), "voice_en")["may_change"]  # reading only
        other = next(v for v in get(c, w, f"{b}:admin1", "/people", kind="voice", limit=100)["items"] if v["person_id"] == real)
        pref(c, w, f"{b}:admin1", {"voice_en": real}, 200 if other["selectable"] else 403)
        if other["selectable"]:
            pref(c, w, f"{b}:admin1", {"voice_en": None})
    finally:
        pref(c, w, "padmin1", {"voice_en": None}, tenant_id=a)


def test_every_level_inherits_and_says_where_the_value_comes_from(env, db, monkeypatch):
    c, w = env
    a, b = w.clients
    one, admin = f"{a}-one", f"{a}:admin1"
    acc = f"acc-{uuid.uuid4().hex[:8]}"
    auto = str(uuid.uuid4())
    with db.scoped(a, one) as conn:
        conn.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, created_by)"
                          " VALUES (:i, :t, :b, 'youtube', :i, 'Channel', 'test')"), {"i": acc, "t": a, "b": one})
        conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status, created_by) VALUES"
                          " (CAST(:i AS uuid), :t, :b, 'Auto', 'youtube-short-studio', 'draft', 'test')"), {"i": auto, "t": a, "b": one})
    q = setting(get(c, w, "padmin1", "/preferences"), "quality")
    assert (q["value"], q["level"], q["set_by"], q["set_here"]) == ("premium", "built_in", "product", None)
    pref(c, w, "padmin1", {"quality": "economy", "mode": "automatic"}, client_may={"quality": ["economy", "standard", "premium"]})
    here = {"tenant_id": a}
    steps = [({}, "client", "standard"), ({"brand_id": one}, "brand", "premium"),
             ({"brand_id": one, "account_id": acc}, "channel", "economy"),
             ({"brand_id": one, "account_id": acc, "automation_id": auto}, "automation", "standard")]
    before = "economy"
    for at, level, value in steps:
        s = setting(get(c, w, admin, "/preferences", **at), "quality")
        assert s["value"] == before and s["set_here"] is None and s["may_change"], level
        out = pref(c, w, admin, {"quality": value}, **at)
        s = setting(out, "quality")
        assert (s["value"], s["level"], s["set_by"], s["inherited"]) == (value, level, "client", before) and out["level"] == level
        before = value
    # the Super Admin sees the same; the other client and the other brand have their own
    assert setting(get(c, w, "padmin1", "/preferences", **here, brand_id=one), "quality")["value"] == "premium"
    assert setting(get(c, w, admin, "/preferences", brand_id=f"{a}-two"), "quality")["value"] == "standard"
    assert setting(get(c, w, f"{b}:admin1", "/preferences"), "quality")["value"] == "economy"
    # back to the inherited value, level by level
    s = setting(pref(c, w, admin, {"quality": None}, brand_id=one), "quality")
    assert (s["value"], s["level"], s["set_here"]) == ("standard", "client", None)
    # the choice of one request comes last
    r = ok(c.post(f"{URL}/recommend", headers=w.h(admin), json={"brand_id": one, "content_format": "youtube_short", "preferences": {
        "quality": "premium"}}), 200)
    assert r["quality"] == "premium"
    # a closed setting and a foreign place are refused
    assert pref(c, w, admin, {"broll": "video_1"}, 403)["error_code"] == "OPTION_NOT_ALLOWED"
    assert c.get(f"{URL}/preferences", headers=w.h(f"{b}:admin1"), params={"brand_id": one}).status_code == 404
    assert c.get(f"{URL}/preferences", headers=w.h(f"{b}:admin1"), params={"brand_id": f"{b}-one", "account_id": acc}).status_code == 404
    assert c.put(f"{URL}/preferences", headers=w.h(f"{a}:viewer"), json={"changes": {}, "expected_version": 0}).status_code == 403
    assert pref(c, w, admin, {"quality": "economy"}, 409, version=77)["error_code"] == "VERSION_CONFLICT"
    # manual or automatic is a visible choice at every level, also for a client nobody opened anything to
    assert setting(pref(c, w, f"{b}:admin1", {"mode": "manual"}), "mode")["value"] == "manual"
    pref(c, w, f"{b}:admin1", {"mode": None})
    # the voices of .env are a start value and are shown as one
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "env-voice-1")
    s = setting(get(c, w, "padmin1", "/preferences"), "voice_en")
    assert (s["value"], s["level"], s["set_by"], s["fallback"]) == ("env-voice-1", "installation", ".env", True)
    pref(c, w, "padmin1", {"voice_en": "voice-en-w"}, tenant_id=a)
    s = setting(get(c, w, admin, "/preferences"), "voice_en")
    assert (s["value"], s["value_name"], s["level"], s["set_by"], s["fallback"]) == ("voice-en-w", "Vera", "client", "super_admin", False)
    pref(c, w, "padmin1", {"voice_en": None}, tenant_id=a)


def right(c, w, who, brands, pid="look-office", code=201, **kw):
    kind = "voice" if pid.startswith("voice") else "avatar"
    body = {"provider_id": "elevenlabs" if kind == "voice" else "heygen", "kind": kind, "person_id": pid, "display_name": "A look",
            "custom": False, "subject": "stock" if kind == "avatar" else "provider_library", "consent_ref": "licence file 7",
            "brands": brands, "uses": ["short_presenter"] if kind == "avatar" else ["short_narration", "narration"],
            "voice_ids": ["voice-en-w"] if kind == "avatar" else [], "languages": ["en"] if kind == "voice" else [],
            "expires_on": (date.today() + timedelta(days=30)).isoformat(), **kw}
    return ok(c.post(f"{URL}/rights", headers=w.h(who), json=body), code)


def test_a_right_needs_a_decision_and_ends_on_its_day(env, db, admin_engine):
    c, w = env
    a, b = w.clients
    one, admin = f"{a}-one", f"{a}:admin1"

    def state(pid="look-office", kind="avatar", prov="heygen"):
        return get(c, w, admin, f"/people/{prov}/{kind}/{pid}", brand_id=one)["rights"]["status"]

    r = right(c, w, admin, [one])
    assert r["status"] == "REQUESTED" and not r["in_force"] and state() == "REQUESTED"
    dec = f"{URL}/rights/{r['right_id']}/decision"
    yes = {"decision": "APPROVED", "note": "licence seen"}
    assert c.post(dec, headers=w.h(admin), json=yes).status_code == 403
    assert c.post(dec, headers=w.h("padmin1"), params={"tenant_id": b}, json=yes).status_code == 404
    done = ok(c.post(dec, headers=w.h("padmin1"), params={"tenant_id": a}, json=yes), 200)
    assert done["in_force"] and state() == "IN_FORCE"
    other = get(c, w, f"{a}-two:editor", "/people/heygen/avatar/look-office")
    assert other["rights"]["status"] == "NOT_COVERED"  # recorded for another brand
    assert get(c, w, f"{b}:admin1", "/rights")["items"] == []
    # the likeness of a person needs a second person, also when a Super Admin records it
    own = ok(c.post(f"{URL}/rights", headers=w.h("padmin1"), params={"tenant_id": a}, json={
        "provider_id": "heygen", "kind": "avatar", "person_id": "look-own", "display_name": "The owner", "custom": True,
        "subject": "self", "consent_ref": "signed form 1", "brands": [one], "uses": ["short_presenter"],
        "voice_ids": ["voice-en-m"], "expires_on": (date.today() + timedelta(days=30)).isoformat()}))
    path = f"{URL}/rights/{own['right_id']}/decision"
    assert c.post(path, headers=w.h("padmin1"), params={"tenant_id": a}, json=yes).json()["error_code"] == "SECOND_PERSON_REQUIRED"
    ok(c.post(path, headers=w.h("padmin2"), params={"tenant_id": a}, json=yes), 200)
    assert get(c, w, admin, "/people/heygen/avatar/look-own", brand_id=one)["selectable"]
    # facts never change, and the end of the right counts on its own
    with admin_engine.begin() as conn, pytest.raises(DBAPIError):
        conn.execute(text("SET LOCAL app.tenant_id = '" + a + "'"))
        conn.execute(text("UPDATE studio_rights SET expires_on = expires_on + 1 WHERE right_id = CAST(:i AS uuid)"),
                     {"i": r["right_id"]})
    pref(c, w, admin, {"avatar": "look-own"}, brand_id=one)
    pref(c, w, admin, {"avatar": None}, brand_id=one)
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE studio_rights SET expires_on = CURRENT_DATE - 1 WHERE right_id = ANY(CAST(:i AS uuid[]))"),
                     {"i": [r["right_id"], own["right_id"]]})
    # a right that ran out opens nobody any more: the list and the preferences agree (D-24)
    assert not get(c, w, admin, "/people/heygen/avatar/look-own", brand_id=one)["selectable"]
    pref(c, w, admin, {"avatar": "look-own"}, 403, brand_id=one)
    assert state() == "EXPIRED"
    assert "RIGHTS_EXPIRED" in {n["code"] for n in get(c, w, admin, "/people/heygen/avatar/look-office", brand_id=one)["needed_for_real"]}
    # the client withdraws it at once
    assert ok(c.post(path, headers=w.h(admin), json={"decision": "REVOKED", "note": "withdrawn"}), 200)["status"] == "REVOKED"
    assert c.get(f"{URL}/people/heygen/avatar/look-own", headers=w.h(admin)).status_code == 404


def ask(c, w, who, brand, path="/recommend", code=200, **kw):
    return ok(c.post(URL + path, headers=w.h(who), json={"brand_id": brand, "content_format": "youtube_short", **kw}), code)


def test_the_automatic_choice_gives_its_reasons_and_nobody_is_taken_silently(env):
    c, w = env
    a, b = w.clients
    who = f"{a}-one:editor"
    r = ask(c, w, who, f"{a}-one", category="finance education")
    assert (r["mode"], r["status"], r["simulated"]) == ("automatic", "CHOSEN", True)
    assert r["avatar"]["person_id"] == "look-office" and any("fits money and business" in x for x in r["avatar"]["reasons"])
    assert r["voice"]["person_id"] == "voice-en-w" and any("lists it for en" in x for x in r["voice"]["reasons"])
    assert any("same label of their providers" in x for x in r["avatar"]["reasons"])  # HeyGen: woman; ElevenLabs: female
    assert r["notes"] == [] and r["narration"] == "elevenlabs"  # nobody set a narrator: the voice brings its provider
    pref(c, w, "padmin1", {"narration": "openai"}, tenant_id=a)
    x = ask(c, w, who, f"{a}-one", category="finance education")
    assert (x["narration"], x["voice"], x["status"]) == ("openai", None, "CHOSEN") and "OpenAI narrates" in " ".join(x["notes"])
    pref(c, w, "padmin1", {"narration": None}, tenant_id=a)
    assert r["engine"]["engine"] in ("avatar_6", "avatar_3") and r["needed_for_real"]
    assert {x["person_id"] for x in r["passed_over"]} == {"voice-hi-w"}  # not for English
    assert ask(c, w, who, f"{a}-one", language="hi")["voice"]["person_id"] == "voice-hi-w"
    # real generation: what lacks a right or a plan is passed over by name, nobody is invented
    real = ask(c, w, who, f"{a}-one", simulated=False)
    assert real["status"] == "PROPOSED" and real["avatar"] is None and real["voice"] is None and real["candidates"]["avatar"]
    assert any("Needed for real generation" in x["reason"] for x in real["passed_over"])
    assert real["narration"] == "openai" and any("OpenAI's voice narrates" in n for n in real["notes"])
    # a client without a collection: the simulated stand-in, said as such, and no other client's people
    other = ask(c, w, f"{b}-one:editor", f"{b}-one")
    assert other["status"] == "CHOSEN" and other["avatar"]["provider_id"] == "mock" and other["candidates"] == {"voice": [], "avatar": []}
    # manual: exactly the named one, else proposals
    m = ask(c, w, who, f"{a}-one", preferences={"mode": "manual"})
    assert m["status"] == "PROPOSED" and m["avatar"] is None and len(m["candidates"]["avatar"]) == 2
    m = ask(c, w, who, f"{a}-one", preferences={"mode": "manual", "avatar": "look-sofa", "voice_en": "voice-en-w"})
    assert (m["status"], m["avatar"]["person_id"], m["engine"]["engine"]) == ("CHOSEN", "look-sofa", "avatar_6")
    assert any("label the voice and the presenter differently" in n for n in m["notes"])  # man and female: said, and kept
    silent = ask(c, w, who, f"{a}-one", content_format="static_graphic")
    assert silent["avatar"] is None and silent["voice"] is None and silent["status"] == "CHOSEN"


def test_two_clients_with_the_same_collection_do_not_all_get_the_same_face(env, db, settings):
    c, w = env
    a, b = w.clients
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        cat.upsert(conn, [cat.avatar_row(look(f"same-{i}", f"Look {i}", "Woman", "portrait", ["heygen-avatar-6"], []))
                          for i in range(12)], source="provider", seen_at=datetime.now(timezone.utc))
    col = collection(c, w, "Twelve alike", [f"same-{i}" for i in range(12)], [a, b])
    got = {ask(c, w, f"{t}-{n}:editor", f"{t}-{n}", category="travel")["avatar"]["person_id"] for t in (a, b) for n in ("one", "two")}
    assert len(got) > 1
    ok(c.patch(f"{URL}/collections/{col['collection_id']}", headers=w.h("padmin1"), json={"expected_version": 1, "retire": True}), 200)


def test_a_choice_is_kept_and_a_person_can_replace_it_until_something_is_ordered(env, db, settings):
    c, w = env
    a, b = w.clients
    one, who = f"{a}-one", f"{a}-one:editor"
    s = ask(c, w, who, one, "/selections", 201, category="finance")
    assert s["status"] == "CHOSEN" and s["avatar_id"] == "look-office" and s["result"]["candidates"]["avatar"]
    change = f"{URL}/selections/{s['selection_id']}/override"
    body = {"avatar_id": "look-sofa", "reason": "the client prefers this one"}
    for bad in (f"{b}-one:editor", f"{a}-two:editor"):
        assert c.post(change, headers=w.h(bad), json=body).status_code == 404
    assert c.post(change, headers=w.h(f"{a}-one:viewer"), json=body).status_code == 403
    assert c.post(change, headers=w.h(who), json={**body, "avatar_id": "look-gym"}).json()["error_code"] == "NOT_SELECTABLE"
    new = ok(c.post(change, headers=w.h(who), json=body))
    assert (new["status"], new["mode"], new["avatar_id"], new["presenter_engine"]) == ("OVERRIDDEN", "manual", "look-sofa", "avatar_6")
    assert new["voice_id"] == s["voice_id"] and new["supersedes"] == s["selection_id"] and new["made_by_human"]
    assert c.post(change, headers=w.h(who), json=body).status_code == 409  # replaced already
    assert get(c, w, who, "/selections")["total"] >= 2 and get(c, w, f"{b}:admin1", "/selections")["total"] == 0
    # the choice of a run is made once
    st, p, run = Studio(db, settings), w.p(who), str(uuid.uuid4())
    x = st.for_run(p, brand_id=one, execution_id=run, ask=Ask("shorts"), selection_id=new["selection_id"])
    assert x["avatar_id"] == "look-sofa" and x["ask"]["based_on"] == new["selection_id"]
    assert st.for_run(p, brand_id=one, execution_id=run, ask=Ask("shorts", language="hi"))["selection_id"] == x["selection_id"]
    assert {i["person_id"] for i in get(c, w, who, "/recent", kind="avatar")["items"]} == {"look-sofa"}
    assert get(c, w, f"{b}:admin1", "/recent", kind="avatar")["items"] == []
    with db.scoped(a, one) as conn:
        conn.execute(text("INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id,"
                          " brief_id, need_id, role, route, ordered_by) VALUES (:t, :b, 'media:speech:x', 'ORDERED', 'elevenlabs', :e,"
                          " 'bf-0', 'narration', 'narration', '{}', 'test')"), {"t": a, "b": one, "e": run})
    late = c.post(f"{URL}/selections/{x['selection_id']}/override", headers=w.h(who), json=body)
    assert late.status_code == 409 and late.json()["error_code"] == "ALREADY_ORDERED"


def test_only_real_approved_published_results_count(env, db):
    from brain_nexus.media.studio_choice import results_so_far

    _c, w = env
    with db.scoped(w.clients[0], f"{w.clients[0]}-one") as conn:
        assert results_so_far(conn, w.clients[0], f"{w.clients[0]}-one") == {}  # simulated choices are no evidence


def test_the_estimate_names_the_source_of_every_price(env):
    c, w = env
    a = w.clients[0]
    who = f"{a}-one:editor"
    pref(c, w, "padmin1", {"narration": "elevenlabs"}, tenant_id=a)
    e = ask(c, w, who, f"{a}-one", "/estimate", seconds=30, characters=400, pictures=3, max_microcredits=100)
    line = {x["part"]: x for x in e["lines"]}
    assert line["narration"]["highest_microcredits"] == 400 * 80 and line["narration"]["price"]["status"] == "PUBLISHED"
    assert line["presenter"]["expected_microcredits"] < line["presenter"]["highest_microcredits"]
    assert all(x["price"]["source"] for x in e["lines"]) and e["complete"] and e["within_budget"] is False
    assert e["highest_microcredits"] == sum(x["highest_microcredits"] for x in e["lines"]) and e["simulated_microcredits"] == 0
    assert "Presenter video" in e["not_confirmed"] and line["presenter"]["price"]["status"] == "STARTING_PRICE"
    x = ask(c, w, who, f"{a}-one", "/estimate", seconds=30, characters=400, preferences={"speech_model": "eleven_flash_v2_5"})
    assert {i["part"]: i for i in x["lines"]}["narration"]["highest_microcredits"] == 400 * 40 and x["credits"]["highest"] == 200
    assert x["credits"]["enough"] is None and x["credits"]["left"] is None  # nobody read the balance; a client sees no balance
    x = ask(c, w, who, f"{a}-one", "/estimate", seconds=30, preferences={"narration": "heygen"})
    assert not x["complete"] and x["not_known"] == ["Narration"] and x["within_budget"] is None
    engines = {(i["part"], i["key"]): i for i in get(c, w, who, "/engines")["items"]}
    assert engines[("presenter", "avatar_6")]["price"]["status"] == "STARTING_PRICE"
    assert engines[("narration", "heygen")]["price"]["status"] == "NOT_KNOWN"
    assert engines[("motion", "own")]["price"]["status"] == "NO_REQUEST" and engines[("motion", "own")]["needed_for_real"] == []
    pref(c, w, "padmin1", {"narration": None}, tenant_id=a)


TABLES = {"studio_favourites": "added_by", "studio_rights": "requested_by", "studio_selections": "made_by"}


def test_the_database_itself_keeps_clients_apart(env, db):
    _c, w = env
    a, b = w.clients
    with db.scoped(a) as conn:
        conn.execute(text("INSERT INTO studio_favourites (tenant_id, provider_id, kind, person_id, added_by) VALUES (:t, 'heygen',"
                          " 'avatar', 'look-gym', 'x') ON CONFLICT DO NOTHING"), {"t": a})
        for t in TABLES:
            assert conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() > 0, t
    with db.scoped(b) as conn:
        for t in TABLES:
            assert conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0, t
        for t in ("provider_catalogue_switch", "provider_people_syncs"):
            assert conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0, t
    refused = [
        (b, "INSERT INTO studio_favourites (tenant_id, provider_id, kind, person_id, added_by) VALUES (:a, 'heygen', 'avatar', 'x', 'x')"),
        (b, "INSERT INTO studio_collection_clients (collection_id, tenant_id, assigned_by) SELECT collection_id, :b, 'x' FROM"
            " studio_collections UNION ALL SELECT gen_random_uuid(), :b, 'x'"),
        (a, "INSERT INTO studio_collections (collection_id, tenant_id, name, updated_by) VALUES (gen_random_uuid(), :a, 'mine', 'x')"),
        (a, "INSERT INTO provider_people (tenant_id, provider_id, kind, person_id, source, last_seen_at) VALUES (:a, 'heygen',"
            " 'avatar', 'forged', 'file', now())"),
        (a, "INSERT INTO provider_catalogue_switch (tenant_id, enabled, reason, changed_by) VALUES (:a, true, 'please', 'x')"),
        (a, "INSERT INTO studio_rights (right_id, tenant_id, provider_id, kind, person_id, display_name, custom, subject, consent_ref,"
            " brands, uses, voice_ids, expires_on, status, requested_by, decided_by) VALUES (gen_random_uuid(), :a, 'heygen', 'avatar',"
            " 'x', 'x', false, 'stock', 'none', ARRAY['x'], ARRAY['short_presenter'], ARRAY['v'], CURRENT_DATE + 9, 'APPROVED', 'x', 'y')")]
    for who, sql in refused:
        with pytest.raises(DBAPIError), db.scoped(who) as conn:
            conn.execute(text(sql), {"a": a, "b": b})
    with db.scoped(a) as conn:  # a client cannot change the shared catalogue
        assert conn.execute(text("UPDATE provider_people SET available = false")).rowcount == 0


# ---- reading the provider ------------------------------------------------------------------------------------------------
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class Net:
    """Answers from memory and keeps every request."""

    def __init__(self, answers):
        self.answers, self.sent = answers, []

    def request(self, method, url, *, headers, body, **_kw):
        self.sent.append((method, url, headers, body))
        got = self.answers(url)
        if isinstance(got, Exception):
            raise got
        status, data = got
        return HttpResponse(status=status, headers={}, body=data if isinstance(data, bytes) else json.dumps(data).encode())


@pytest.fixture
def reading(env, db, settings, tmp_path, monkeypatch):
    from brain_nexus.sandbox.studio_router import build_studio_router

    c, w = env
    monkeypatch.setattr(cat.cc, "PAUSE_S", (0.0, 0.0, 0.0))
    monkeypatch.setattr(cat.cc, "MIN_GAP_S", 0.0)
    state = {"answer": lambda url: (500, b"")}
    net = Net(lambda url: state["answer"](url))
    root = tmp_path / "root"
    root.mkdir()
    environ = {"BN_ENV": "dev", "HEYGEN_API_KEY": "hk-test-value", "ELEVENLABS_API_KEY": "el-test-value",
               "BN_STUDIO_PREVIEW_CACHE": str(tmp_path / "cache"),
               # never the reading a person has stored on this computer
               "BN_PROVIDER_ACCOUNTS": str(tmp_path / "accounts.json"), "BN_HEYGEN_CATALOG": str(tmp_path / "looks.json")}
    r = cat.Reader(db, dataclasses.replace(settings, env="dev") if dataclasses.is_dataclass(settings) else settings.model_copy(
        update={"env": "dev"}), environ=environ, transport=net)
    app = FastAPI()
    from brain_nexus.sandbox.service import SandboxError
    from fastapi.responses import JSONResponse

    @app.exception_handler(SandboxError)
    async def _err(_r, e):
        return JSONResponse({"error_code": e.error_code, "message": e.message}, status_code=e.status)

    app.include_router(build_studio_router(c.app.state.sandbox, reader=r))
    yield TestClient(app), w, net, state, r


def switch(c, w, on, code=200):
    return ok(c.put(f"{URL}/catalogue/switch", headers=w.h("padmin1"), json={"on": on, "reason": "a test"}), code)


def test_reading_is_off_until_a_super_admin_switches_it_on_and_never_in_staging(reading, env):
    c, w, net, _state, _r = reading
    img = f"{URL}/people/heygen/avatar/look-office/preview/image"
    assert c.get(img, headers=w.h(f"{w.clients[0]}:viewer")).json()["error_code"] == "READING_IS_OFF"
    assert c.post(f"{URL}/catalogue/sync", headers=w.h("padmin1"), json={"provider_id": "heygen"}).status_code == 409
    for who in (f"{w.clients[0]}:admin1", "pbot"):
        assert c.put(f"{URL}/catalogue/switch", headers=w.h(who), json={"on": True, "reason": "a test"}).status_code == 403
        assert c.get(f"{URL}/catalogue", headers=w.h(who)).status_code == 403
    assert net.sent == []
    # the ordinary application runs with BN_ENV=test here: like staging it cannot be switched on
    r = env[0].put(f"{URL}/catalogue/switch", headers=w.h("padmin1"), json={"on": True, "reason": "a test"})
    assert r.status_code == 409 and r.json()["error_code"] == "NOT_AVAILABLE_HERE"


def test_previews_come_through_our_own_route_and_abuse_is_refused(reading, db):
    c, w, net, state, r = reading
    who = w.h(f"{w.clients[0]}:viewer")
    img = f"{URL}/people/heygen/avatar/look-office/preview/image"
    switch(c, w, True)
    for answer, code in (((302, b""), "PREVIEW_NOT_REACHED"), ((200, b"<html>hello</html>"), "PREVIEW_WRONG_TYPE"),
                         ((200, PNG + b"0" * (10 * 1024 * 1024)), "PREVIEW_TOO_LARGE"),
                         (TransportError("read", "response exceeds the size bound"), "PREVIEW_TOO_LARGE")):
        state["answer"] = lambda url, a=answer: a
        got = c.get(img, headers=who)
        assert (got.status_code, got.json()["error_code"]) == (502, code)
    state["answer"] = lambda url: (200, PNG)
    n = len(net.sent)
    got = c.get(img, headers=who)
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    method, url, headers, body = net.sent[n]
    assert (method, body) == ("GET", None) and "hk-test-value" not in json.dumps(headers)  # the file host gets no key
    part = c.get(img, headers={**who, "Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == PNG[:4] and len(net.sent) == n + 1  # from our own cache
    assert got.headers["x-preview-source"] == "provider" and "x-preview-stored-at" not in got.headers
    assert part.headers["x-preview-source"] == "stored" and part.headers["x-preview-stored-at"]
    assert c.get(f"{URL}/people/heygen/avatar/look-office/preview/audio", headers=who).status_code == 404
    # an address on another host is never opened, whatever the record says
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        conn.execute(text("UPDATE provider_people SET preview_image_url='https://evil.example/x.png' WHERE person_id='look-sofa'"))
    n = len(net.sent)
    assert c.get(img.replace("office", "sofa"), headers=who).json()["error_code"] == "PREVIEW_HOST_REFUSED" and len(net.sent) == n
    # an address that ran out is read again for this one look, then loaded
    fresh = look(*FACE[2])
    fresh["preview_image_url"] = "https://files2.heygen.ai/new.png"
    state["answer"] = lambda url: (403, b"") if "SECRET" in url else (200, {"data": fresh}) if "/v3/" in url else (200, PNG)
    assert c.get(img.replace("office", "gym"), headers=who).content == PNG
    assert [u for _m, u, _h, _b in net.sent[-3:]] == ["https://files2.heygen.ai/look-gym.png?sig=SECRET-look-gym",
                                                      "https://api.heygen.com/v3/avatars/looks/look-gym", "https://files2.heygen.ai/new.png"]
    # seen files stay available while reading is off; new ones do not
    switch(c, w, False)
    assert c.get(img, headers=who).status_code == 200
    assert c.get(img.replace("/image", "/video"), headers=who).json()["error_code"] == "READING_IS_OFF"


def test_a_reading_updates_the_list_and_marks_what_is_gone(reading, db):
    c, w, net, state, r = reading
    switch(c, w, True)
    keep = [look(*f) for f in FACE]
    keep[0]["name"] = "Mira Office Front v2"
    state["answer"] = lambda url: (200, {"data": keep[:2], "has_more": True, "next_token": "t2"}) if "token=" not in url else (
        200, {"data": keep[2:], "has_more": False, "next_token": None})
    out = r.sync(w.p("padmin1"), "heygen", wait=True)
    done = out["readings"][0]
    assert (done["status"], done["rows_read"], done["complete"]) == ("DONE", 3, True) and done["gone"] >= 12
    who = f"{w.clients[0]}:viewer"
    x = ok(c.get(f"{URL}/people/heygen/avatar/same-1", headers=w.h(who)), 200)
    assert not x["available"] and x["blocked_by"][0]["code"] == "NO_LONGER_AVAILABLE"
    assert ok(c.get(f"{URL}/people/heygen/avatar/look-office", headers=w.h(who)), 200)["name"] == "Mira Office Front v2"
    assert all(m == "GET" and b is None and u.startswith("https://api.heygen.com/v3/avatars/looks") for m, u, _h, b in net.sent)
    # half a list never marks anything as gone, and says why it ended
    state["answer"] = lambda url: (200, {"data": keep[:1], "has_more": True, "next_token": "t2"}) if "token=" not in url else (401, b"")
    done = r.sync(w.p("padmin1"), "heygen", wait=True)["readings"][0]
    assert (done["status"], done["error_code"], done["gone"]) == ("PARTIAL", "KEY_REJECTED", 0)
    switch(c, w, False)


def test_a_public_look_with_a_status_stays_open_to_clients(reading, db, tmp_path, monkeypatch):
    """HeyGen's public list carries a status too. It never makes a public look one of the account's own."""
    from brain_nexus.media import presenter_catalog as pc

    c, w, _net, state, r = reading
    rows = [look("pub-1", "Tara Desk Front", "female", "portrait", ["heygen-avatar-6"], [], status="completed")]
    items, _ = pc.keep_valid("avatars", [{"avatar_id": x["id"], **{k: v for k, v in x.items() if k in pc.AVATAR_FIELDS}} for x in rows])
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(tmp_path / "public.json"))
    monkeypatch.setitem(r.environ, "BN_HEYGEN_CATALOG", str(tmp_path / "public.json"))  # the reader has its own settings
    pc.write_cache("avatars", items, scope="public", complete=False)
    ok(c.post(f"{URL}/catalogue/import", headers=w.h("padmin1")), 200)
    who = w.h(f"{w.clients[0]}:viewer")
    assert ok(c.get(f"{URL}/people/heygen/avatar/pub-1", headers=who), 200)["own"] is False
    # reading the whole list later does not hide it; a look with a status that nobody called public stays with the Super Admin
    switch(c, w, True)
    private = look("mine-1", "Our own Presenter", "female", "portrait", ["heygen-avatar-6"], [], status="completed")
    state["answer"] = lambda url: (200, {"data": [*rows, private], "has_more": True, "next_token": "t2"}) if "token=" not in url else (401, b"")
    r.sync(w.p("padmin1"), "heygen", wait=True, from_start=True)
    switch(c, w, False)
    assert ok(c.get(f"{URL}/people/heygen/avatar/pub-1", headers=who), 200)["own"] is False
    assert c.get(f"{URL}/people/heygen/avatar/mine-1", headers=who).status_code == 404


def names(db, provider="heygen"):
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        return {r[0]: r[1] for r in conn.execute(text(
            "SELECT person_id, available FROM provider_people WHERE provider_id=:p"), {"p": provider})}


def test_an_outage_never_hides_anybody_and_the_reading_goes_on_from_its_page(reading, db):
    c, w, net, state, r = reading
    put_people(db)
    switch(c, w, True)
    before, rows = names(db), [look(*f) for f in FACE]
    page = lambda url: "t3" if "token=t3" in url else "t2" if "token=t2" in url else "t1"  # noqa: E731
    read = lambda **kw: r.sync(w.p("padmin1"), "heygen", wait=True, **kw)["readings"][0]  # noqa: E731
    # no answer on page 1: tried four times, nothing changed
    state["answer"] = lambda url: TransportError("connect", "connection timed out")
    n = len(net.sent)
    done = read(from_start=True)
    assert (done["status"], done["error_code"], done["rows_read"], done["gone"]) == ("FAILED", "PROVIDER_NOT_REACHED", 0, 0)
    assert len(net.sent) == n + 4 and names(db) == before
    # an empty answer with status 200 is no proof of anything
    state["answer"] = lambda url: (200, {"data": [], "has_more": False, "next_token": None})
    done = read()
    assert (done["status"], done["error_code"], done["complete"], done["gone"]) == ("FAILED", "EMPTY_LIST", False, 0)
    assert names(db) == before
    # "more", but no next page named: not the whole list
    state["answer"] = lambda url: (200, {"data": rows[:1], "has_more": True, "next_token": None})
    assert read()["error_code"] == "ANSWER_NOT_READABLE" and names(db) == before
    # no answer in the middle: what was read is stored, the next reading starts at that page and completes the list
    pages = {"t1": {"data": rows[:1], "has_more": True, "next_token": "t2"},
             "t2": {"data": rows[1:2], "has_more": True, "next_token": "t3"},
             "t3": {"data": rows[2:], "has_more": False, "next_token": None}}
    state["answer"] = lambda url: (200, pages["t1"]) if page(url) == "t1" else TransportError("connect", "timed out")
    done = read()
    assert (done["status"], done["error_code"], done["rows_read"], done["pages"], done["gone"]) == (
        "PARTIAL", "PROVIDER_NOT_REACHED", 1, 1, 0) and names(db) == before
    lists = next(x for x in r.status()["lists"] if x["provider_id"] == "heygen")
    assert lists["last_try"]["status"] == "PARTIAL" and lists["last_try"]["can_go_on"]
    # selections stay valid meanwhile, and a client's page says how old the list is
    people = get(*env_of(reading), f"{w.clients[0]}:viewer", "/people", kind="avatar", only="selectable")
    assert "look-office" in {x["person_id"] for x in people["items"]} and people["lists"][0]["provider_id"] == "heygen"
    state["answer"] = lambda url: (200, pages[page(url)])
    n = len(net.sent)
    done = read()
    assert (done["status"], done["complete"], done["rows_read"]) == ("DONE", True, 2) and "token=t2" in net.sent[n][1]
    after = names(db)
    assert all(after[f[0]] for f in FACE) and not after["look-own"]  # seen in either half: kept; in neither: marked
    # a page the provider no longer knows: from the first page again
    state["answer"] = lambda url: (200, pages["t1"]) if page(url) == "t1" else TransportError("read", "timed out")
    assert read(from_start=True)["status"] == "PARTIAL"
    asked = []

    def expired(url):
        asked.append(page(url))
        return (400, {"error": "x"}) if asked == ["t2"] else (200, pages[page(url)])

    state["answer"] = expired
    assert read()["status"] == "DONE" and asked == ["t2", "t1", "t2", "t3"]
    put_people(db)
    switch(c, w, False)


def env_of(reading):
    return reading[0], reading[1]


def test_a_list_that_suddenly_lacks_most_people_marks_nobody_as_gone(reading, db):
    c, w, _net, state, r = reading
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        cat.upsert(conn, [cat.avatar_row(look(f"many-{i}", f"Many {i}", "Man", "portrait", [], [])) for i in range(30)],
                   source="provider", seen_at=datetime.now(timezone.utc))
    before = names(db)
    switch(c, w, True)
    state["answer"] = lambda url: (200, {"data": [look(*f) for f in FACE], "has_more": False, "next_token": None})
    done = r.sync(w.p("padmin1"), "heygen", wait=True, from_start=True)["readings"][0]
    assert (done["status"], done["error_code"], done["complete"], done["gone"]) == ("PARTIAL", "LIST_MUCH_SHORTER", False, 0)
    assert names(db) == before
    switch(c, w, False)


MODELS = [{"model_id": "eleven_multilingual_v2", "name": "Multilingual v2", "can_do_text_to_speech": True,
           "languages": [{"language_id": "en"}, {"language_id": "hi"}], "maximum_text_length_per_request": 10_000,
           "model_rates": {"character_cost_multiplier": 1.0}},
          {"model_id": "eleven_flash_v2_5", "name": "Flash", "can_do_text_to_speech": True,
           "languages": [{"language_id": "en"}, {"language_id": "hi"}], "model_rates": {"character_cost_multiplier": 0.5}},
          {"model_id": "eleven_v3", "name": "v3", "can_do_text_to_speech": True, "requires_alpha_access": True,
           "languages": [{"language_id": "en"}], "model_rates": {}}]


def account(url, *, used=0, models=MODELS):
    if url.endswith("/v1/models"):
        return 200, models
    if url.endswith("/v1/user/subscription"):
        return 200, {"tier": "creator", "status": "active", "character_count": used, "character_limit": 131_000,
                     "next_character_count_reset_unix": 1_800_000_000, "xi_api_key": "never-stored"}
    return 200, {"voices": VOICES, "has_more": False}


def test_the_elevenlabs_reading_also_brings_models_and_credits(reading, db):
    c, w, net, state, r = reading
    who = f"{w.clients[0]}:viewer"
    doc = {m["model_id"]: m for m in get(c, w, who, "/speech-models")["items"]}
    assert doc["eleven_v4"]["usable"] and doc["eleven_v4"]["account"] == "NOT_READ" and not doc["eleven_v4_turbo"]["usable"]
    assert doc["eleven_v4_turbo"]["credits_per_character"] is None  # not known, not zero
    switch(c, w, True)
    state["answer"] = lambda url: account(url, used=1000)
    out = r.sync(w.p("padmin1"), "elevenlabs", wait=True)
    assert out["readings"][0]["status"] == "DONE" and out["readings"][0]["error_code"] is None
    assert (out["credits"]["allowed"], out["credits"]["used"], out["credits"]["left"]) == (131_000, 1000, 130_000)
    assert all(m == "GET" and b is None for m, _u, _h, b in net.sent)
    got = {m["model_id"]: m for m in get(c, w, who, "/speech-models")["items"]}
    assert got["eleven_multilingual_v2"]["account"] == "LISTED" and got["eleven_flash_v2_5"]["credits_from"] == "account"
    assert got["eleven_v4"]["account"] == "NOT_LISTED" and "does not contain" in got["eleven_v4"]["why_not"]
    assert got["eleven_v3"]["account"] == "NEEDS_ACCESS" and not got["eleven_v3"]["usable"]
    # without an answer for these two the voices still count, and the earlier models and credits stay
    state["answer"] = lambda url: account(url) if "/v2/voices" in url else (500, b"")
    done = r.sync(w.p("padmin1"), "elevenlabs", wait=True)
    assert (done["readings"][0]["status"], done["readings"][0]["error_code"]) == ("DONE", "CREDITS_NOT_READ")
    assert done["credits"]["allowed"] == 131_000
    state["answer"] = lambda url: account(url, models=[])
    r.sync(w.p("padmin1"), "elevenlabs", wait=True)
    assert get(c, w, who, "/speech-models")["items"][0]["usable"]
    switch(c, w, False)


def test_a_platform_administrator_reads_the_balance_and_a_failed_reading_keeps_the_earlier_one(reading, db):
    from brain_nexus.core.guardian.runway import Runway

    c, w, net, state, r = reading
    path, head = f"{URL}/catalogue/credits", w.h("padmin1")
    for who in (f"{w.clients[0]}:admin1", f"{w.clients[0]}:viewer"):
        assert c.post(path, headers=w.h(who)).status_code == 403
    off = c.post(path, headers=head)
    assert (off.status_code, off.json()["error_code"]) == (409, "READING_IS_OFF") and net.sent == []
    switch(c, w, True)
    state["answer"] = lambda url: account(url, used=2500)
    got = ok(c.post(path, headers=head), 200)["credits"]
    assert (got["allowed"], got["used"], got["left"]) == (131_000, 2500, 128_500)
    assert [(m, u.split("elevenlabs.io")[-1]) for m, u, _h, _b in net.sent] == [("GET", "/v1/user/subscription")]
    row = next(x for x in Runway(db, r.settings).read() if x["provider_id"] == "elevenlabs")
    assert (row["source"], row["balance"]) == ("provider", 128_500)
    for answer in ((500, b""), (200, {"tier": "creator"})):
        state["answer"] = lambda url, a=answer: a
        bad = c.post(path, headers=head)
        assert (bad.status_code, bad.json()["error_code"]) == (502, "BALANCE_NOT_READ")
        assert ok(c.get(f"{URL}/catalogue", headers=head), 200)["credits"]["read_at"] == got["read_at"]
    switch(c, w, False)
    assert c.post(path, headers=head).status_code == 409


def test_the_voice_library_is_for_looking_and_adding_is_a_persons_own_step(reading, db):
    c, w, net, state, _r = reading
    head = w.h("padmin1")
    shared = {"voice_id": "lib-1", "public_owner_id": "owner-1", "name": "Library Voice", "gender": "female", "language": "hi",
              "accent": "standard", "category": "professional", "description": "warm", "rate": 2.0, "notice_period": 90,
              "free_users_allowed": False, "is_added_by_user": False,
              "preview_url": "https://storage.googleapis.com/eleven-public-prod/lib-1.mp3"}
    for who in (f"{w.clients[0]}:admin1", f"{w.clients[0]}:viewer"):
        assert c.get(f"{URL}/library-voices", headers=w.h(who)).status_code == 403
    off = ok(c.get(f"{URL}/library-voices", headers=head), 200)
    assert (off["source"], off["items"], off["problem"]["code"]) == ("stored", [], "READING_IS_OFF") and net.sent == []
    switch(c, w, True)
    state["answer"] = lambda url: (200, {"voices": [shared], "has_more": True, "total_count": 9000})
    got = ok(c.get(f"{URL}/library-voices", headers=head, params={"q": "warm", "language": "hi", "category": "professional"}), 200)
    v = got["items"][0]
    assert (got["source"], got["total"], got["more"]) == ("provider", 9000, True) and "search=warm" in net.sent[-1][1]
    assert not v["selectable"] and v["can_be_added"] and [b["code"] for b in v["blocked_by"]] == ["NOT_IN_ACCOUNT", "OWN_RATE"]
    assert "owner-1" not in json.dumps(got) and "googleapis" not in json.dumps(got)
    sound = b"ID3" + b"0" * 64
    state["answer"] = lambda url: (200, sound)
    assert c.get(f"{URL}/library-voices/lib-1/preview", headers=head).content == sound
    # the provider does not answer: what was seen earlier, said so
    state["answer"] = lambda url: TransportError("connect", "timed out")
    old = ok(c.get(f"{URL}/library-voices", headers=head, params={"q": "library"}), 200)
    assert (old["source"], old["problem"]["code"], len(old["items"])) == ("stored", "PROVIDER_NOT_REACHED", 1)
    # adding: a person, the words, once
    path = f"{URL}/library-voices/lib-1/add"
    n = len(net.sent)
    assert c.post(path, headers=head, json={"name": "New", "confirm": "yes"}).json()["error_code"] == "CONFIRMATION_REQUIRED"
    words = {"name": "New", "confirm": "ADD THIS VOICE TO THE ACCOUNT"}
    assert c.post(path, headers=w.h(f"{w.clients[0]}:admin1"), json=words).status_code == 403 and len(net.sent) == n
    state["answer"] = lambda url: TransportError("read", "timed out")
    assert c.post(path, headers=head, json=words).json()["error_code"] == "RESULT_NOT_KNOWN" and len(net.sent) == n + 1  # not repeated
    state["answer"] = lambda url: (200, {"voice_id": "mine-1"}) if "/voices/add/" in url else (
        200, voice("mine-1", "New", "hi", "female", "narration"))
    out = ok(c.post(path, headers=head, json=words))
    assert out == {"voice_id": "mine-1", "in_voice_list": True} and net.sent[n + 1][:2] == (
        "POST", "https://api.elevenlabs.io/v1/voices/add/owner-1/lib-1")
    assert get(c, w, "padmin1", "/people/elevenlabs/voice/mine-1", tenant_id=w.clients[0])["name"] == "New"
    switch(c, w, False)
    assert c.post(path, headers=head, json=words).json()["error_code"] == "READING_IS_OFF"
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        events = conn.execute(text("SELECT event->'envelope'->>'event_type' FROM audit_log WHERE event->'envelope'->>'event_type'"
                                   " LIKE 'studio.voice_add%' ORDER BY seq")).scalars().all()
    assert events[-4:] == ["studio.voice_add_started", "studio.voice_add_failed", "studio.voice_add_started", "studio.voice_added"]


def test_the_speech_model_is_a_preference_automatic_or_named_with_reasons(env, db):
    c, w = env
    a = w.clients[0]
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        cat.store_models(conn, [M(k) for k in ("eleven_multilingual_v2", "eleven_v4", "eleven_flash_v2_5")], datetime.now(timezone.utc))
    ask = {"brand_id": f"{a}-one", "language": "en", "content_format": "youtube_short", "seconds": 30,
           "preferences": {"narration": "elevenlabs", "speech_model": "automatic", "quality": "premium"}}
    say = lambda **kw: ok(c.post(f"{URL}/recommend", headers=w.h(f"{a}:viewer"), json={  # noqa: E731
        **ask, **kw, "preferences": {**ask["preferences"], **kw.get("preferences", {})}}), 200)
    m = say()["model"]
    assert (m["model_id"], m["automatic"]) == ("eleven_v4", True) and "expressive" in " ".join(m["reasons"])
    assert say(seconds=600)["speech_model"] == "eleven_multilingual_v2"
    assert say(preferences={"quality": "economy"})["speech_model"] == "eleven_flash_v2_5"
    named = say(preferences={"speech_model": "eleven_v3"})["model"]  # not in the account's list: held, never replaced
    assert named["model_id"] == "eleven_v3" and "does not contain" in named["passed_over"][0]["reason"]
    got = ok(c.post(f"{URL}/estimate", headers=w.h("padmin1"), params={"tenant_id": a}, json={
        **ask, "characters": 1000, "preferences": {**ask["preferences"], "speech_model": "eleven_flash_v2_5"}}), 200)
    line = next(x for x in got["lines"] if x["part"] == "narration")
    assert line["highest_microcredits"] == 40_000 and got["credits"]["highest"] == 500
    assert "Presenter video" in got["not_confirmed"]


def M(model_id, **kw):
    from brain_nexus.connectors.adapters.elevenlabs_adapter import ModelInfo

    return ModelInfo(**{"model_id": model_id, "can_do_text_to_speech": True, "languages": ("en", "hi"), "name": model_id,
                        "maximum_text_length_per_request": None, "character_cost_multiplier": None, **kw})


def test_the_first_import_stores_editable_platform_preferences_once(env, db, admin_engine):
    c, w = env
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("DELETE FROM provider_selection_versions"))
        conn.execute(text("DELETE FROM provider_selection_rules"))
    assert c.post(f"{URL}/catalogue/import", headers=w.h(f"{w.clients[0]}:admin1")).status_code == 403
    ok(c.post(f"{URL}/catalogue/import", headers=w.h("padmin1")), 200)
    out = get(c, w, "padmin1", "/preferences")
    s = setting(out, "voice_en")
    assert (s["value"], s["level"], s["set_by"]) == ("hpp4J3VqNfWAUOO0d1Us", "platform", "super_admin")
    assert setting(out, "speech_model")["value"] == "eleven_multilingual_v2" and setting(out, "avatar")["value"] is None
    pref(c, w, "padmin1", {"voice_en": "voice-en-w"})
    ok(c.post(f"{URL}/catalogue/import", headers=w.h("padmin1")), 200)  # does not undo a person's change
    assert setting(get(c, w, "padmin1", "/preferences"), "voice_en")["value"] == "voice-en-w"


def test_a_look_the_provider_labels_as_a_minor_is_never_used(env, db, settings, admin_engine):
    from brain_nexus.tests.test_gateway_db import make_gw, no_reservation, req
    from brain_nexus.connectors.provider_types import Operation

    c, w = env
    a = w.clients[0]
    one, who, viewer = f"{a}-one", f"{a}-one:editor", f"{a}:viewer"
    young = [("min-girl", "A realistic selfie of a girl in", "Woman", []), ("min-age", "16 year old avatar", "Woman", []),
             ("min-tag", "Ana Suit", "Woman", ["Business", "Teen"])]
    fine = [("min-cow", "Cowboy Suit", "Man", ["Business"]), ("min-blue", "Baby Blue Suit", "Woman", ["Business"])]
    ids = {x[0] for x in young}
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        cat.upsert(conn, [cat.avatar_row(look(i, n, g, "portrait", ["heygen-avatar-6"], t)) for i, n, g, t in young + fine],
                   source="provider", seen_at=datetime.now(timezone.utc))
        # Python and PostgreSQL say the same about every word of the table
        for said in ("girl", "a boy", "Cowboy", "Boyd", "Baby Blue", "Baby", "17 yo", "18 year old", "9-year-old", "Kidman", "Kids"):
            row = {"n": said, "minor": minors.POSTGRES}
            sql = conn.execute(text(f"SELECT {minors.SQL} FROM (SELECT 'avatar' AS kind, CAST(:n AS text) AS name, 'x' AS"
                                    " person_type, ARRAY['Business']::text[] AS tags) t"), row).scalar_one()
            assert sql is minors.is_minor(said, "x", ["Business"]), said
    assert minors.among(db, ids | {"min-cow", "min-blue", "look-office", "nobody", None}) == ids
    # nobody can put one into a collection; one that is in an older collection stays blocked
    r = c.post(f"{URL}/collections", headers=w.h("padmin1"), json={"name": "Young", "clients": [a], "add": [
        {"provider_id": "heygen", "kind": "avatar", "person_id": "min-girl"}]})
    assert (r.status_code, r.json()["error_code"]) == (422, minors.CODE)
    col = collection(c, w, "Mixed", ["min-cow", "min-blue"], [a])
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        conn.execute(text("INSERT INTO studio_collection_items (collection_id, tenant_id, provider_id, kind, person_id, added_by)"
                          " SELECT :c, :o, 'heygen', 'avatar', unnest(CAST(:i AS text[])), 'test'"), {"c": col["collection_id"], "i": sorted(ids),
                                                                                          "o": operator_tenant()})
    # the client: not in the list, the counts, the detail or the previews
    assert not ids & {x["person_id"] for x in get(c, w, viewer, "/people", kind="avatar", limit=100)["items"]}
    assert "teen" not in {x["value"] for x in get(c, w, viewer, "/people/filters", kind="avatar")["filters"]["style"]}
    for i in ids:
        assert c.get(f"{URL}/people/heygen/avatar/{i}", headers=w.h(viewer)).status_code == 404
        assert c.get(f"{URL}/people/heygen/avatar/{i}/preview", headers=w.h(viewer)).status_code == 404
    # the Super Admin sees it, blocked, with the reason first
    x = get(c, w, "padmin1", "/people/heygen/avatar/min-girl", tenant_id=a)
    assert not x["selectable"] and x["blocked_by"][0]["code"] == minors.CODE
    assert "The provider labels this look as a minor; it cannot be used" in json.dumps(x["blocked_by"][0])
    assert ids <= {i["person_id"] for i in get(c, w, "padmin1", "/people", kind="avatar", limit=100, tenant_id=a)["items"]}
    # not proposed, not named in a run, not put in by hand, not a preference and not opened to a client
    m = ask(c, w, who, one, preferences={"mode": "manual", "avatar": "min-girl", "voice_en": "voice-en-w"})
    assert m["avatar"] is None and not ids & {x["person_id"] for x in m["candidates"]["avatar"]}
    s = ask(c, w, who, one, "/selections", 201, category="finance")
    r = c.post(f"{URL}/selections/{s['selection_id']}/override", headers=w.h(who), json={"avatar_id": "min-girl", "reason": "a try"})
    assert r.status_code in (404, 409, 422) and "min-girl" not in json.dumps(ask(c, w, who, one)["avatar"])
    v = get(c, w, "padmin1", "/preferences", tenant_id=a)["version"]
    for body in ({"changes": {"avatar": "min-age"}}, {"changes": {}, "client_may": {"avatar": ["look-office", "min-tag"]}}):
        r = c.put(f"{URL}/preferences", headers=w.h("padmin1"), params={"tenant_id": a}, json={
            **body, "expected_version": v, "reason": "a test"})
        assert (r.status_code, r.json()["error_code"]) == (422, minors.CODE), r.text
    # the last gate: an order that names one is refused before anything is reserved, whoever made it
    gw, _ = make_gw(db, settings)
    p = w.p(who)
    order = req(Operation.VIDEO, tenant=a, brand=one, options={"avatar_id": "min-girl", "voice_id": "mock-voice", "max_duration_s": 60})
    out = gw.execute(p, p.scope, order)
    assert out.reason == minors.CODE and gw.mock_adapter.calls == 0 and no_reservation(admin_engine, order.idempotency_key)
    ok(c.patch(f"{URL}/collections/{col['collection_id']}", headers=w.h("padmin1"), json={"expected_version": 1, "retire": True}), 200)


def test_every_option_the_page_offers_can_be_opened_to_the_clients_and_then_chosen(env):
    """D-23: 'How the presenter speaks' was offered in the list and refused on saving."""
    c, w = env
    a = w.clients[1]
    got = get(c, w, "padmin1", "/preferences", tenant_id=a)
    may = {s["key"]: s["options"] for s in got["settings"] if s.get("options") and s["key"] != "mode"}
    assert {"presenter_audio", "narration", "speech_model", "quality", "broll", "motion", "presenter_engine"} <= set(may)
    pref(c, w, "padmin1", {"narration": "elevenlabs", "presenter_audio": "external_audio_lipsync"}, client_may=may, tenant_id=a)
    out = pref(c, w, f"{a}:admin1", {"presenter_audio": "assembly"})
    assert setting(out, "presenter_audio")["value"] == "assembly"


def test_a_brand_says_how_its_words_are_spoken_and_the_plan_keeps_it(env, db):
    c, w = env
    a, other = w.clients[0], w.clients[1]
    at = {"brand_id": f"{a}-one"}
    put = lambda who, code=201, **body: ok(c.post(f"{URL}/pronunciations", headers=w.h(who), params=at if who != "padmin1" else {  # noqa: E731
        **at, "tenant_id": a}, json=body), code)
    first = put(f"{a}:admin1", written="SIP", spoken="S I P")
    assert first["may_change"] and [(x["written"], x["spoken"], x["language"]) for x in first["items"]] == [("SIP", "S I P", None)]
    again = put("padmin1", written="SIP", spoken="sip plan", language="en")
    assert len(again["items"]) == 2  # one for every language, one for English
    assert [x["spoken"] for x in put(f"{a}:admin1", written="sip", spoken="ess eye pee", language="en")["items"]] == ["S I P", "ess eye pee"]
    assert put(f"{a}:viewer", 403, written="NAV", spoken="N A V")
    assert put(f"{a}:admin1", 422, written="return", spoken="return of 12 percent")
    seen = get(c, w, f"{a}:viewer", "/pronunciations", **at)
    assert seen["may_change"] is False and len(seen["items"]) == 2
    get(c, w, f"{other}:admin1", "/pronunciations", 404, **at)
    ask = {"brand_id": f"{a}-one", "language": "en", "content_format": "youtube_short", "seconds": 30,
           "preferences": {"narration": "elevenlabs", "speech_model": "eleven_v4", "pace": "slower", "delivery": "steady"}}
    plan = ok(c.post(f"{URL}/recommend", headers=w.h(f"{a}:admin1"), json=ask), 200)
    assert plan["direction"]["pace"] == "slower" and any("no setting for the pace" in n for n in plan["notes"])
    assert {x["spoken"] for x in plan["direction"]["say"]} == {"S I P", "ess eye pee"}
    for x in seen["items"]:
        left = ok(c.post(f"{URL}/pronunciations/{x['pronunciation_id']}/end", headers=w.h(f"{a}:admin1"), params=at), 200)
    assert left["items"] == []
    ok(c.post(f"{URL}/pronunciations/{seen['items'][0]['pronunciation_id']}/end", headers=w.h(f"{a}:admin1"), params=at), 404)
    with db.scoped(a, f"{a}-one") as conn:  # ended, not deleted; and an entry is never rewritten
        assert conn.execute(text("SELECT count(*) FROM voice_pronunciations")).scalar() == 3
    for bad in ("UPDATE voice_pronunciations SET spoken='x'", "DELETE FROM voice_pronunciations"):
        with pytest.raises(DBAPIError), db.scoped(a, f"{a}-one") as conn:
            conn.execute(text(bad))
    with db.scoped(other, f"{other}-one") as conn:
        assert conn.execute(text("SELECT count(*) FROM voice_pronunciations")).scalar() == 0


def test_pace_and_delivery_inherit_like_every_other_setting(env):
    c, w = env
    a = w.clients[0]
    at = {"brand_id": f"{a}-one"}
    now = get(c, w, "padmin1", "/preferences", tenant_id=a, **at)
    assert (setting(now, "pace")["value"], setting(now, "delivery")["value"], setting(now, "pace")["level"]) == ("normal", "natural", "built_in")
    pref(c, w, f"{a}:admin1", {"pace": "slower"}, 403, **at)  # not open to the client yet
    out = pref(c, w, "padmin1", {"delivery": "steady"}, client_may={"pace": ["slower", "faster"]}, tenant_id=a, **at)
    assert setting(out, "delivery")["value"] == "steady"
    mine = pref(c, w, f"{a}:admin1", {"pace": "slower"}, **at)
    assert (setting(mine, "pace")["value"], setting(mine, "pace")["set_by"]) == ("slower", "client")
    assert setting(mine, "delivery")["may_change"] is False
    pref(c, w, f"{a}:admin1", {"pace": None}, **at)
    pref(c, w, "padmin1", {"delivery": None}, tenant_id=a, **at)


def test_a_restored_backup_never_brings_a_withdrawn_voice_or_avatar_back(env, db, settings, admin_engine, tmp_path, monkeypatch):
    """QA501-Q07-03: the narration is in the cache on the disk, the right to the voice was withdrawn, and a backup from before the
    withdrawal is put back. The step after a restore ends the right again, and the stored narration is not used. The gateway is
    ``None`` here: anything that would ask a provider fails the test."""
    import io
    import wave

    from brain_nexus.connectors.provider_types import Operation, ProviderRequest
    from brain_nexus.media import provider_assets as assets
    from brain_nexus.media import voice_tasks as vo
    from brain_nexus.media.provider_tasks import PreparedTask
    from brain_nexus.media.store import LocalAssetStore
    from brain_nexus.media.studio_library import in_force
    from brain_nexus.memory import revocation as rv

    monkeypatch.setenv(rv.LEDGER_ENV, str(tmp_path / "ledger" / "tombstones.jsonl"))
    c, w = env
    a, _b = w.clients
    one, admin = f"{a}-one", f"{a}:admin1"

    def decide(rid: str, decision: str, who: str) -> None:
        q = {"tenant_id": a} if who.startswith("padmin") else {}
        ok(c.post(f"{URL}/rights/{rid}/decision", headers=w.h(who), params=q, json={"decision": decision, "note": "a test"}), 200)

    rights = {pid: right(c, w, admin, [one], pid)["right_id"] for pid in ("voice-hi-w", "look-gym")}
    for rid in rights.values():
        decide(rid, "APPROVED", "padmin1")
    # a narration made with the voice while the right was in force
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(22050), f.writeframes(b"\x00\x01" * 22050)
    store, cache = LocalAssetStore(tmp_path / "store"), vo.VoiceCache(tmp_path / "cache")
    words = "Risk one percent."
    key = vo.billable_key(a, one, text=words, voice_id="voice-hi-w", model_id="m", settings={})
    req = ProviderRequest(idempotency_key=key, correlation_id="m45", tenant_id=a, brand_id=one, provider_id="elevenlabs", operation=Operation.SPEECH,
                          input_texts=(words,), max_output_units=len(words), options={"voice_id": "voice-hi-w", "language": "en"})
    ref = assets.ProviderRef(provider_id="elevenlabs", model_id="m", request_ref="req-1")
    rec = store.put(a, one, out.getvalue(), assets.provider_provenance(ref), label=assets.provider_label("speech", ref))
    cache.put(a, one, vo.cache_entry(key, sha256=rec.sha256, mime="audio/wav", duration_ms=1000, request=req, model_id="m", provider_request_ref="req-1", synthetic=False))
    task = PreparedTask(task_id="t1", status="PREPARED", reason="a test", request=req, spec_sha256=key.split(":")[-1])

    def used() -> tuple[bool, bool, str]:
        faces, voices = in_force(db, a, one)
        got = vo.run_narration(None, None, task, store=store, tenant_id=a, brand_id=one, cache=cache, consents=voices)
        return "look-gym" in faces, got["cached"], got["reason"].split(":")[0]

    assert used() == (True, True, "CACHE_REUSED")
    for rid in rights.values():
        decide(rid, "REVOKED", admin)
    assert used() == (False, False, "VOICE_CONSENT_MISSING")
    ledger = rv.TombstoneLedger.from_settings(settings)
    subjects = {f"right:{rid}" for rid in rights.values()}
    assert {e["subject_id"] for e in ledger.entries()} == subjects

    def restore_older_backup() -> None:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM revocation_tombstones WHERE subject_id = ANY(:s)"), {"s": sorted(subjects)})
            x.execute(text("UPDATE studio_rights SET status='APPROVED', decided_by='m44st-padmin1' WHERE right_id = ANY(CAST(:i AS uuid[]))"),
                      {"i": list(rights.values())})

    restore_older_backup()
    assert used() == (True, True, "CACHE_REUSED")  # the threat: the older state knows nothing of the withdrawal
    rep = rv.reconcile_after_restore(db, settings, ledger)
    assert rep.rights_rerevoked == 2 and used() == (False, False, "VOICE_CONSENT_MISSING")
    assert {r["status"] for r in get(c, w, admin, "/rights")["items"] if r["right_id"] in rights.values()} == {"REVOKED"}
    assert rv.reconcile_after_restore(db, settings, ledger).rights_rerevoked == 0  # a second run changes nothing
    # the tombstone is about that record: a new right, decided by a person, counts
    new = right(c, w, admin, [one], "voice-hi-w")["right_id"]
    decide(new, "APPROVED", "padmin1")
    assert used() == (False, True, "CACHE_REUSED")
    # consent withdrawn for the brand as such: neither a record nor a registry brings the voice back
    with db.scoped(a, one) as conn:
        rv.record(conn, tenant_id=a, brand_id=one, kind="presenter_consent", subject_id="voice-hi-w", content_sha256=None,
                  source_event="presenter.consent_revoked", reason="withdrawn", actor_id="m44st-editor")
    assert used() == (False, False, "VOICE_CONSENT_MISSING")
    with admin_engine.begin() as x:  # rows of this test only
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM revocation_tombstones WHERE brand_id = :b"), {"b": one})
        x.execute(text("DELETE FROM studio_rights WHERE right_id = ANY(CAST(:i AS uuid[]))"), {"i": [*rights.values(), new]})


def test_a_finished_piece_waits_when_the_right_to_its_voice_or_presenter_is_withdrawn(env, db, settings, admin_engine, tmp_path, monkeypatch):
    """QA501-Q07-03: the piece was made while the right was in force. After the withdrawal nobody approves or publishes it any more, also
    after a backup from before the withdrawal was put back. Pieces with other people go on, and so does one that another right covers."""
    from brain_nexus.memory import revocation as rv

    monkeypatch.setenv(rv.LEDGER_ENV, str(tmp_path / "ledger" / "tombstones.jsonl"))
    c, w = env
    a, _b = w.clients
    one, admin = f"{a}-one", f"{a}:admin1"

    def decide(rid: str, decision: str, who: str) -> None:
        q = {"tenant_id": a} if who.startswith("padmin") else {}
        ok(c.post(f"{URL}/rights/{rid}/decision", headers=w.h(who), params=q, json={"decision": decision, "note": "a test"}), 200)

    def allowed(pid: str) -> str:
        rid = right(c, w, admin, [one], pid)["right_id"]
        decide(rid, "APPROVED", "padmin1")
        return rid

    def finished(avatar: str, sound: str) -> str:
        eid, aid = uuid.uuid4(), uuid.uuid4()
        result = {"stages": [{"key": "creative_direction", "evidence": {"presenter_and_voice": {"avatar_id": avatar, "voice_id": sound}}}]}
        with admin_engine.begin() as x:
            x.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                           " temporal_workflow_id, spec_workflow_id, status, objective, result, approval_id) VALUES (:e, :t, :b, 'someone', 'corr-right', :k, :h,"
                           " :k, 'W06', 'AWAITING_APPROVAL', '{}', CAST(:r AS jsonb), :a)"),
                      {"e": eid, "t": a, "b": one, "k": f"right-{eid}", "h": "0" * 64, "r": json.dumps(result), "a": aid})
            x.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, approver_human,"
                           " risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, NULL, :s, :h, 'agent:A15', false, 'standard', 'L2', 'PENDING',"
                           " 'SANDBOX', true)"), {"a": aid, "t": a, "b": one, "s": f"brain:{eid}:draft", "h": "c" * 64})
        return str(aid)

    def why(aid: str) -> str | None:
        return rv.approval_block_db(db, a, one, aid)

    tara, gym, gym_again = allowed("voice-hi-w"), allowed("look-gym"), allowed("look-gym")
    spoken, shown, other = finished("look-sofa", "voice-hi-w"), finished("look-gym", "voice-en-w"), finished("look-sofa", "voice-en-w")
    try:
        assert [why(x) for x in (spoken, shown, other)] == [None] * 3
        decide(tara, "REVOKED", admin)
        assert [why(x) for x in (spoken, shown, other)] == ["DERIVED_FROM_REVOKED", None, None]
        decide(gym, "REVOKED", admin)
        assert why(shown) is None  # the second record still allows this presenter
        decide(gym_again, "REVOKED", admin)
        assert [why(x) for x in (spoken, shown, other)] == ["DERIVED_FROM_REVOKED", "DERIVED_FROM_REVOKED", None]
        with admin_engine.begin() as x:  # a backup from before the withdrawals
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM derived_artifact_holds WHERE brand_id = :b"), {"b": one})
            x.execute(text("DELETE FROM revocation_tombstones WHERE brand_id = :b"), {"b": one})
            x.execute(text("UPDATE studio_rights SET status='APPROVED', decided_by='m44st-padmin1' WHERE right_id = ANY(CAST(:i AS uuid[]))"),
                      {"i": [tara, gym, gym_again]})
        assert why(spoken) is None
        rv.reconcile_after_restore(db, settings, rv.TombstoneLedger.from_settings(settings))
        assert [why(x) for x in (spoken, shown, other)] == ["DERIVED_FROM_REVOKED", "DERIVED_FROM_REVOKED", None]
    finally:
        with admin_engine.begin() as x:  # rows of this test only
            x.execute(text("SET LOCAL session_replication_role = replica"))
            for t in ("derived_artifact_holds", "revocation_tombstones"):
                x.execute(text(f"DELETE FROM {t} WHERE brand_id = :b"), {"b": one})
            x.execute(text("DELETE FROM studio_rights WHERE right_id = ANY(CAST(:i AS uuid[]))"), {"i": [tara, gym, gym_again]})
            x.execute(text("DELETE FROM approvals WHERE approval_id = ANY(CAST(:i AS uuid[]))"), {"i": [spoken, shown, other]})
            x.execute(text("DELETE FROM brain_executions WHERE tenant_id = :t AND correlation_id = 'corr-right'"), {"t": a})


def test_a_stored_clip_or_narration_of_a_withdrawn_person_goes_into_no_new_piece(env, db, admin_engine, tmp_path, monkeypatch):
    """QA501-Q07-03: what was paid for while the right was in force is on the disk. After the withdrawal no production takes it, and it
    is not offered; a new right that a person approved lets it in again."""
    from brain_nexus.connectors.provider_types import Operation, ProviderRequest
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media import provider_assets as assets
    from brain_nexus.media import voice_tasks as vo
    from brain_nexus.media.creative import provider_media as pm
    from brain_nexus.media.store import LocalAssetStore
    from brain_nexus.tests.media_b6_fixtures import mp4_bytes, wav_bytes

    monkeypatch.setenv("BN_VOICE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(pm, "find_receipt", lambda *_a: {"receipt": "r-1", "model_id": "m"})  # the order itself is not the subject here
    c, w = env
    a, _b = w.clients
    one, admin, made = f"{a}-one", f"{a}:admin1", []

    def decide(rid: str, decision: str, who: str) -> None:
        q = {"tenant_id": a} if who.startswith("padmin") else {}
        ok(c.post(f"{URL}/rights/{rid}/decision", headers=w.h(who), params=q, json={"decision": decision, "note": "a test"}), 200)

    def allowed(pid: str) -> str:
        made.append(right(c, w, admin, [one], pid)["right_id"])
        decide(made[-1], "APPROVED", "padmin1")
        return made[-1]

    store = LocalAssetStore(tmp_path / "store")

    def stored(data: bytes, provider: str, kind: str) -> str:
        ref = assets.ProviderRef(provider_id=provider, model_id="m", request_ref=f"req-{kind}")
        return store.put(a, one, data, assets.provider_provenance(ref), label=assets.provider_label(kind, ref)).sha256

    speech = stored(wav_bytes(), "elevenlabs", "speech")
    clip = stored(mp4_bytes(1080, 1920, 10_000), "heygen", "video")
    key = vo.billable_key(a, one, text="Hello.", voice_id="voice-hi-w", model_id="m", settings={})
    req = ProviderRequest(idempotency_key=key, correlation_id="m46", tenant_id=a, brand_id=one, provider_id="elevenlabs", operation=Operation.SPEECH,
                          input_texts=("Hello.",), max_output_units=6, options={"voice_id": "voice-hi-w", "language": "en"})
    vo.VoiceCache().put(a, one, vo.cache_entry(key, sha256=speech, mime="audio/wav", duration_ms=1000, request=req, model_id="m",
                                              provider_request_ref="req-speech", synthetic=False))
    mj.register_outputs(db, store, a, one, [speech, clip], actor_id="m44st-admin1", actor_human=True)
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO video_jobs (job_id, tenant_id, brand_id, provider_id, idempotency_key, state, task_id, correlation_id, spec_sha256,"
                       " script_sha256, script_chars, avatar_id, voice_id, settings, bound_seconds, asset_sha256, synthetic, created_by) VALUES (:j, :t, :b,"
                       " 'heygen', :k, 'COMPLETED', 'task-1', 'm46', :h, :h, 6, 'look-gym', 'voice-en-w', '{}', 10, :s, false, 'someone')"),
                  {"j": uuid.uuid4(), "t": a, "b": one, "k": f"m46-{uuid.uuid4()}", "h": "0" * 64, "s": clip})

    def takes(role: str, sha: str) -> str:
        offered = sha in {i["asset_sha256"] for i in pm.available(db, store, a, one)}
        try:
            pm.authorize(db, store, a, one, [(role, "u01", sha)])
        except pm.ProviderMediaRefused as e:
            assert not offered
            return e.code
        assert offered
        return "taken"

    try:
        tara, gym = allowed("voice-hi-w"), allowed("look-gym")
        assert (takes("narration", speech), takes("presenter", clip)) == ("taken", "taken")
        decide(tara, "REVOKED", admin)
        assert (takes("narration", speech), takes("presenter", clip)) == ("CONSENT_WITHDRAWN", "taken")
        decide(gym, "REVOKED", admin)
        assert (takes("narration", speech), takes("presenter", clip)) == ("CONSENT_WITHDRAWN", "CONSENT_WITHDRAWN")
        allowed("look-gym")
        assert (takes("narration", speech), takes("presenter", clip)) == ("CONSENT_WITHDRAWN", "taken")
    finally:
        with admin_engine.begin() as x:  # rows of this test only
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM revocation_tombstones WHERE brand_id = :b"), {"b": one})
            x.execute(text("DELETE FROM studio_rights WHERE right_id = ANY(CAST(:i AS uuid[]))"), {"i": made})
            x.execute(text("DELETE FROM video_jobs WHERE brand_id = :b AND correlation_id = 'm46'"), {"b": one})
