"""Mission 44 (operator OP-11, beyond RC4, DB): a client's own provider settings inside what the Super Admin allows, and
the append-only link between a provider request, its execution and its asset (migration 0050). No provider is called."""

from __future__ import annotations

import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media import generation as gen
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m43_provider_selection import drop_selections, make, ok, preview

ADMIN, MINE = "/sandbox/v1/platform/provider-selections", "/sandbox/v1/provider-options"


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PROVIDER_PIPELINES", str(tmp_path_factory.mktemp("m44sel") / "absent.json"))
    w = S.world("m44sel")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    yield c, w
    mp.undo()
    drop_m44_rows(admin_engine)
    drop_selections(admin_engine)


def put(c, w, who, choice, version, **params):
    return c.put(MINE, headers=w.h(who), params=params, json={"choice": choice, "expected_version": version})


def test_a_client_chooses_only_among_the_options_it_was_given(env):
    c, w = env
    a, b = w.clients
    one, admin = f"{a}-one", f"{a}:admin1"
    empty = ok(c.get(MINE, headers=w.h(admin)), 200)
    assert empty["settings"] == [] and empty["version"] == 0
    r = put(c, w, admin, {"quality": "economy"}, 0)
    assert r.status_code == 403 and r.json()["error_code"] == "OPTION_NOT_ALLOWED"
    rule = ok(make(c, w, "Client A", {"narration": "elevenlabs", "client_may": {
        "quality": ["economy", "premium"], "presenter_engine": ["auto", "avatar_3"]}}, tenant_id=a))
    seen = {s["key"]: s for s in ok(c.get(MINE, headers=w.h(admin)), 200)["settings"]}
    assert set(seen) == {"quality", "presenter_engine"} and seen["quality"]["options"] == ["economy", "premium"]
    assert seen["quality"]["in_use"] == "premium" and seen["quality"]["chosen"] is None
    assert put(c, w, admin, {"quality": "standard"}, 0).json()["error_code"] == "OPTION_NOT_ALLOWED"
    done = ok(put(c, w, admin, {"quality": "economy"}, 0), 200)
    assert done["version"] == 1 and preview(c, w, a, one)["quality"] == "economy"
    assert put(c, w, admin, {"quality": "premium"}, 0).json()["error_code"] == "VERSION_CONFLICT"
    ok(put(c, w, admin, {"quality": "premium"}, 0, brand_id=one), 200)          # one brand of its own
    assert preview(c, w, a, one)["quality"] == "premium" and preview(c, w, a, f"{a}-two")["quality"] == "economy"
    # the other client: nothing seen, nothing changed
    assert preview(c, w, b, f"{b}-one")["quality"] == "premium"
    assert c.get(MINE, headers=w.h(f"{b}:admin1"), params={"tenant_id": a}).status_code == 403
    assert put(c, w, f"{b}:admin1", {"quality": "economy"}, 0, brand_id=one).status_code == 404
    # who may write: a human administrator of the client
    for who in (f"{a}:viewer", f"{one}:editor", f"{one}:viewer"):
        assert put(c, w, who, {"quality": "economy"}, 1).status_code == 403, who
    assert c.get(MINE, headers=w.h(f"{a}:viewer")).status_code == 200
    # an option that is taken away stops counting at once; the client's record is not touched
    ok(c.patch(f"{ADMIN}/{rule['rule_id']}", headers=w.h("padmin1"), json={
        "expected_version": 1, "reason": "fewer options", "selection": {"narration": "elevenlabs"}}), 200)
    assert preview(c, w, a, f"{a}-two")["quality"] == "premium"
    assert ok(c.get(MINE, headers=w.h(admin)), 200)["version"] == 1


def test_a_choice_that_does_not_fit_is_refused_and_never_breaks_a_brand(env, db):
    c, w = env
    b = w.clients[1]
    admin = f"{b}:admin1"
    rule = ok(make(c, w, "Lip sync", {"narration": "elevenlabs", "presenter_audio": "external_audio_lipsync",
                                      "client_may": {"narration": ["elevenlabs", "heygen"]}}, tenant_id=b))
    r = put(c, w, admin, {"narration": "heygen"}, 0)
    assert r.status_code == 422 and r.json()["error_code"] == "SELECTION_INCOHERENT"
    assert ok(c.get(MINE, headers=w.h(admin)), 200)["version"] == 0                # nothing was stored
    url, h = f"{ADMIN}/{rule['rule_id']}", w.h("padmin1")
    sel = {"narration": "elevenlabs", "client_may": {"narration": ["elevenlabs", "heygen"]}}
    ok(c.patch(url, headers=h, json={"expected_version": 1, "reason": "own voices", "selection": sel}), 200)
    ok(put(c, w, admin, {"narration": "heygen"}, 0), 200)
    assert preview(c, w, b, f"{b}-one")["narration"] == "heygen"
    ok(c.patch(url, headers=h, json={"expected_version": 2, "reason": "lip sync again", "selection": {
        **sel, "presenter_audio": "external_audio_lipsync"}}), 200)
    got, problem = pp.resolve_safe(f"{b}-one", tenant_id=b, db=db)                 # the old choice no longer fits
    assert problem is None and (got.narration, got.presenter_audio) == ("elevenlabs", "external_audio_lipsync")


def test_the_admin_page_gets_the_options_and_an_honest_capability_list(env):
    c, w = env
    out = ok(c.get(ADMIN, headers=w.h("padmin1")), 200)
    assert out["client_options"]["presenter_engine"] == ["auto", "avatar_6", "avatar_3"]
    assert {x["key"]: x["status"] for x in out["capabilities"]}["video_agent"] == "not_used"
    bad = make(c, w, "Unknown", {"client_may": {"budget": ["more"]}}, tenant_id=w.clients[0], brand_id=f"{w.clients[0]}-two")
    assert bad.status_code == 422


def test_a_request_is_linked_to_its_execution_and_asset_and_the_link_is_final(env, db, admin_engine):
    c, w = env
    a, b = w.clients
    one, sha, key = f"{a}-one", secrets.token_hex(32), f"media:image:{secrets.token_hex(20)}"
    it = gen.Item("art:hero", "artwork", None, True, "openai", "NOT_SENT", request_key=key,
                  route={"engine": "openai_image", "reasons": ["selected"], "passed_over": []})
    origin = {"execution_id": "run-m44-1", "brief_id": "bf-" + "0" * 16, "ordered_by": "opal"}
    gen.link(db, a, one, it, **origin)
    gen.link(db, a, one, it, **origin)  # the same order again adds nothing
    it.asset_sha256 = sha
    gen.link(db, a, one, it, **origin)
    by_run = ok(c.get("/sandbox/v1/media/generations/origins", headers=w.h(f"{one}:editor"),
                      params={"execution_id": "run-m44-1"}), 200)["items"]
    assert len(by_run) == 1 and by_run[0]["asset_sha256"] == sha and by_run[0]["route"]["engine"] == "openai_image"
    by_asset = ok(c.get("/sandbox/v1/media/generations/origins", headers=w.h(f"{one}:editor"),
                        params={"asset_sha256": sha}), 200)["items"]
    assert by_asset[0]["execution_id"] == "run-m44-1" and by_asset[0]["request_key"] == key
    for who in (f"{a}-two:editor", f"{b}-one:editor"):
        assert ok(c.get("/sandbox/v1/media/generations/origins", headers=w.h(who), params={"asset_sha256": sha}),
                  200)["items"] == []
    assert c.get("/sandbox/v1/media/generations/origins", headers=w.h(f"{one}:editor")).status_code == 422
    assert c.get("/sandbox/v1/media/generations/origins", headers=w.h(f"{one}:viewer"),
                 params={"asset_sha256": sha}).status_code == 403
    for sql in ("UPDATE provider_request_links SET execution_id='x'", "DELETE FROM provider_request_links",
                "TRUNCATE provider_request_links", "DELETE FROM client_provider_choices"):
        with pytest.raises(DBAPIError), admin_engine.begin() as conn:
            conn.execute(text(sql))
