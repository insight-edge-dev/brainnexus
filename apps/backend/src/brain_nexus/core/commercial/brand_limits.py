"""How many of the client's credits one brand may use in a calendar month (T35; migration 0089).

The limit lies inside the client's credits: a piece needs both, free credits of the client and room in the limit of its brand. The ledger
asks ``left`` under the lock of the client's wallet, in the transaction that holds the credits, so that pieces that start at the same
moment can never pass the limit together. A piece counts in the month in India in which it was started: with what it holds, or with what
it used less what came back. A brand without a limit shares the client's credits as before."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, require_platform_admin, row
from brain_nexus.core.commercial.common import audit_both, client_of, known_client, sees_documents, words

_NEWEST = ("SELECT DISTINCT ON (brand_id) brand_id, version, month_microcredits, reason, changed_by, created_at FROM brand_credit_limits"
           " WHERE tenant_id=:t ORDER BY brand_id, version DESC")
_USED = ("SELECT r.used_by_brand_id AS brand_id, sum(CASE r.state WHEN 'RESERVED' THEN r.amount_microcredits WHEN 'SETTLED' THEN"
         " coalesce(r.settled_microcredits, 0) - (SELECT coalesce(sum(e.available_delta), 0) FROM credit_ledger_entries e WHERE"
         " e.reservation_id = r.reservation_id AND e.kind = 'adjustment') ELSE 0 END) AS n FROM credit_reservations r WHERE r.tenant_id=:t AND"
         " r.brand_id IS NULL AND r.used_by_brand_id IS NOT NULL AND (CAST(:b AS text) IS NULL OR r.used_by_brand_id=:b) AND r.created_at >="
         " date_trunc('month', clock_timestamp() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata' GROUP BY 1")


def left(conn: Connection, tenant: str, brand: str) -> int | None:
    """What the brand may still use this month; ``None``: it has no limit. Certain only under the lock of the wallet."""
    limit = conn.execute(text(f"SELECT month_microcredits FROM ({_NEWEST}) x WHERE brand_id=:b"), {"t": tenant, "b": brand}).scalar()
    if limit is None:
        return None
    used = conn.execute(text(_USED), {"t": tenant, "b": brand}).first()
    return max(0, int(limit) - int(used.n if used else 0))


class BrandLimits:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def _list(self, conn: Connection, tenant: str, *, brands: frozenset[str] | None, change: bool) -> dict[str, Any]:
        limits = {r["brand_id"]: dict(r) for r in conn.execute(text(_NEWEST), {"t": tenant}).mappings()}
        used = {r.brand_id: int(r.n) for r in conn.execute(text(_USED), {"t": tenant, "b": None})}
        items = []
        for b in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY name, brand_id"), {"t": tenant}):
            if brands is not None and b.brand_id not in brands:
                continue
            x, n = limits.get(b.brand_id) or {}, used.get(b.brand_id, 0)
            m = x.get("month_microcredits")
            items.append(row({"brand_id": b.brand_id, "brand_name": b.name, "month_microcredits": m, "used_microcredits": n,
                              "left_microcredits": None if m is None else max(0, int(m) - n), "version": x.get("version") or 0,
                              "reason": x.get("reason") if change else None, "changed_by": x.get("changed_by") if change else None,
                              "changed_at": x.get("created_at")}))
        return {"items": items, "may_change": change}

    def _set(self, p: Principal, tenant: str, brand: str, b: dict[str, Any]) -> dict[str, Any]:
        why = words(b["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived' FOR UPDATE"),
                            {"t": tenant, "b": brand}).first() is None:
                raise ClientError(404, "NOT_FOUND", "there is no such brand")
            last = conn.execute(text("SELECT coalesce(max(version), 0) FROM brand_credit_limits WHERE tenant_id=:t AND brand_id=:b"),
                                {"t": tenant, "b": brand}).scalar_one()
            if b["expected_version"] != last:
                raise ClientError(409, "VERSION_CONFLICT", "somebody changed this limit; read it first", {"version": last})
            conn.execute(text("INSERT INTO brand_credit_limits (tenant_id, brand_id, version, month_microcredits, reason, changed_by) VALUES"
                              " (:t, :b, :v, :m, :w, :a)"),
                         {"t": tenant, "b": brand, "v": last + 1, "m": b["month_microcredits"], "w": why, "a": p.actor_id})
            audit_both(conn, self.settings, tenant, p.actor_id, "commercial.brand_limit_set", f"brand-limit:{brand}",
                       {"brand_id": brand, "version": last + 1, "month_microcredits": b["month_microcredits"], "reason": why})
            return self._list(conn, tenant, brands=None, change=True)

    # ---- the platform administrator --------------------------------------------------------------------------------------------
    def view(self, p: Principal, tenant: str) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            return self._list(conn, tenant, brands=None, change=True)

    def set(self, p: Principal, tenant: str, brand: str, b: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        return self._set(p, tenant, brand, b)

    # ---- the client ------------------------------------------------------------------------------------------------------------
    def mine(self, p: Principal) -> dict[str, Any]:
        from brain_nexus.core.access_scope import whole_client

        t = client_of(p)
        own = p.brands if p.brands is not None else frozenset({p.scope.brand_id}) if p.scope.brand_id is not None else None
        with whole_client(), self.db.scoped(t) as conn:  # the ledger belongs to the whole client; only the reader's own brands are shown
            return self._list(conn, t, brands=own, change=sees_documents(p) and p.brands is None)

    def set_mine(self, p: Principal, brand: str, b: dict[str, Any]) -> dict[str, Any]:
        t = client_of(p)
        if not sees_documents(p) or p.brands is not None:
            raise ClientError(403, "FORBIDDEN", "only an administrator of the whole client can set the limit of a brand")
        return self._set(p, t, brand, b)


__all__ = ["BrandLimits", "left"]
