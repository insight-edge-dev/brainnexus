"""Mission 45: how the installation is set up is read by the administrators of the platform alone. A client's people get none of
it from the server, whatever page they open: no account or project of a supplier, no name of a credential, no address, no
limit, no worker, no incident."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests import m41ld_support as S

V = "/sandbox/v1"
CLOSED = ("/youtube/readiness", "/youtube/quota", "/watchdog/state", "/media/workers")
PARTS = ("database", "temporal", "objectstore", "worker_heartbeat", "watchdog_last_seen")
# what a client may never find in an answer about readiness
NEVER = ("BN_", "GOOGLE_", "HEYGEN_API", "project_id", "redirect_uris", "gateway_url", "credentials", "127.0.0.1", "api_key")


@pytest.fixture(scope="module")
def env(db, settings):
    w = S.world("m45inst")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    return c, w


def people(w: S.World) -> dict[str, dict[str, str] | None]:
    a = w.clients[0]
    return {"administrator": w.h(f"{a}:admin1"), "approver": w.h(f"{a}:approver"), "editor": w.h(f"{a}-one:editor"),
            "viewer": w.h(f"{a}:viewer"), "viewer of a brand": w.h(f"{a}-one:viewer")}


@pytest.mark.parametrize("path", CLOSED)
def test_only_an_administrator_of_the_platform_reads_the_installation(env, path):
    c, w = env
    assert c.get(V + path, headers=w.h("padmin1")).status_code == 200
    nobody = c.get(V + path)
    assert (nobody.status_code, nobody.json()["error_code"]) == (401, "UNAUTHENTICATED")
    for who, h in people(w).items():
        r = c.get(V + path, headers=h)
        assert r.status_code == 403, (who, r.text)
        assert r.json()["error_code"] == ("FORBIDDEN" if "viewer" in who else "PLATFORM_ONLY"), who
        assert not [x for x in NEVER if x in r.text], (who, r.text)
    # a program with that role is not a person, and is refused as well
    assert c.get(V + path, headers=w.h("pbot")).status_code == 403


def test_whether_whatsapp_can_be_used_is_all_a_team_learns(env):
    c, w = env
    path = f"{V}/whatsapp/readiness"
    whole = c.get(path, headers=w.h("padmin1")).json()
    assert {"gateway_url", "credentials", "transport", "gateway_flag", "env"} <= set(whole)
    assert c.get(path).status_code == 401
    for who, h in people(w).items():
        r = c.get(path, headers=h)
        if "viewer" in who:
            assert r.status_code == 403, who
            continue
        assert set(r.json()) == {"status", "experimental_allowed", "default_path", "live_publishing_enabled"}, who
        assert not [x for x in NEVER if x in r.text], (who, r.text)


def test_the_state_of_the_application_names_its_parts_to_an_administrator_only(env):
    c, w = env
    path = f"{V}/system/health"
    whole = c.get(path, headers=w.h("padmin1")).json()
    assert whole["database"] == "ok" and all(isinstance(whole[k], str) for k in PARTS[:4])
    for who, h in {**people(w), "nobody": None, "a wrong token": {"Authorization": "Bearer nobody-has-this"}}.items():
        r = c.get(path, headers=h)
        assert r.status_code == 200, (who, r.text)
        got = r.json()
        assert {got[k] for k in PARTS} == {None} and got["status"] == whole["status"], who
        assert got["live_publishing"] is False and got["paid_usage"] is False


def test_the_presenter_panel_of_a_brand_names_no_setting_and_no_other_brands_presenter(env, monkeypatch):
    from datetime import date, timedelta
    from types import SimpleNamespace

    from brain_nexus.media.render import presenter_video as pv

    c, w = env
    a, b = w.clients
    until = date.today() + timedelta(days=30)
    monkeypatch.setattr(pv, "_consents", lambda: {x: SimpleNamespace(
        avatar_id=f"look-{x}", subject=f"Person of {x}", voice_ids=("voice",), allowed_uses=("presenter_segment",),
        expires_on=until, brands=(f"{x}-one",)) for x in (a, b)})
    path = f"{V}/creative/video/presenter/readiness"
    whole = c.get(path, headers=w.h("padmin1")).json()
    assert len(whole["consents"]) == 2
    for key in (f"{a}:admin1", f"{a}-one:editor"):
        r = c.get(path, headers=w.h(key), params={"brand_id": f"{a}-one"})
        assert r.status_code == 200, r.text
        assert [x["avatar_id"] for x in r.json()["consents"]] == [f"look-{a}"]
        assert r.json()["service_decision"] is None and b not in r.text
        assert "heygen" not in r.text.lower() and r.json()["providers"] == ["mock", "presenter"]
        assert not [x for x in NEVER if x in json.dumps(r.json()["blockers"])]
    assert c.get(path, params={"brand_id": f"{a}-one"}).status_code == 401


def test_a_client_never_reads_which_service_makes_the_presenter(env, monkeypatch, tmp_path):
    """The other answers behind the panel, with a list that was read from the service: its name, its links, its account."""
    from brain_nexus.media import presenter_catalog as pc

    c, w = env
    a = w.clients[0]
    one, base = {"brand_id": f"{a}-one"}, f"{V}/creative/video/presenter"
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(tmp_path / "list.json"))
    for state in ("UNAVAILABLE", "CACHED"):
        if state == "CACHED":
            monkeypatch.setattr(pc, "load_cache", lambda *_a, **_k: {
                "avatars": {"items": [{"avatar_id": "look-1", "name": "Look", "supported_api_engines": [],
                                       "preview_image_url": "https://files.heygen.ai/look-1.png"}], "fetched_at": None},
                "wallet": {"items": [{"billing_type": "wallet", "remaining_balance": 1.0}], "fetched_at": None}})
        for source in ("heygen", "presenter"):  # both words ask for the same list
            r = c.get(f"{base}/catalog", headers=w.h(f"{a}:admin1"), params={**one, "source": source})
            assert r.status_code == 200, r.text
            assert r.json()["state"] == state and r.json()["source"] == "presenter" and r.json()["wallet"] is None
            assert "heygen" not in r.text.lower() and "dev.sh" not in r.text
    assert r.json()["avatars"][0]["avatar_id"] == "look-1" and r.json()["avatars"][0]["preview_image_url"] is None
    r = c.get(f"{base}/catalog", headers=w.h(f"{a}:admin1"), params={**one, "source": "mock"})
    assert r.json()["state"] == "MOCK" and "heygen" not in r.text.lower()
    for word in ("presenter", "heygen"):
        r = c.post(f"{base}/estimate", headers={**w.h(f"{a}-one:editor"), "Idempotency-Key": f"estimate-{word}"},
                   json={**one, "provider_id": word, "script": "Bread is baked in the morning."})
        assert r.status_code == 200, r.text
        assert r.json()["provider_id"] == "presenter" and "heygen" not in r.text.lower()
        assert r.json()["synthetic"] is False and r.json()["per_video_microcredits"] is None  # really asked for the service, not the mock
    r = c.get(f"{base}/jobs", headers=w.h(f"{a}:admin1"), params=one)
    assert r.status_code == 200 and "heygen" not in r.text.lower()


def test_what_a_presenter_clip_may_cost_is_told_to_the_platform_only(env, monkeypatch, tmp_path):
    """Mission 46: the clips stand on a page of the client; the most the service may charge does not."""
    c, w = env
    a = w.clients[0]
    one, base = {"brand_id": f"{a}-one"}, f"{V}/creative/video/presenter"
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path))
    r = c.post(base, headers={**w.h(f"{a}-one:editor"), "Idempotency-Key": f"clip-{a}"}, json={**one, "submit": True, "workflow_id": "W08", "video": {
        "task_id": "m46-clip", "script": f"Bread is baked in the morning, says {a}.", "avatar_id": "mock-avatar", "voice_id": "mock-voice",
        "aspect_ratio": "16:9", "use": "long_form_intro"}})
    assert r.status_code == 200, r.text
    job = r.json()["job"]["job_id"]

    def cost(h, **q) -> list:
        whole, own = c.get(f"{base}/jobs", headers=h, params={**one, **q}), c.get(f"{base}/jobs/{job}", headers=h, params={**one, **q})
        assert (whole.status_code, own.status_code) == (200, 200), (whole.text, own.text)
        return [next(x for x in whole.json()["items"] if x["job_id"] == job)["cost_bound_microcredits"], own.json()["job"]["cost_bound_microcredits"]]

    authn = c.app.state.sandbox.authn
    known = authn.authenticate

    def signed_in(header: str | None):
        p = known(header)  # a person of a client has a browser session; a development token of an administrator is not a person
        return p if p.scope.tenant_id == "platform-operator" else replace(p, session_id="m46")

    monkeypatch.setattr(authn, "authenticate", signed_in)
    for who in (f"{a}:admin1", f"{a}:approver", f"{a}-one:editor"):
        assert cost(w.h(who)) == [None, None], who
    told = cost(w.h("padmin1"), tenant_id=a)
    assert told[0] == told[1] and told[0] > 0
    other = w.clients[1]
    assert c.get(f"{base}/jobs/{job}", headers=w.h(f"{other}:admin1"), params=one).status_code in (403, 404)


def test_the_words_for_a_client_change_no_other_text_and_nothing_for_the_platform():
    from types import SimpleNamespace

    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.sandbox.media_router import presenter_words

    said = {"provider_id": "heygen", "n": 3, "none": None, "own": "https://example.com/a", "link": "https://x.heygen.com/v",
            "list": ["HeyGen refused it", "a clip"]}
    client, team = (SimpleNamespace(scope=SimpleNamespace(tenant_id=t)) for t in ("client-a", operator_tenant()))
    assert presenter_words(team, said) == said
    assert presenter_words(client, said) == {"provider_id": "presenter", "n": 3, "none": None, "own": "https://example.com/a",
                                             "link": None, "list": ["presenter service refused it", "a clip"]}


def test_a_refusal_says_what_a_service_does_and_not_who_runs_it(env, monkeypatch):
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.core.service_names import refusal
    from brain_nexus.media import video_jobs as vjobs

    c, w = env
    a = w.clients[0]
    said, more = "HeyGen refused the clip: BN_HEYGEN_CATALOG is not set", {"codes": ["CLOUDINARY_NOT_AUTHORIZED"], "errors": ["an ElevenLabs voice", "OpenAI is away"]}

    def refuse(*_a, **_k):
        raise vjobs.JobError(409, "JOB_IN_FLIGHT", said)

    monkeypatch.setattr(vjobs, "cancel", refuse)
    r = c.post(f"/sandbox/v1/creative/video/presenter/jobs/{'0' * 8}-0000-4000-8000-{'0' * 12}/cancel", headers=w.h(f"{a}-one:editor"), json={"brand_id": f"{a}-one"})
    assert (r.status_code, r.json()["error_code"]) == (409, "JOB_IN_FLIGHT")
    assert r.json()["message"] == "Presenter service refused the clip: a setting of the platform is not set"
    assert refusal(operator_tenant(), said, more) == (said, more)  # the platform's own people read it as it is
    assert refusal(None, said, more)[1] == {"codes": ["CLOUDINARY_NOT_AUTHORIZED"], "errors": ["a voice service voice", "Text and picture service is away"]}
    assert refusal(a, "open aims and a cloudy day", None) == ("open aims and a cloudy day", None)


@pytest.mark.parametrize("path", ["/guardian/links", "/guardian/queue", "/guardian/renewals"])
def test_the_lists_of_the_guardian_hold_nothing_of_another_client(env, path):
    """Their pages belong to the platform. What the server answers a client's administrator is that client's own."""
    c, w = env
    a, b = w.clients
    if path.endswith("renewals"):
        made = c.post(V + path, headers=w.h(f"{b}:admin1"), json={
            "kind": "domain", "name": f"Domain of {b}", "owner_name": "Somebody", "end_known": "no_end",
            "proof": "contract of the registrar", "proof_on": "2026-12-01"})
        assert made.status_code == 201, made.text
    r = c.get(V + path, headers=w.h(f"{a}:admin1"))
    assert r.status_code == 200 and b not in r.text, r.text
    assert c.get(V + path, headers=w.h(f"{a}:admin1"), params={"tenant_id": b}).status_code in (403, 404)
    assert c.get(V + path, headers=w.h(f"{a}:viewer")).status_code == 403
    assert c.get(V + path).status_code == 401
