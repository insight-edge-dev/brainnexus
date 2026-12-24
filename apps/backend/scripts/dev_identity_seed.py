"""DEVELOPMENT-ONLY: grant the dev OIDC provider's synthetic users memberships in the sandbox (batch 8 lane D).

Opt-in (``./dev.sh idp seed``); idempotent (existing active memberships are kept); never runs in staging/production.
Needs migrations through ``0017_identity_admin``. Grants are server-side administration records (``created_by
dev-identity-seed``): this is the bootstrap of the first tenant admin, which the admin API cannot do (no
self-elevation). Writes nothing else: no approvals, spend limits or authorizations. The operator and approver
memberships are ``human = false``: these are synthetic identities, so any sandbox decision they make is recorded
``approver_human = false`` (and, like every sandbox decision, ``SANDBOX_SYNTHETIC``) and can never satisfy a gate.

  dev-admin            tenant_admin                     tenant-wide (no brand)
  dev-operator         publisher + sandbox_approver     brand scope
  dev-approver         sandbox_approver                 brand scope
  dev-approver-nomfa   sandbox_approver                 brand scope (withheld at login without MFA)
  dev-suspended        publisher                        brand scope, account status ``suspended``
  dev-client-viewer    client_viewer (client)           brand scope (read-only Client portal)
  dev-platform-admin   platform_admin                   operator tenant, tenant-wide, human (Super Admin portal)

Mission 41 lane I (operator instruction 2026-12-24, development only): the operator tenant row is ensured through
``ClientStore.ensure_operator()``; platform administration stays unassignable through the admin API.

  python scripts/dev_identity_seed.py --issuer http://127.0.0.1:8189 [--tenant tenant-synthetic-1]
                                      [--brand brand-synthetic-a]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dev_oidc_provider import DEFAULT_PORT, SYNTHETIC_USERS, RefusedToStart, check_allowed  # noqa: E402

PLAN = (  # user id, actor id, roles, tenant-wide, human (administration needs a human principal)
    ("dev-admin", "dev-tenant-admin", ("tenant_admin",), True, True),
    ("dev-operator", "dev-operator", ("publisher", "sandbox_approver"), False, False),
    ("dev-approver", "dev-approver", ("sandbox_approver",), False, False),
    ("dev-approver-nomfa", "dev-approver-nomfa", ("sandbox_approver",), False, False),
    ("dev-suspended", "dev-suspended", ("publisher",), False, False),
)
CLIENT_PLAN = (  # Mission 41 lane I: client memberships (kind "client": client roles only), brand scope
    ("dev-client-viewer", "dev-client-viewer", ("client_viewer",), False, False),
)
OPERATOR_PLAN = (  # Mission 41 lane I: operator tenant, tenant-wide, human (platform administration)
    ("dev-platform-admin", "dev-platform-admin", ("platform_admin",), True, True),
)


def seed(db, settings, *, issuer: str, tenant_id: str, brand_id: str) -> list[str]:
    from sqlalchemy import text

    from brain_nexus.core.identity_store import DbMembershipStore

    from brain_nexus.core.clients import ClientStore, operator_tenant

    store = DbMembershipStore(db)
    out = []
    op = operator_tenant()
    ClientStore(db, settings).ensure_operator()  # idempotent (ON CONFLICT DO NOTHING); the operator tenant row only
    plans = ([(tenant_id, kind, row) for kind, rows in (("internal", PLAN), ("client", CLIENT_PLAN)) for row in rows]
             + [(op, "internal", row) for row in OPERATOR_PLAN])
    for tenant, kind, (uid, actor, roles, wide, human) in plans:
        sub = SYNTHETIC_USERS[uid]["sub"]
        brand = None if wide else brand_id
        with db.engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            exists = conn.execute(text(
                "SELECT 1 FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id WHERE m.tenant_id = :t"
                " AND m.actor_id = :a AND m.active AND coalesce(m.brand_id, '') = coalesce(:b, '')"),
                {"t": tenant, "a": actor, "b": brand}).first()
        where = f"{brand or '(tenant-wide)'}" + (f" in {tenant}" if tenant != tenant_id else "")
        if exists:
            out.append(f"kept    {uid} -> {actor} {list(roles)} {where}")
        else:
            store.grant(issuer=issuer, subject=sub, actor_id=actor, tenant_id=tenant, brand_id=brand,
                        property_id=None, roles=roles, kind=kind, human=human, created_by="dev-identity-seed")
            out.append(f"granted {uid} -> {actor} {list(roles)} {where}")
    with db.engine.begin() as conn:  # the suspended synthetic user
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text("SELECT set_config('app.oidc_issuer', :i, true), set_config('app.oidc_subject', :s, true)"),
                     {"i": issuer, "s": SYNTHETIC_USERS["dev-suspended"]["sub"]})
        user = conn.execute(text("SELECT user_id FROM users WHERE issuer = :i AND subject = :s"),
                            {"i": issuer, "s": SYNTHETIC_USERS["dev-suspended"]["sub"]}).scalar_one()
        conn.execute(text(
            "INSERT INTO tenant_account_status (tenant_id, user_id, status, reason, changed_by) VALUES (:t, :u,"
            " 'suspended', 'synthetic demo: suspended account', 'dev-identity-seed') ON CONFLICT DO NOTHING"),
            {"t": tenant_id, "u": user})
    out.append("status  dev-suspended -> suspended")
    return out


def has_membership(conn, issuer: str, subject: str, tenant_id: str, actor_id: str) -> bool:
    """The person of this identity provider (issuer and subject) already has this active membership."""
    from sqlalchemy import text

    p = {"t": tenant_id, "i": issuer, "s": subject, "a": actor_id}
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.oidc_issuer', :i, true),"
                      " set_config('app.oidc_subject', :s, true)"), p)
    return conn.execute(text(
        "SELECT 1 FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id WHERE m.tenant_id=:t"
        " AND m.actor_id=:a AND m.active AND u.issuer=:i AND u.subject=:s"), p).first() is not None


def seed_operator(db, settings, *, issuer: str) -> None:
    """Only the Super Admin sign-in (Mission 43: ``demo_clients.py`` needs nobody else)."""
    from brain_nexus.core.clients import ClientStore, operator_tenant
    from brain_nexus.core.identity_store import DbMembershipStore

    op = operator_tenant()
    ClientStore(db, settings).ensure_operator()
    for uid, actor, roles, _, human in OPERATOR_PLAN:
        if not issuer.endswith(f":{DEFAULT_PORT}"):  # an actor id belongs to one person: another provider, another id
            actor = f"{actor}-{issuer.rsplit(':', 1)[1]}"
        with db.engine.begin() as conn:
            if has_membership(conn, issuer, SYNTHETIC_USERS[uid]["sub"], op, actor):
                continue
        DbMembershipStore(db).grant(issuer=issuer, subject=SYNTHETIC_USERS[uid]["sub"], actor_id=actor, tenant_id=op,
                                    brand_id=None, property_id=None, roles=roles, human=human,
                                    created_by="dev-identity-seed")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="DEVELOPMENT-ONLY synthetic identity seed for the dev OIDC provider")
    ap.add_argument("--issuer", required=True)
    ap.add_argument("--tenant", default="tenant-synthetic-1")
    ap.add_argument("--brand", default="brand-synthetic-a")
    a = ap.parse_args(argv)
    from urllib.parse import urlsplit

    try:
        check_allowed(urlsplit(a.issuer).hostname or "")
    except RefusedToStart as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database

    settings = load_settings()
    if settings.env != "development":
        print("REFUSED: the dev identity seed only runs with BN_ENV=development", file=sys.stderr)
        return 2
    db = Database(settings.app_dsn())
    try:
        for line in seed(db, settings, issuer=a.issuer, tenant_id=a.tenant, brand_id=a.brand):
            print(line)
    finally:
        db.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
