"""Avatar & Voice Studio (operator-approved 2026-12-25, beyond RC4; migration 0055): catalogue, collections, favourites,
rights, preferences with their origin, automatic choice, override, estimate, reading switch and previews. No provider is
called: the reader gets a transport that answers from memory."""

from __future__ import annotations

import dataclasses
import json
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


def get(c, w, who, path, code=200, **q):
    return ok(c.get(URL + path, headers=w.h(who), params=q), code)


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
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE studio_rights SET expires_on = CURRENT_DATE - 1 WHERE right_id = CAST(:i AS uuid)"),
                     {"i": r["right_id"]})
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
    x = ask(c, w, who, f"{a}-one", "/estimate", seconds=30, preferences={"speech_model": "eleven_v3"})
    assert not x["complete"] and x["not_known"] == ["Narration"] and x["within_budget"] is None
    engines = {(i["part"], i["key"]): i for i in get(c, w, who, "/engines")["items"]}
    assert engines[("presenter", "avatar_6")]["price"]["status"] == "PUBLISHED"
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
    state = {"answer": lambda url: (500, b"")}
    net = Net(lambda url: state["answer"](url))
    root = tmp_path / "root"
    root.mkdir()
    environ = {"BN_ENV": "dev", "HEYGEN_API_KEY": "hk-test-value", "ELEVENLABS_API_KEY": "el-test-value",
               "BN_STUDIO_PREVIEW_CACHE": str(tmp_path / "cache")}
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
