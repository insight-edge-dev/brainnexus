"""Mission 45: how the installation is set up is read by the administrators of the platform alone. A client's people get none of
it from the server, whatever page they open: no account or project of a supplier, no name of a credential, no address, no
limit, no worker, no incident."""

from __future__ import annotations

import json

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
        assert r.json()["heygen_registry_decision"] is None and b not in r.text
        assert not [x for x in NEVER if x in json.dumps(r.json()["blockers"])]
    assert c.get(path, params={"brand_id": f"{a}-one"}).status_code == 401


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
