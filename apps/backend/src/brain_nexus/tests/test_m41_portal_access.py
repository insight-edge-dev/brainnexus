"""Mission 41 lane A: the two portals are enforced by the backend, page by page (DB-backed; disposable DB via
``./dev.sh test backend``; sandbox, pre-T00; operator-approved product scope beyond RC4, OP-02/OP-17).

The console's portal navigation and route guard are UX only. This test maps every page each portal offers to the
endpoints that page reads and proves the backend decides from the principal alone:

* a read-only client account (client_viewer) can read every endpoint its portal's pages use, and is refused (403)
  on the team pages its portal does not offer (approvals, studio, spend, audit, platform administration ...);
* a client's team is refused on platform administration and on another client's content (SCOPE_DENIED);
* a platform administrator reads platform administration and every client's content, naming the client.
"""

from __future__ import annotations

import secrets
from datetime import date, timedelta

import pytest

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

OP = "platform-operator"
BA, PA = "brand-m41p-a", "prop-m41p-a"
BB, PB = "brand-m41p-b", "prop-m41p-b"

_SPECS: dict[str, dict] = {
    "viewer": {"actor_id": "m41p-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    "team": {"actor_id": "m41p-admin", "roles": ["tenant_admin"], "tenant_id": T1},
    "editor": {"actor_id": "m41p-editor", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "padmin": {"actor_id": "m41p-platform-admin", "roles": ["platform_admin"], "tenant_id": OP},
}
TOK = {k: secrets.token_urlsafe(32) for k in _SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in _SPECS.items()}

_DAY = date.today()
_RANGE = f"start={_DAY.isoformat()}&end={(_DAY + timedelta(days=7)).isoformat()}"

# The read-only client portal (apps/frontend/src/lib/portal.ts VIEWER) and the endpoints each page reads.
VIEWER_PAGES: dict[str, list[str]] = {
    "/": ["/portal/me", "/context", "/content/overview", "/content/items?limit=5", "/command-overview?days=7"],
    "/activity": ["/activity"],
    "/universe": ["/universe?days=7", "/universe?days=7&brand_id=" + BA],
    "/content": ["/content/items?limit=25&offset=0", "/content/overview"],
    "/content/published": ["/content/published"],
    "/content/corrections": ["/content/corrections?brand_id=" + BA],
    "/workspace": [f"/clients/{T1}", f"/clients/{T1}/usage", f"/clients/{T1}/brands/{BA}", "/accounts",
                   "/automations/runs"],
    "/automations": ["/automations"],
    "/executions": ["/executions?limit=50"],
    "/cockpit": ["/cockpit/snapshot"],
}
# Team pages the read-only portal does not offer (its route guard explains them): their endpoints refuse a client
# principal outright, whatever the frontend shows.
TEAM_ONLY: dict[str, str] = {
    "/approvals": "/approvals",
    "/studio": "/content-requests",
    "/calendar": f"/calendar/entries?brand_id={BA}&{_RANGE}",
    "/platforms": "/channels",
    "/spend": "/spend",
    "/health": "/audit",
    "/workflows": "/workflows/executions",
    "/credits": f"/credits/wallet?brand_id={BA}",
    "/automations (templates)": "/automations/templates",
    "/ (console dashboard)": "/brands",
    "/ (console receipts)": "/receipts",
}
PLATFORM = ["/platform/overview", "/platform/clients", "/platform/plans"]


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}"}


def U(path: str) -> str:
    return f"/sandbox/v1{path}"


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m41p-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m41p-cfg") / "absent.json"))
    for t, b, p in ((T1, BA, PA), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def test_portal_summary_per_principal(c):
    v = c.get(U("/portal/me"), headers=H("viewer")).json()
    assert (v["portal"], v["client_role"], v["platform_role"], v["tenant_id"]) == ("client", "client_viewer", None, T1)
    t = c.get(U("/portal/me"), headers=H("team")).json()
    assert (t["portal"], t["client_role"], t["platform_role"]) == ("client", "client_admin", None)
    a = c.get(U("/portal/me"), headers=H("padmin")).json()
    assert (a["portal"], a["platform_role"], a["client_role"], a["tenant_id"]) == ("super_admin", "platform_admin", None, OP)
    assert c.get(U("/portal/me")).status_code == 401  # no principal, no portal


@pytest.mark.parametrize("page", sorted(VIEWER_PAGES))
def test_viewer_portal_pages_are_readable_by_a_client_viewer(c, page):
    for path in VIEWER_PAGES[page]:
        r = c.get(U(path), headers=H("viewer"))
        assert r.status_code == 200, (page, path, r.status_code, r.text[:300])


@pytest.mark.parametrize("page", sorted(TEAM_ONLY))
def test_team_pages_refuse_a_client_viewer(c, page):
    r = c.get(U(TEAM_ONLY[page]), headers=H("viewer"))
    assert r.status_code == 403, (page, r.status_code, r.text[:300])
    assert r.json()["error_code"] == "FORBIDDEN"
    # the same endpoint serves the client's team (the guard is about the portal, not about the data existing)
    assert c.get(U(TEAM_ONLY[page]), headers=H("editor")).status_code == 200, page


def test_platform_administration_is_super_admin_only(c):
    for path in PLATFORM:
        for who in ("viewer", "team", "editor"):
            r = c.get(U(path), headers=H(who))
            assert r.status_code == 403, (path, who, r.status_code)
        assert c.get(U(path), headers=H("padmin")).status_code == 200, path


def test_client_team_reads_only_its_own_client(c):
    for path in ("/content/items", "/content/overview", "/content/published"):
        assert c.get(U(path), headers=H("team")).status_code == 200, path
        for who in ("team", "viewer", "editor"):
            r = c.get(U(path), headers=H(who), params={"tenant_id": T2})
            assert r.status_code == 403, (path, who, r.status_code)
            assert r.json()["error_code"] == "SCOPE_DENIED"
        # naming one's own client is the same as naming none
        assert c.get(U(path), headers=H("team"), params={"tenant_id": T1}).status_code == 200
    # an overview never lists other clients for a client principal
    assert c.get(U("/content/overview"), headers=H("team")).json()["clients"] == []


def test_super_admin_reads_every_client_and_names_the_client_of_one_item(c):
    listed = c.get(U("/content/items"), headers=H("padmin"))
    assert listed.status_code == 200  # every client (each platform read is audited)
    assert {T1, T2} <= {f["id"] for f in listed.json()["facets"]["clients"]}
    for t in (T1, T2):
        assert c.get(U("/content/items"), headers=H("padmin"), params={"tenant_id": t}).status_code == 200
        assert c.get(U("/content/published"), headers=H("padmin"), params={"tenant_id": t}).status_code == 200
    ov = c.get(U("/content/overview"), headers=H("padmin")).json()
    assert {T1, T2} <= {x["tenant_id"] for x in ov["clients"]}
    assert OP not in {x["tenant_id"] for x in ov["clients"]}
    # one item is always read in a named client: without it the request is refused before any lookup
    cid = "pr-00000000-0000-4000-8000-000000000041"
    assert c.get(U(f"/content/items/{cid}"), headers=H("padmin")).status_code == 422
    assert c.get(U(f"/content/items/{cid}"), headers=H("padmin"), params={"tenant_id": T1}).status_code == 404
