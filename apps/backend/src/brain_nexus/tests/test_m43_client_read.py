"""Mission 43 lane D: a platform administrator opens a client's media, connections, analytics and cockpit pages
(throwaway DB). Every GET of those routers is exercised, so a new route is covered without being listed here."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import text

from brain_nexus.core.client_read import _played
from brain_nexus.core.clients import operator_tenant
from brain_nexus.tests.test_m43_media_library import OTHER, TN, api, brand, h, no, ok, upload, world  # noqa: F401

ROUTERS = ("/sandbox/v1/creative", "/sandbox/v1/media", "/sandbox/v1/platforms", "/sandbox/v1/analytics",
           "/sandbox/v1/cockpit", "/sandbox/v1/memory", "/sandbox/v1/knowledge")


def routes(app, method: str) -> list[str]:
    return sorted(p for p, ops in app.openapi()["paths"].items()
                  if method.lower() in ops and f"{p}/".startswith(tuple(f"{r}/" for r in ROUTERS)))


def reads(db) -> list[str]:
    with db.scoped(operator_tenant()) as conn:
        return [str(e) for e in conn.execute(text(
            "SELECT event::text FROM audit_log WHERE tenant_id = :t AND event::text LIKE '%platform.client_page.read%'"
            " ORDER BY created_at"),
            {"t": operator_tenant()}).scalars()]


def test_every_plain_read_works_for_the_administrator_and_for_nobody_else(api, brand, db):
    c, _ = api
    b = brand()
    upload(c, b, "client file")
    plain = [p for p in routes(c.app, "GET") if "{" not in p and not p.startswith("/sandbox/v1/media/library")]
    plain += ["/sandbox/v1/brands", "/sandbox/v1/channels"]  # what those pages start from
    assert {"/sandbox/v1/creative/assets", "/sandbox/v1/platforms/channels", "/sandbox/v1/analytics/runs",
            "/sandbox/v1/cockpit/snapshot", "/sandbox/v1/media/jobs"} <= set(plain)
    q = {"tenant_id": TN, "brand_id": b}
    # how the installation is set up is no client's page: nobody gets it with a client chosen (test_m45_installation_closed)
    for installation, closed in (("/sandbox/v1/media/workers", "PLATFORM_ONLY"), ("/sandbox/v1/platforms/switches", "PLATFORM_ADMIN_REQUIRED")):
        plain.remove(installation)
        for who, params, why in (("editor", {"brand_id": b}, closed), ("super", q, closed), ("other", q, "SCOPE_DENIED")):
            assert no(c.get(installation, headers=h(who), params=params)) == (403, why), (installation, who)
        assert c.get(installation, headers=h("viewer"), params=q).status_code == 403
        assert c.get(installation, headers=h("super")).status_code == 200  # the Super Admin's own page
    for path in plain:
        before = len(reads(db))
        mine = c.get(path, headers=h("editor"), params={"brand_id": b})
        r = c.get(path, headers=h("super"), params=q)
        # the same answer the client's own editor gets; 422 = the route needs a further parameter
        assert r.status_code == mine.status_code and r.status_code in (200, 422), (path, mine.text[:200], r.text[:200])
        if r.status_code == 200:
            got = reads(db)
            assert len(got) == before + 1 and b in got[-1] and path in got[-1], path
        # a missing parameter is answered before the scope is looked at, for everybody alike
        assert no(c.get(path, headers=h("other"), params=q)) == (
            (403, "SCOPE_DENIED") if r.status_code == 200 else (422, no(r)[1])), path
        assert c.get(path, headers=h("viewer"), params={**q, "tenant_id": OTHER}).status_code == (
            403 if r.status_code == 200 else 422), path


def test_the_media_file_itself_and_the_scope_rules(api, brand, db):
    c, _ = api
    b, theirs = brand(), brand(OTHER)
    sha = upload(c, b, "seen by the administrator")
    q = {"tenant_id": TN, "brand_id": b}
    lst = ok(c.get("/sandbox/v1/creative/assets", headers=h("super"), params=q))
    assert sha in str(lst)
    before = len(reads(db))
    url = f"/sandbox/v1/creative/assets/{sha}/preview"
    assert c.get(url, headers=h("super"), params=q).status_code == 200 and len(reads(db)) == before + 1
    # a byte range alone does not avoid the record; a later range of a recorded read is not recorded twice
    _played.clear()
    late = {**h("super"), "Range": "bytes=1-"}
    for _ in range(2):
        assert c.get(url, headers=late, params=q).status_code in (200, 206) and len(reads(db)) == before + 2
    # another client's brand does not open this client's file
    assert c.get(url, headers=h("super"), params={"tenant_id": OTHER, "brand_id": theirs}).status_code == 404
    listing = "/sandbox/v1/creative/assets"
    assert no(c.get(listing, headers=h("super"), params={"tenant_id": TN})) == (422, "BRAND_REQUIRED")
    assert no(c.get(listing, headers=h("super"), params={"tenant_id": TN, "brand_id": theirs})) == (404, "NOT_FOUND")
    assert no(c.get(listing, headers=h("super"), params={"tenant_id": "nobody", "brand_id": b})) == (404, "NOT_FOUND")
    # without a named client nothing changes: the administrator's own organization
    assert sha not in c.get(listing, headers=h("super"), params={"brand_id": b}).text


def test_no_write_route_accepts_the_administrator_for_a_client(api, brand, world):
    c, _ = api
    b = brand()
    sha = upload(c, b, "unchanged")

    def rows() -> list[tuple]:
        with world.connect() as conn:
            return [tuple(r) for r in conn.execute(text(
                "SELECT to_jsonb(a)::text FROM media_assets a WHERE tenant_id = :t AND brand_id = :b UNION ALL"
                " SELECT to_jsonb(e)::text FROM media_asset_events e WHERE tenant_id = :t AND brand_id = :b ORDER BY 1"),
                {"t": TN, "b": b})]

    before = rows()
    tried = 0
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in routes(c.app, method):
            url = re.sub(r"\{(sha|sha256|asset_sha256)\}", sha, path)
            url = re.sub(r"\{[^}]+\}", "11111111-1111-4111-8111-111111111111", url)
            r = c.request(method, url, headers={**h("super"), "Idempotency-Key": f"m43-{tried}"},
                          params={"tenant_id": TN, "brand_id": b}, json={"brand_id": b})
            assert r.status_code in (400, 403, 404, 422), (method, path, r.status_code, r.text[:200])
            tried += 1
    r = c.post(f"/sandbox/v1/creative/assets/{sha}/lifecycle", headers=h("super"), params={"tenant_id": TN, "brand_id": b},
               json={"brand_id": b, "action": "soft_delete"})
    assert no(r) == (403, "CLIENT_READ_ONLY") and tried > 20 and rows() == before


@pytest.mark.parametrize("path", ["/sandbox/v1/creative/assets", "/sandbox/v1/analytics/runs"])
def test_the_named_client_does_not_leak_into_the_next_request(api, brand, path):
    c, _ = api
    b = brand()
    assert c.get(path, headers=h("super"), params={"tenant_id": TN, "brand_id": b}).status_code == 200
    after = c.get(path, headers=h("editor"), params={"brand_id": b})
    assert after.status_code == 200
    assert no(c.get(path, headers=h("other"), params={"brand_id": b}))[0] in (403, 404) or \
        not c.get(path, headers=h("other"), params={"brand_id": b}).json()["items"]
