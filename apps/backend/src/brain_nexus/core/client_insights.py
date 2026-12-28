"""Client workspace read models (Mission 38 lane E; sandbox, pre-T00; PROPOSED beyond RC4).

Notifications feed, audit history, media library, monthly analytics and effective brand policies for one client
organization. Deterministic and read-only except ``mark_read``.

Scope (fail closed): the client is resolved by ``target_tenant`` (a platform admin names it; everyone else is pinned
to its own tenant). Only **human** principals read these views. A brand-scoped principal only ever sees its own
brand's rows plus client-wide rows (``brand_id`` null) for notifications, its own brand's audit events, media and
analytics. Every query runs under the client's forced RLS claim; media assets are read per brand under the brand
claim. Nothing here returns payload details, credential references, tokens or supplier costs.

"Not reported" is ``None``, never 0: analytics fields are ``None`` when the source table holds no row for that
brand in that month; a 0 means rows exist and none matched.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.config.settings import Settings
from brain_nexus.core import notifications as N
from brain_nexus.core.access_grants import require_analyst
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import APPROVAL_POLICIES, ClientError, _iso, is_platform_admin, target_tenant
from brain_nexus.infra.db import Database

MONTH = re.compile(r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
ACTION = re.compile(r"^[a-z0-9_.:-]{1,80}$")
MEDIA_KINDS = ("image", "video", "audio", "subtitle", "document")
SUBTITLE_MIMES = ("text/vtt", "application/x-subrip", "text/srt", "application/x-subtitle")


def media_kind(kind: str | None, mime: str | None) -> str:
    """Library kind: the inspected kind for image/video/audio; otherwise subtitle (by mime) or document."""
    if kind in ("image", "video", "audio"):
        return kind
    if mime and mime.split(";")[0].strip().lower() in SUBTITLE_MIMES:
        return "subtitle"
    return "document"
SOURCE_MAP = {"sandbox_rendered": "render", "synthetic": "render", "brand_template": "render",
              "provider_generated": "provider", "manual_upload": "upload", "third_party": "upload"}
POLICY_DEFAULTS = {"approval_policy": "single_independent", "language": "en", "tone": None, "timezone": "UTC"}
POLICY_CLIENT_KEYS = {"approval_policy": "approval_policy", "language": "default_language",
                      "timezone": "default_timezone", "tone": "brand_voice"}


def _page(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(int(limit), 200)), max(0, int(offset))


@dataclass
class ClientInsights:
    db: Database
    settings: Settings

    # ---- scope -------------------------------------------------------------------------------------------------
    @staticmethod
    def _reader(p: Principal, tenant_id: str) -> tuple[str, str | None]:
        tid = target_tenant(p, tenant_id)
        if not p.human:
            raise ClientError(403, "FORBIDDEN", "client workspace views are for human principals")
        return tid, (None if is_platform_admin(p) else p.scope.brand_id)

    def _brands(self, tid: str, scope_brand: str | None, brand_id: str | None) -> list[str]:
        if scope_brand is not None and brand_id not in (None, scope_brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        with self.db.scoped(tid) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tid}).first() is None:
                raise ClientError(404, "NOT_FOUND", "client not found")
            brands = [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY"
                                                      " brand_id"), {"t": tid})]
        want = scope_brand or brand_id
        if want is not None:
            if want not in brands:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            return [want]
        return brands

    # ---- notifications -----------------------------------------------------------------------------------------
    def notifications(self, p: Principal, tenant_id: str, *, limit: int = 50, offset: int = 0,
                      unread: bool | None = None) -> dict[str, Any]:
        tid, b = self._reader(p, tenant_id)
        lim, off = _page(limit, offset)
        where = ["tenant_id=:t", "(CAST(:b AS text) IS NULL OR brand_id IS NULL OR brand_id=:b)"]
        if unread is True:
            where.append("read_at IS NULL")
        elif unread is False:
            where.append("read_at IS NOT NULL")
        w = " AND ".join(where)
        args = {"t": tid, "b": b, "lim": lim, "off": off}
        with self.db.scoped(tid) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM client_notifications WHERE {w}"), args).scalar_one()
            items = [N.view(r) for r in conn.execute(text(
                f"SELECT * FROM client_notifications WHERE {w} ORDER BY created_at DESC, notification_id"
                f" LIMIT :lim OFFSET :off"), args).mappings()]
            held = [] if is_client(p) else [x for x in items if x["kind"] == "automation.run_held" and x["subject_type"] == "automation_run"]
            if held:  # Mission 45: the message says the same reason as the page of the run
                from brain_nexus.workflows.automation.store import held_why

                why = held_why(conn, tid, [x["subject_id"] for x in held])
                for x in held:
                    if x["subject_id"] in why:
                        said = why[x["subject_id"]][1]
                        x["detail"] = f"{said[:1].upper()}{said[1:]}"[:500]
        return {"items": items, "total": total}

    def mark_read(self, p: Principal, tenant_id: str, notification_id: str) -> dict[str, Any]:
        tid, b = self._reader(p, tenant_id)
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "a client principal cannot change records")
        import uuid

        try:
            nid = uuid.UUID(notification_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "notification not found") from None
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT * FROM client_notifications WHERE notification_id=:n AND tenant_id=:t"
                                  " FOR UPDATE"), {"n": nid, "t": tid}).mappings().first()
            if r is None or (b is not None and r["brand_id"] not in (None, b)):
                raise ClientError(404, "NOT_FOUND", "notification not found")
            if r["read_at"] is None:
                r = conn.execute(text("UPDATE client_notifications SET read_at=clock_timestamp(), read_by=:a WHERE"
                                      " notification_id=:n RETURNING *"), {"a": p.actor_id, "n": nid}).mappings().one()
            return N.view(r)

    # ---- audit history -----------------------------------------------------------------------------------------
    def audit(self, p: Principal, tenant_id: str, *, limit: int = 50, offset: int = 0,
              action: str | None = None) -> dict[str, Any]:
        tid, b = self._reader(p, tenant_id)
        lim, off = _page(limit, offset)
        where = ["tenant_id=:t", "(CAST(:b AS text) IS NULL OR event->'envelope'->>'brand_id' = :b)"]
        args: dict[str, Any] = {"t": tid, "b": b, "lim": lim, "off": off}
        if action:
            if not ACTION.match(action):
                raise ClientError(422, "VALIDATION_FAILED", "action must be an event type or a prefix ending in '.'")
            if action.endswith("."):
                where.append("starts_with(event->'envelope'->>'event_type', :act)")
            else:
                where.append("event->'envelope'->>'event_type' = :act")
            args["act"] = action
        w = " AND ".join(where)
        with self.db.scoped(tid) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM audit_log WHERE {w}"), args).scalar_one()
            rows = conn.execute(text(
                f"SELECT chain_index, event->'envelope'->>'event_type' AS action, event->'envelope'->>'actor_id' AS"
                f" actor_id, event->'envelope'->>'payload_ref' AS ref, event->'envelope'->>'brand_id' AS brand_id,"
                f" created_at FROM audit_log WHERE {w} ORDER BY chain_index DESC LIMIT :lim OFFSET :off"),
                args).mappings().all()
        items = []
        for r in rows:
            ref = r["ref"] or ""
            st, _, sid = ref.partition(":")
            items.append({"seq": int(r["chain_index"]), "action": r["action"], "actor_id": r["actor_id"],
                          "subject_type": st or None if sid else None, "subject_id": sid or None,
                          "brand_id": r["brand_id"], "created_at": _iso(r["created_at"])})
        return {"items": items, "total": total}

    # ---- media library -----------------------------------------------------------------------------------------
    @staticmethod
    def _file_store() -> Any:
        from brain_nexus.media import s3_store

        root = os.environ.get("BN_MEDIA_STORE_DIR")
        backend = s3_store.selected_backend()
        if not root and backend == "local":
            return None
        try:  # Mission 41 lane B: Cloudinary lists from its credential-free metadata index (no request)
            return s3_store.store_from_env(root, index_only=backend == "cloudinary")
        except Exception:  # noqa: BLE001 - an unconfigured store means "no file-store listing", never an error page
            return None

    def media(self, p: Principal, tenant_id: str, *, brand_id: str | None = None, kind: str | None = None,
              limit: int = 50, offset: int = 0) -> dict[str, Any]:
        tid, b = self._reader(p, tenant_id)
        if kind is not None and kind not in MEDIA_KINDS:
            raise ClientError(422, "VALIDATION_FAILED", "kind must be one of " + ", ".join(MEDIA_KINDS))
        lim, off = _page(limit, offset)
        brands = self._brands(tid, b, brand_id)
        found: dict[tuple[str, str], dict[str, Any]] = {}
        for brand in brands:
            with self.db.scoped(tid, brand) as conn:
                for r in conn.execute(text(
                        "SELECT sha256, kind, mime_type, byte_size, brand_id, created_at, source, synthetic"
                        " FROM media_assets WHERE tenant_id=:t AND brand_id=:b"), {"t": tid, "b": brand}).mappings():
                    found[(brand, r["sha256"])] = {
                        "sha256": r["sha256"], "kind": media_kind(r["kind"], r["mime_type"]), "mime": r["mime_type"],
                        "bytes": int(r["byte_size"]), "brand_id": brand, "created_at": _iso(r["created_at"]),
                        "source": SOURCE_MAP.get(r["source"], "upload"), "synthetic": bool(r["synthetic"]),
                        "run_id": None}
        store = self._file_store()
        if store is not None:
            for brand in brands:
                try:
                    assets = store.list(tid, brand)
                except Exception:  # noqa: BLE001 - unreadable store: registry rows only
                    assets = []
                for a in assets:
                    if (brand, a.sha256) in found:
                        continue
                    created = None
                    meta = getattr(store, "_paths", None)
                    if meta is not None:
                        try:
                            m = meta(tid, brand, a.sha256)[1]
                            created = _iso(datetime.fromtimestamp(m.stat().st_mtime, timezone.utc))
                        except Exception:  # noqa: BLE001
                            created = None
                    found[(brand, a.sha256)] = {
                        "sha256": a.sha256, "kind": media_kind(a.info.kind, a.info.mime_type), "mime": a.info.mime_type,
                        "bytes": a.byte_size,
                        "brand_id": brand, "created_at": created,
                        "source": SOURCE_MAP.get(a.provenance.source, "upload"),
                        "synthetic": bool(a.provenance.synthetic), "run_id": None}
        items = [x for x in found.values() if kind is None or x["kind"] == kind]
        items.sort(key=lambda x: (x["created_at"] or "", x["sha256"]), reverse=True)
        return {"items": items[off:off + lim], "total": len(items)}

    # ---- analytics ---------------------------------------------------------------------------------------------
    def analytics(self, p: Principal, tenant_id: str, *, month: str | None = None) -> dict[str, Any]:
        tid, b = self._reader(p, tenant_id)
        require_analyst(p)
        if month is not None and not MONTH.match(month):
            raise ClientError(422, "VALIDATION_FAILED", "month must be YYYY-MM")
        month = month or datetime.now(timezone.utc).strftime("%Y-%m")
        brands = self._brands(tid, b, None)
        start = f"{month}-01"
        win = "created_at >= CAST(:m AS date) AND created_at < CAST(:m AS date) + interval '1 month'"
        out = []
        with self.db.scoped(tid) as conn:
            for brand in brands:
                a = {"t": tid, "b": brand, "m": start}
                runs = conn.execute(text(
                    f"SELECT count(*) AS total, count(*) FILTER (WHERE status='succeeded') AS succeeded,"
                    f" count(*) FILTER (WHERE status='failed') AS failed,"
                    f" count(*) FILTER (WHERE status IN ('held','awaiting_approval')) AS held,"
                    f" count(*) FILTER (WHERE status IN ('succeeded','held','awaiting_approval')"
                    f" AND detail->'result'->>'run_id' IS NOT NULL) AS packages"
                    f" FROM automation_runs WHERE tenant_id=:t AND brand_id=:b AND {win}"), a).mappings().one()
                appr = conn.execute(text(
                    "SELECT count(*) AS n, count(*) FILTER (WHERE decision='PENDING') AS pending FROM approvals"
                    " WHERE tenant_id=:t AND brand_id=:b"), a).mappings().one()
                prov = conn.execute(text(
                    f"SELECT count(*) AS n, count(*) FILTER (WHERE synthetic OR provider_id='mock') AS mock,"
                    f" count(*) FILTER (WHERE NOT (synthetic OR provider_id='mock')) AS real FROM provider_requests"
                    f" WHERE tenant_id=:t AND brand_id=:b AND {win}"), a).mappings().one()
                has_runs = runs["total"] > 0
                out.append({
                    "brand_id": brand,
                    "runs": {k: (int(runs[k]) if has_runs else None) for k in ("total", "succeeded", "failed",
                                                                              "held")},
                    "content_packages": int(runs["packages"]) if has_runs else None,
                    "approvals_pending": int(appr["pending"]) if appr["n"] else None,
                    "provider_requests": {k: (int(prov[k]) if prov["n"] else None) for k in ("mock", "real")}})

        def total(get) -> int | None:
            vals = [v for v in (get(x) for x in out) if v is not None]
            return sum(vals) if vals else None

        totals = {"runs": {k: total(lambda x, k=k: x["runs"][k]) for k in ("total", "succeeded", "failed", "held")},
                  "content_packages": total(lambda x: x["content_packages"]),
                  "approvals_pending": total(lambda x: x["approvals_pending"]),
                  "provider_requests": {k: total(lambda x, k=k: x["provider_requests"][k]) for k in ("mock",
                                                                                                    "real")}}
        return {"month": month, "brands": out, "totals": totals}

    # ---- effective brand policies ------------------------------------------------------------------------------
    def brand_policies(self, p: Principal, tenant_id: str, brand_id: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if p.scope.brand_id not in (None, brand_id) and not is_platform_admin(p):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        with self.db.scoped(tid, brand_id) as conn:
            client = conn.execute(text("SELECT settings FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            r = conn.execute(text("SELECT settings, version FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                             {"b": brand_id, "t": tid}).mappings().first()
        if client is None or r is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        eff, src = {}, {}
        for k, default in POLICY_DEFAULTS.items():
            bv, cv = r["settings"].get(k), client.get(POLICY_CLIENT_KEYS[k])
            if bv not in (None, ""):
                eff[k], src[k] = bv, "brand"
            elif cv not in (None, ""):
                eff[k], src[k] = cv, "client"
            else:
                eff[k], src[k] = default, "default" if default is not None else "not_set"
        return {"brand_id": brand_id, **eff, "source": src, "brand_version": r["version"],
                "approval_policies": list(APPROVAL_POLICIES),
                "enforcement": {"approval_policy": "ENFORCED"}}  # Mission 39 lane H (core.approval_decision)


__all__ = ["ClientInsights"]
