"""Mission 43: "no brand" and "no client" answer with their own error codes (DB-backed, read-only).

The console used to recognise these two answers by their message text, because they shared VALIDATION_FAILED with every
other rejected body. A body that is invalid for another reason keeps VALIDATION_FAILED.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import operator_tenant
from brain_nexus.tests.conftest import T1, TOKEN_TABLE

FOUNDER, ADMIN = secrets.token_urlsafe(32), secrets.token_urlsafe(32)


@pytest.fixture(scope="module")
def c(db, settings):
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator({
        **TOKEN_TABLE,
        FOUNDER: {"actor_id": "m43-founder", "roles": ["founder"], "tenant_id": T1, "brand_id": None, "human": True},
        ADMIN: {"actor_id": "m43-admin", "roles": ["platform_admin"], "tenant_id": operator_tenant(), "human": True},
    })))


def _h(t: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {t}"}


@pytest.mark.parametrize("path", ["creative/lifecycle", "creative/assets", "cockpit/snapshot", "platforms/channels",
                                  "analytics/runs", "media/jobs"])
def test_a_tenant_wide_principal_without_a_brand_gets_brand_required(c, path):
    r = c.get(f"/sandbox/v1/{path}", headers=_h(FOUNDER))
    if r.status_code == 404 and r.json().get("error_code") is None:
        pytest.fail(f"route {path} does not exist")
    assert (r.status_code, r.json()["error_code"]) == (422, "BRAND_REQUIRED"), r.text


@pytest.mark.parametrize("path", ["automations/unknown-id", f"content/items/pr-{uuid.UUID(int=1)}"])
def test_a_platform_admin_without_a_client(c, path):
    r = c.get(f"/sandbox/v1/{path}", headers=_h(ADMIN))
    assert (r.status_code, r.json()["error_code"]) == (422, "CLIENT_REQUIRED"), r.text


def test_a_platform_admin_is_asked_for_a_client_before_the_cockpit_opens(c):
    r = c.get("/sandbox/v1/cockpit/snapshot", headers=_h(ADMIN))
    assert (r.status_code, r.json()["error_code"]) == (422, "BRAND_REQUIRED"), r.text


def test_another_invalid_request_keeps_the_shared_code(c):
    r = c.get("/sandbox/v1/content/items?limit=0", headers=_h(FOUNDER))
    assert (r.status_code, r.json()["error_code"]) == (422, "VALIDATION_FAILED"), r.text
