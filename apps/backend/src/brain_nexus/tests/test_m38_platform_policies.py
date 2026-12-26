"""Mission 38 §2: the two narrowly scoped cross-client policies (owner-authorized engineering, independent security
acceptance pending).

* Shared plan catalogue: any principal of a client reads the non-sensitive active catalogue; only a platform
  administrator modifies it; no client data, prices, supplier costs or billing records exist in it.
* Platform-administrator client listing: read-only, administration fields only, audited, privileged principal only;
  the application role can never read another client's tenant row directly (0029 directory functions).
"""

from __future__ import annotations

import secrets

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.clients import PLAN_CATALOGUE_FIELDS, PLATFORM_LIST_FIELDS
from brain_nexus.scenarios import inprocess

OP = "platform-operator"
CLIENTS = ["m38p-north", "m38p-south"]
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "pbot", "outsider")}
TABLE: dict[str, dict] = {
    TOK["padmin"]: {"actor_id": "m38p-platform-admin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["pbot"]: {"actor_id": "m38p-platform-bot", "roles": ["platform_admin"], "tenant_id": OP},
    TOK["outsider"]: {"actor_id": "m38p-outsider", "roles": ["platform_admin"], "tenant_id": "m38p-north",
                      "human": True},
}
for cid in CLIENTS:
    for role, spec in {"admin": {"roles": ["tenant_admin"], "human": True},
                       "viewer": {"roles": ["client_viewer"], "human": True},
                       "brand": {"roles": ["brand_editor"], "human": True, "brand_id": f"{cid}-one"}}.items():
        t = secrets.token_urlsafe(32)
        TOK[f"{cid}:{role}"] = t
        TABLE[t] = {"actor_id": f"{cid}-{role}", "tenant_id": cid, **spec}


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}"}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m38p-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m38p-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m38p-cfg") / "absent.json"))
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **TABLE}) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def onboarded(c):
    for plan_id, active in (("m38p-standard", True), ("m38p-retired", False)):
        r = c.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={
            "plan_id": plan_id, "name": f"{plan_id} (synthetic)", "active": active,
            "limits": {"max_brands": 2}, "entitlements": {"automation_studio": True}})
        assert r.status_code == 200, r.text
    for cid in CLIENTS:
        r = c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"Client {cid}", "plan_id": "m38p-standard",
            "settings": {"default_timezone": "Europe/Berlin"},
            "brands": [{"brand_id": f"{cid}-one", "name": "Brand one"}]})
        assert r.status_code == 201, r.text


# ---- plan catalogue ---------------------------------------------------------------------------------------------
def test_client_principals_read_only_the_public_active_catalogue(c, onboarded):
    for who in ("m38p-north:viewer", "m38p-north:admin", "m38p-north:brand"):
        r = c.get("/sandbox/v1/clients/m38p-north/plans", headers=H(who))
        assert r.status_code == 200, (who, r.text)
        items = r.json()["items"]
        ids = {i["plan_id"] for i in items}
        assert "m38p-standard" in ids and "m38p-retired" not in ids  # inactive plans hidden from clients
        for i in items:
            assert set(i) == set(PLAN_CATALOGUE_FIELDS), i  # no version/created_by/audit/billing fields
            assert i["price_status"] == "PENDING_OWNER"


def test_catalogue_is_scoped_and_modification_is_platform_admin_only(c, onboarded):
    assert c.get("/sandbox/v1/clients/m38p-south/plans", headers=H("m38p-north:viewer")).status_code == 403
    body = {"plan_id": "m38p-standard", "name": "hijack", "limits": {}, "entitlements": {}}
    for who in ("m38p-north:admin", "m38p-north:viewer", "pbot", "outsider"):
        r = c.put("/sandbox/v1/platform/plans", headers=H(who), json=body)
        assert r.status_code == 403, (who, r.status_code)
    # the full plan records (incl. inactive) are a platform-admin view now
    assert c.get("/sandbox/v1/platform/plans", headers=H("m38p-north:admin")).status_code == 403
    full = c.get("/sandbox/v1/platform/plans", headers=H("padmin"))
    assert full.status_code == 200 and "m38p-retired" in {i["plan_id"] for i in full.json()["items"]}


def test_db_refuses_plan_writes_without_the_platform_claim(db, onboarded):
    for sql in ("UPDATE subscription_plans SET name='x' WHERE plan_id='m38p-standard'",
                "INSERT INTO subscription_plans (plan_id, name, created_by) VALUES ('m38p-forged', 'f', 'x')"):
        with pytest.raises(DBAPIError):
            with db.scoped("m38p-north") as conn:
                n = conn.execute(text(sql)).rowcount
                if n == 0:  # UPDATE filtered to zero rows by RLS is also a refusal
                    raise DBAPIError("refused", None, Exception("0 rows"))


# ---- platform client listing ------------------------------------------------------------------------------------
def test_listing_returns_admin_fields_only_and_is_audited(c, db, onboarded):
    with db.scoped(OP) as conn:
        before = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE"
                                   " '%platform.clients.listed%'"), {"t": OP}).scalar_one()
    r = c.get("/sandbox/v1/platform/clients?q=m38p-", headers=H("padmin"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert {i["tenant_id"] for i in items} >= set(CLIENTS)
    for i in items:
        assert set(i) == set(PLATFORM_LIST_FIELDS) | {"counts"}, sorted(i)
        assert "settings" not in i and "entitlements" not in i
    with db.scoped(OP) as conn:
        after = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE"
                                  " '%platform.clients.listed%'"), {"t": OP}).scalar_one()
    assert after == before + 1
    # a platform admin's read of one client and of the overview is audited too
    assert c.get("/sandbox/v1/clients/m38p-south", headers=H("padmin")).status_code == 200
    assert c.get("/sandbox/v1/platform/overview", headers=H("padmin")).status_code == 200
    with db.scoped(OP) as conn:
        kinds = conn.execute(text("SELECT event::text FROM audit_log WHERE tenant_id=:t ORDER BY chain_index DESC"
                                  " LIMIT 5"), {"t": OP}).scalars().all()
    assert any("platform.client.viewed" in k for k in kinds) and any("platform.overview.viewed" in k for k in kinds)


def test_listing_requires_a_privileged_human_operator_principal(c, onboarded):
    expect = {"pbot": "FORBIDDEN", "outsider": "PLATFORM_SCOPE_REQUIRED", "m38p-north:admin": "PLATFORM_ADMIN_REQUIRED",
              "m38p-north:viewer": "FORBIDDEN"}  # client principals are refused before the role check
    for who, code in expect.items():
        r = c.get("/sandbox/v1/platform/clients", headers=H(who))
        assert r.status_code == 403 and r.json()["error_code"] == code, (who, r.text)


def test_app_role_cannot_read_other_clients_even_with_the_platform_claim(db, onboarded):
    with db.scoped(OP) as conn:
        conn.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
        rows = conn.execute(text("SELECT tenant_id FROM tenants")).scalars().all()
        assert set(rows) <= {OP}, rows  # 0029: no direct cross-client SELECT for the application role
        # the function-internal setting does not help the application role either (owner-only policy)
        conn.execute(text("SELECT set_config('app.platform_directory', 'on', true)"))
        assert set(conn.execute(text("SELECT tenant_id FROM tenants")).scalars().all()) <= {OP}
        # the directory returns admin fields only
        cols = conn.execute(text("SELECT * FROM platform_client_directory(:op, NULL, NULL, 5, 0)"),
                            {"op": OP}).keys()
        assert "settings" not in cols and set(PLATFORM_LIST_FIELDS) <= set(cols)


def test_directory_functions_refuse_without_the_claim(db, onboarded):
    for sql in ("SELECT * FROM platform_client_directory('x', NULL, NULL, 5, 0)",
                "SELECT * FROM platform_client_ids('x')", "SELECT * FROM platform_client_status_counts('x')"):
        with pytest.raises(DBAPIError, match="platform administrator claim required"):
            with db.scoped("m38p-north") as conn:
                conn.execute(text(sql)).all()


def test_tenant_content_stays_isolated_from_the_platform_claim(db, onboarded):
    # the claim widens nothing but the directory: brands, entitlements and memberships of other clients stay hidden
    with db.scoped(OP) as conn:
        conn.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
        for table in ("brands", "client_entitlements", "tenant_memberships", "social_accounts", "audit_log"):
            other = conn.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id <> :op"),  # noqa: S608
                                 {"op": OP}).scalar_one()
            assert other == 0, table
