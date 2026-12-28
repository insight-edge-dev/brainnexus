"""Mission 45: every page about one brand opens for a platform administrator who names the client (throwaway DB).

The rules are those of ``core/client_read.py`` (see test_m43_client_read.py): reads only, one brand, every read recorded,
nobody else. The routes are taken from the interface description, so a new one is tested without being listed here."""

from __future__ import annotations

import re

import pytest

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.registries.store import RegistryStore
from brain_nexus.tests.test_m43_client_read import reads
from brain_nexus.tests.test_m43_media_library import OTHER, TN, api, brand, h, no, ok, world  # noqa: F401

V1 = "/sandbox/v1/"
PAGES = ("calendar", "intelligence", "research", "articles", "benchmark", "credits", "usage", "evidence", "factory",
         "context/handoffs", "continuity", "lifecycle", "think-tank", "pipeline", "production", "recovery", "policy",
         "security", "content-requests", "brain/executions", "creative/ratings", "creative/references", "registries",
         "conversions", "next-steps", "channel-growth", "result-origins", "playlists", "platform-rules", "seo-diagnostics",
         "journeys", "subscriptions", "tenancy", "monitoring", "certification", "launch-readiness")
WHOLE_CLIENT = {f"{V1}usage/basis/stored-size"}  # speaks about every brand of the client: a look at one brand is refused
MARK = "Platform administrators only: read this client"


def named(op: dict) -> bool:
    return any(p["name"] == "tenant_id" and p.get("description", "").startswith(MARK) for p in op.get("parameters", []))


def routes(app, *methods: str) -> list[tuple[str, str]]:
    return sorted((m, p) for p, ops in app.openapi()["paths"].items() for m in methods if m in ops
                  if f"{p}/".startswith(tuple(f"{V1}{x}/" for x in PAGES)))


def test_every_read_of_these_pages_can_name_the_client(api):
    c, _ = api
    paths = c.app.openapi()["paths"]
    found = routes(c.app, "get")
    assert [p for p in PAGES if not any(f"{r}/".startswith(f"{V1}{p}/") for _, r in found)] == []
    assert [r for m, r in found if not named(paths[r][m])] == []
    assert named(paths[f"{V1}publishing/format-settings"]["get"])


@pytest.mark.parametrize("page", PAGES)
def test_the_administrator_sees_what_the_clients_own_editor_sees(api, brand, db, page):
    c, _ = api
    b = brand()
    q = {"tenant_id": TN, "brand_id": b}
    paths = c.app.openapi()["paths"]
    for _, path in routes(c.app, "get"):
        if "{" in path or not f"{path}/".startswith(f"{V1}{page}/"):
            continue
        mine = c.get(path, headers=h("editor"), params={"brand_id": b})
        before = len(reads(db))
        r = c.get(path, headers=h("super"), params=q)
        if path in WHOLE_CLIENT:
            assert mine.status_code == 200 and no(r) == (403, "SCOPE_DENIED") and "bytes" not in r.text, path
            continue
        assert r.status_code == mine.status_code and r.status_code in (200, 404, 422), (path, mine.text[:200], r.text[:200])
        if r.status_code == 422:  # the route needs a further parameter; that is answered before the client is looked at
            continue
        got = reads(db)
        assert len(got) == before + 1 and b in got[-1] and path in got[-1], path
        assert no(c.get(path, headers=h("other"), params=q)) == (403, "SCOPE_DENIED"), path
        # a read-only account of the client is stopped here or already by its role
        assert c.get(path, headers=h("viewer"), params={**q, "tenant_id": OTHER}).status_code == 403, path
        # without a brand nothing opens; a route that always needs one says so before the client is looked at
        always = any(x["name"] == "brand_id" and x.get("required") for x in paths[path]["get"]["parameters"])
        assert no(c.get(path, headers=h("super"), params={"tenant_id": TN})) == (
            422, "VALIDATION_FAILED" if always else "BRAND_REQUIRED"), path
        assert no(c.get(path, headers=h("super"), params={"tenant_id": TN, "brand_id": brand(OTHER)})) == (404, "NOT_FOUND"), path


@pytest.mark.parametrize("registry", ["consent", "destination", "link_rule", "callback_source", "journey", "metric"])
def test_the_registers_of_a_client_are_read_by_the_administrator_and_nobody_else(api, brand, db, registry):
    c, _ = api
    b, path = brand(), f"{V1}registries/{registry}/entries"
    q = {"tenant_id": TN, "brand_id": b}
    before = len(reads(db))
    r = c.get(path, headers=h("super"), params=q)
    assert r.status_code == 200 and r.json() == c.get(path, headers=h("editor"), params={"brand_id": b}).json()
    assert len(reads(db)) == before + 1
    assert no(c.get(path, headers=h("other"), params=q)) == (403, "SCOPE_DENIED")
    assert no(c.get(path, headers=h("super"), params={"tenant_id": TN, "brand_id": brand(OTHER)})) == (404, "NOT_FOUND")
    w = c.post(path, headers={**h("super"), "Idempotency-Key": f"m45-register-{registry}"}, params=q,
               json={"brand_id": b, "subject_key": "k", "action": "REVOKE", "value": {}})
    assert w.status_code in (403, 404, 422), w.text[:200]


def test_no_write_of_these_pages_accepts_the_administrator_for_a_client(api, brand):
    c, _ = api
    b = brand()
    q = {"tenant_id": TN, "brand_id": b}
    tried = routes(c.app, "post", "put", "patch", "delete")
    for n, (method, path) in enumerate(tried):
        url = re.sub(r"\{[^}]+\}", "11111111-1111-4111-8111-111111111111", path)
        r = c.request(method, url, headers={**h("super"), "Idempotency-Key": f"m45-pages-{n}"}, params=q, json={"brand_id": b})
        assert r.status_code in (400, 403, 404, 415, 422), (method, path, r.status_code, r.text[:200])
    assert len(tried) > 20


def test_the_consents_of_the_chosen_client_are_shown_and_no_others(api, brand, db):
    """The consent list under the brand policy (/policy) answered 404 to a platform administrator with a chosen client."""
    c, _ = api
    b, theirs = brand(), brand(OTHER)
    store, value = RegistryStore(db), {"basis": "opt-in form", "purpose": "newsletter"}
    for tenant, in_brand, key in ((TN, b, "list-of-this-client"), (OTHER, theirs, "list-of-another-client")):
        store.record(Principal(actor_id="actor-m45-consent", roles=frozenset({"brand_editor"}), human=True,
                               scope=Scope(tenant_id=tenant, brand_id=None, property_id=None)), in_brand, "consent", key, value)
    path, q = f"{V1}registries/consent/entries", {"tenant_id": TN, "brand_id": b}

    def keys(r) -> list[str]:
        return [e["subject_key"] for e in ok(r)["items"]]

    before = len(reads(db))
    assert keys(c.get(path, headers=h("super"), params=q)) == ["list-of-this-client"]
    assert len(reads(db)) == before + 1 and b in reads(db)[-1] and path in reads(db)[-1]
    assert keys(c.get(path, headers=h("super"), params={"tenant_id": OTHER, "brand_id": theirs})) == ["list-of-another-client"]
    assert no(c.get(path, headers=h("super"), params={"tenant_id": TN, "brand_id": theirs})) == (404, "NOT_FOUND")
    # the client's own people read as before, and naming another client opens nothing
    assert keys(c.get(path, headers=h("editor"), params={"brand_id": b})) == ["list-of-this-client"]
    assert no(c.get(path, headers=h("editor"), params={"brand_id": theirs})) == (404, "NOT_FOUND")
    assert no(c.get(path, headers=h("editor"), params={"tenant_id": OTHER, "brand_id": theirs})) == (403, "SCOPE_DENIED")
    assert len(reads(db)) == before + 2
    # the administrator records nothing for the client
    body = {"brand_id": b, "subject_key": "by-the-platform", "value": value}
    assert no(c.post(path, headers={**h("super"), "Idempotency-Key": "m45-consent"}, params=q, json=body)) == (403, "CLIENT_READ_ONLY")
    assert keys(c.get(path, headers=h("editor"), params={"brand_id": b})) == ["list-of-this-client"]
