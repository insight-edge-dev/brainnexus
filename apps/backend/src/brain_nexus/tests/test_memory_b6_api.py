"""B6-H: read-only /sandbox/v1/memory views (DB-backed). Brand-scoped, client refused, wire contract, nothing written."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.intelligence import MemoryIntelligence
from brain_nexus.tests.conftest import B1, P_STD, T1, TOKEN_TABLE, TOKENS, principal
from brain_nexus.tests.wire_rules import wire_errors

ED, CLIENT = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "mem-api-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B1,
         "property_id": P_STD, "human": True},
    CLIENT: {"actor_id": "mem-api-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B1},
}
H = {"Authorization": f"Bearer {ED}"}
M = "/sandbox/v1/memory"


@pytest.fixture(scope="module")
def client(db, settings):
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def test_memory_views_are_brand_scoped_typed_and_synthetic(client, db, settings, admin_engine):
    mi = MemoryIntelligence(db, settings)
    p = principal(actor="mem-api-author", roles=("brand_editor",), human=True)
    tag = uuid.uuid4().hex[:8]
    mi.ingest(p, B1, f"API view note {tag}: captions stay calm and plain.", source_kind="manual",
              source_ref=f"api:{tag}", origin="human")
    mi.record_feedback(p, B1, subject_ref=f"post:{tag}", signal="positive", score=0.5, topic="calm_captions")
    with admin_engine.connect() as c:
        before = c.execute(text("SELECT count(*) FROM memory_chunks")).scalar_one()
    r = client.get(f"{M}/search", headers=H, params={"q": f"api view note {tag} calm captions", "k": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brand_id"] == B1 and body["real_embeddings"] == "DISABLED" and body["synthetic"] is True
    assert any(i["provenance"]["source_ref"] == f"api:{tag}" for i in body["items"])
    assert wire_errors(body) == []
    for path in ("feedback", "learning", "proposals", "jobs"):
        rr = client.get(f"{M}/{path}", headers=H)
        assert rr.status_code == 200, (path, rr.text)
        assert wire_errors(rr.json()) == [] and rr.json()["brand_id"] == B1
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM memory_chunks")).scalar_one() == before  # read-only


def test_memory_views_refuse_other_brand_client_and_anonymous(client):
    assert client.get(f"{M}/search", headers=H, params={"q": "x", "brand_id": "brand-a2"}).status_code == 403
    assert client.get(f"{M}/feedback", headers={"Authorization": f"Bearer {CLIENT}"}).status_code == 403
    assert client.get(f"{M}/jobs").status_code == 401
    agency = {"Authorization": f"Bearer {TOKENS['agency']}"}  # tenant scope, no brand
    assert client.get(f"{M}/proposals", headers=agency).status_code == 403
    assert client.get(f"{M}/search", headers=H, params={"q": "x", "domain": "nope"}).status_code == 422
