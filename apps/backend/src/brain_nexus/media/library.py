"""The media library of one client (Mission 43; operator OP-12/OP-13, beyond RC4; sandbox).

Reads ``media_assets`` and its records with paging and filters in the database: where a file is (managed store or local
working storage), how much each brand stores, which files are the same content in several brands, what a file was made
from and into, its retention state, legal hold and use by content, and the uploads that are open or failed.

* Every query runs in the tenant and brand scope of the caller (FORCE RLS); a tenant-wide reader reads brand by brand.
* A size that nothing recorded is ``None`` ("not reported"), never zero.
* ``reconcile_working`` compares records with the files on local storage. It repairs nothing by itself.
* ``purge_local`` physically removes ONE local file: only after ``PURGE_PENDING``, only by a person, never while a legal
  hold exists. The record is written first, the file goes second: when it cannot be removed (somebody has it open), the call
  says so, ``still_stored`` finds it, and the same call removes it later. Every try has its own line in the audit log, with its result.
* A file that is also in the managed store (Cloudinary) goes from both places on a server, under the same rules (Mission 47). The record is written only
  when both are gone. In development that stays the operator command (``cloudinary_ops.purge``).
"""

from __future__ import annotations

import os
import shutil
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.taxonomy import audit_event
from brain_nexus.infra.db import Database
from brain_nexus.media import asset_content, asset_roles, asset_scope, asset_usage, deliverables, media_status
from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry, _iso
from brain_nexus.media.store import AssetNotFound, MediaStoreError

KINDS = ("image", "video", "audio", "document")
SORTS = {"newest": "created_at DESC, asset_id DESC", "largest": "byte_size DESC, asset_id DESC",
         "expiring": "expires_at ASC, asset_id ASC"}
_KIND = ("CASE WHEN x.kind IN ('image', 'video', 'audio') THEN x.kind ELSE 'document' END")
_FINAL = (r"(coalesce(x.asset_role, '') IN (" + ", ".join(f"'{r}'" for r in sorted(asset_roles.FINAL_ROLES)) + ")"
          r" OR coalesce(x.asset_role, '') ~ '^(slide_[0-9]{1,3}|thumbnail_[0-9]{1,3}x[0-9]{1,3})$')")
SORTS["finished"] = f"{_FINAL} DESC, created_at DESC, asset_id DESC"  # what a person looks for first
_BASE = "FROM (" + MediaAssetRegistry._SELECT + " WHERE a.tenant_id = :t AND a.brand_id = :b) x"
_STATE = "coalesce(x.state, 'ACTIVE')"
_MANAGED = "x.storage_object IS NOT NULL"


def _tier(a: dict[str, Any]) -> str:
    return "MANAGED" if a["storage_object"] else "WORKING"


REMOVED, NOT_REMOVED = "media_asset.file_removed", "media_asset.file_not_removed"


def still_stored(store: Any, tenant: str, brand: str, sha: str) -> bool | None:
    """A working file whose record says "purged" and which is still there: its removal is not finished. ``None``: the storage did not answer."""
    try:
        return bool(getattr(store, "working", store).left(tenant, brand, sha))
    except (OSError, MediaStoreError):
        return None


class MediaLibrary:
    def __init__(self, db: Database):
        self.db, self.registry = db, MediaAssetRegistry(db)

    # ---- the list ------------------------------------------------------------------------------------------------
    def list(self, tenant: str, brand: str, *, kind: str | None = None, state: str | None = None, tier: str | None = None,
             final: bool | None = None, held: bool | None = None, origin: str | None = None, release: str | None = None,
             q: str | None = None, sort: str = "newest", property_id: str | None = None, unnamed: bool | None = None,
             limit: int = 25, offset: int = 0) -> dict[str, Any]:
        where, args = ["true"], {"t": tenant, "b": brand}
        if kind:
            where.append(f"{_KIND} = :kind")
            args["kind"] = kind
        if state:
            where.append(f"{_STATE} = :state")
            args["state"] = state
        if tier:
            where.append(_MANAGED if tier == "MANAGED" else f"NOT ({_MANAGED})")
        if final is not None:
            where.append(_FINAL if final else f"NOT {_FINAL}")
        if property_id:
            where.append("x.made_for->>'property_id' = :prop")
            args["prop"] = property_id
        if unnamed is not None:
            where.append(f"x.made_for IS {'' if unnamed else 'NOT '}NULL")
        if held is not None:
            where.append("x.on_hold" if held else "NOT x.on_hold")
        if q:
            where.append("(position(lower(:q) IN lower(x.label)) > 0 OR starts_with(x.sha256, lower(:q))"
                         " OR x.sha256 = ANY(:titled))")
            args["q"] = q.strip()
        cond = " AND ".join(where)
        with self.db.scoped(tenant, brand) as conn:
            if q:
                args["titled"] = asset_content.files_of_title(conn, tenant, brand, args["q"])
            if origin or release:  # both are derived from the records of all sources, so the matching files are judged first
                shas = conn.execute(text(f"SELECT x.sha256 {_BASE} WHERE {cond}"), args).scalars().all()
                args["kept"] = [s for s, m in media_status.of(conn, tenant, brand, shas).items()
                                if origin in (None, m["origin"]) and release in (None, m["release"])]
                cond += " AND x.sha256 = ANY(:kept)"
            total = conn.execute(text(f"SELECT count(*) {_BASE} WHERE {cond}"), args).scalar_one()
            rows = conn.execute(text(f"SELECT x.* {_BASE} WHERE {cond} ORDER BY {SORTS[sort]} LIMIT :l OFFSET :o"),
                                {**args, "l": limit, "o": offset}).mappings().all()
            items = [self.registry._view(r) for r in rows]
            shas = [a["sha256"] for a in items]
            used = asset_usage.in_use(conn, tenant, shas)
            content = asset_content.content_of(conn, tenant, brand, shas)
            kinds = media_status.of(conn, tenant, brand, shas)
            tasks = {r["sha256"]: deliverables._view(r) for r in conn.execute(text(
                "SELECT * FROM media_upload_tasks WHERE tenant_id=:t AND brand_id=:b AND sha256 = ANY(:s)"),
                {"t": tenant, "b": brand, "s": shas}).mappings()}
        return {"items": [self._item(a, used.get(a["sha256"]), tasks.get(a["sha256"]), content.get(a["sha256"]),
                                     kinds.get(a["sha256"])) for a in items],
                "total": int(total), "limit": limit, "offset": offset}

    @staticmethod
    def _item(a: dict[str, Any], used: list[dict[str, Any]] | None, task: dict[str, Any] | None,
              content: dict[str, Any] | None = None, status: dict[str, Any] | None = None) -> dict[str, Any]:
        keep = ("asset_id", "sha256", "brand_id", "mime_type", "byte_size", "width", "height", "duration_ms", "label",
                "source", "license_status", "synthetic", "rights_status", "retention_days", "expires_at",
                "expired_by_date", "state", "registered_by", "created_at", "asset_role", "on_hold", "made_for")
        return {**{k: a[k] for k in keep}, "kind": a["kind"] if a["kind"] in KINDS else "document", "tier": _tier(a),
                "final_deliverable": asset_roles.is_final(a["asset_role"]), "in_use": bool(used),
                "in_use_reason": used[0]["reason"] if used else None, "upload": task, "content": content, "media_status": status}

    # ---- usage ---------------------------------------------------------------------------------------------------
    def usage(self, tenant: str, brands: list[tuple[str, str]]) -> dict[str, Any]:
        """Stored files and bytes per brand. Purged files are not counted; files waiting for a purge still are."""
        from brain_nexus.media.cloudinary_ops import usage_summary

        out = []
        for b, name in brands:
            with self.db.scoped(tenant, b) as conn:
                rows = conn.execute(text(
                    f"SELECT {_MANAGED} AS managed, {_KIND} AS kind, {_STATE} AS state, x.on_hold AS held, x.made_for IS NULL AS unnamed, count(*) AS n,"
                    f" sum(x.byte_size) AS bytes {_BASE} GROUP BY 1, 2, 3, 4, 5"), {"t": tenant, "b": b}).mappings().all()
                cld = usage_summary(conn, tenant, b)
                tasks = dict(conn.execute(text("SELECT state, count(*) FROM media_upload_tasks WHERE tenant_id=:t AND"
                                               " brand_id=:b GROUP BY state"), {"t": tenant, "b": b}).all())
            live = [r for r in rows if r["state"] != "PURGED"]

            def part(sel: list[Any]) -> dict[str, Any]:
                return {"files": int(sum(r["n"] for r in sel)),
                        "bytes": int(sum(r["bytes"] for r in sel)) if sel else None}

            recorded = any(cld[k] for k in ("uploads", "uploads_uncertain", "deliveries", "stored_objects", "purges"))
            out.append({"brand_id": b, "brand_name": name, "total": part(live),
                        "managed": part([r for r in live if r["managed"]]),
                        "working": part([r for r in live if not r["managed"]]),
                        "by_kind": [{"kind": k, **part([r for r in live if r["kind"] == k])} for k in KINDS
                                    if any(r["kind"] == k for r in live)],
                        "by_state": [{"state": s, **part([r for r in rows if r["state"] == s])}
                                     for s in ("ACTIVE", "SOFT_DELETED", "EXPIRED", "PURGE_PENDING", "PURGED")
                                     if any(r["state"] == s for r in rows)],
                        "on_hold": int(sum(r["n"] for r in rows if r["held"])), "unnamed": int(sum(r["n"] for r in live if r["unnamed"])),
                        "uploads_open": int(sum(tasks.get(s, 0) for s in ("QUEUED", "FAILED", "UNCERTAIN"))),
                        "uploads_failed": int(tasks.get("FAILED", 0) + tasks.get("UNCERTAIN", 0)),
                        "managed_usage": cld if recorded else None})

        def add(key: str) -> dict[str, Any]:
            vals = [x[key]["bytes"] for x in out if x[key]["bytes"] is not None]
            return {"files": sum(x[key]["files"] for x in out), "bytes": sum(vals) if vals else None}

        return {"brands": out, "total": add("total"), "managed": add("managed"), "working": add("working")}

    # ---- duplicates ----------------------------------------------------------------------------------------------
    def duplicates(self, tenant: str, brands: list[tuple[str, str]], *, limit: int = 25, offset: int = 0
                   ) -> dict[str, Any]:
        """The same bytes stored in several brands of the client. Inside one brand the store keeps one copy of a content
        hash (a second upload answers with the first file), so there a duplicate cannot exist."""
        found: dict[str, list[dict[str, Any]]] = {}
        for b, name in brands if len(brands) > 1 else ():
            with self.db.scoped(tenant, b) as conn:
                for r in conn.execute(text(f"SELECT x.sha256, x.label, x.byte_size, x.asset_role, x.created_at,"
                                           f" {_KIND} AS kind {_BASE} WHERE {_STATE} <> 'PURGED'"),
                                      {"t": tenant, "b": b}).mappings():
                    found.setdefault(r["sha256"], []).append(
                        {"brand_id": b, "brand_name": name, "label": r["label"], "asset_role": r["asset_role"],
                         "created_at": _iso(r["created_at"]), "byte_size": int(r["byte_size"]), "kind": r["kind"]})
        groups = [{"sha256": s, "kind": c[0]["kind"], "byte_size": c[0]["byte_size"], "copies": c,
                   "extra_bytes": c[0]["byte_size"] * (len(c) - 1)} for s, c in found.items() if len(c) > 1]
        groups.sort(key=lambda g: (-g["extra_bytes"], g["sha256"]))
        return {"items": groups[offset:offset + limit], "total": len(groups), "limit": limit, "offset": offset,
                "extra_bytes": sum(g["extra_bytes"] for g in groups) if groups else None,
                "brands_compared": len(brands)}

    # ---- one asset -----------------------------------------------------------------------------------------------
    def detail(self, tenant: str, brand: str, sha: str) -> dict[str, Any]:
        a = self.registry.get(tenant, brand, sha)
        if a is None:
            raise LifecycleError(404, "NOT_FOUND", "asset is not registered in this brand")
        from brain_nexus.media import rights_records

        with self.db.scoped(tenant, brand) as conn:
            used = asset_usage.in_use(conn, tenant, [sha]).get(sha) or []
            task = conn.execute(text("SELECT * FROM media_upload_tasks WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"),
                                {"t": tenant, "b": brand, "s": sha}).mappings().first()
            holds = [{"action": r["action"], "reason": r["reason"], "actor_id": r["actor_id"],
                      "created_at": _iso(r["created_at"])} for r in conn.execute(text(
                          "SELECT * FROM media_asset_holds WHERE asset_id=:a ORDER BY seq DESC LIMIT 50"),
                          {"a": uuid.UUID(a["asset_id"])}).mappings()]
            parents = [x for x in (a["provenance"] or {}).get("derived_from") or [] if isinstance(x, str)][:50]
            made_from = self._short(conn, tenant, brand, "a.sha256 = ANY(:s)", parents) if parents else []
            made_into = self._short(conn, tenant, brand, "a.provenance->'derived_from' ? :s", sha)
            eff = rights_records.effective(conn, tenant, brand, sha)
            versions = self._versions(conn, tenant, brand, sha)
            content = asset_content.content_of(conn, tenant, brand, [sha]).get(sha)
            kind = media_status.of(conn, tenant, brand, [sha]).get(sha)
            removals = [] if a["state"] != "PURGED" else [
                {"removed": r["event"]["envelope"]["event_type"] == REMOVED, "actor_id": r["event"]["envelope"]["actor_id"], "why": r["event"]["detail"].get("why"),
                 "created_at": _iso(r["created_at"])} for r in conn.execute(text(
                     "SELECT event, created_at FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' = ANY(:e) AND"
                     " event->'envelope'->>'correlation_id' = :c ORDER BY chain_index DESC LIMIT 50"),
                     {"t": tenant, "e": [REMOVED, NOT_REMOVED], "c": f"file:{a['asset_id']}"}).mappings()]
            made_by = asset_content.execution_of(conn, tenant, brand, sha, content)
            places = [{"property_id": r[0], "name": r[1], "kind": r[2]} for r in conn.execute(text("SELECT property_id, coalesce(name, slug), kind FROM properties WHERE tenant_id=:t AND"
                                                                                     " brand_id=:b AND status <> 'archived' ORDER BY 2, 1"), {"t": tenant, "b": brand})]
        known = {x["sha256"] for x in made_from}
        return {**self._item(a, used, deliverables._view(task) if task else None, content, kind), "made_by": made_by, "properties": places,
                "provenance": a["provenance"],
                "storage_object": a["storage_object"], "used_by": used, "holds": holds,
                "removals": removals, "removed_at": next((x["created_at"] for x in removals if x["removed"]), None),
                "history": self.registry.history(tenant, brand, sha), "made_from": made_from, "made_into": made_into,
                "made_from_unregistered": sorted(set(parents) - known), "versions": versions, "rights": {
                    k: eff[k] for k in ("status", "uses", "expires_at", "reasons")}}

    def name(self, tenant: str, brand: str, sha: str, property_id: str | None, *, actor_id: str, actor_human: bool) -> None:
        """A person says for which page or channel the file is; ``None``: for the whole brand."""
        if not actor_human:
            raise LifecycleError(403, "HUMAN_REQUIRED", "a person says for what a file is")
        a = self.registry.get(tenant, brand, sha)
        if a is None:
            raise LifecycleError(404, "NOT_FOUND", "asset is not registered in this brand")
        with self.db.scoped(tenant, brand) as conn:
            if property_id is not None and not asset_scope.is_open(conn, tenant, brand, property_id):
                raise LifecycleError(404, "PROPERTY_NOT_FOUND", "this brand has no such page or channel")
            asset_scope.name(conn, tenant, brand, a["asset_id"], property_id, by=actor_id)

    def shown_to_clients(self, tenant: str, brand: str, run_id: str) -> bool:
        """The sandbox test of a workflow draft is internal work (Mission 44)."""
        with self.db.scoped(tenant, brand) as conn:
            return bool(conn.execute(text(
                "SELECT NOT (objective ? 'test' OR coalesce(objective->>'test_run', '') = 'true') FROM brain_executions"
                " WHERE tenant_id = :t AND execution_id::text = :r"), {"t": tenant, "r": run_id}).scalar())

    @staticmethod
    def _short(conn: Any, tenant: str, brand: str, cond: str, val: Any) -> list[dict[str, Any]]:
        return [{"sha256": r["sha256"], "label": r["label"], "asset_role": r["asset_role"], "source": r["source"],
                 "created_at": _iso(r["created_at"])} for r in conn.execute(text(
                     "SELECT a.sha256, a.label, a.asset_role, a.source, a.created_at FROM media_assets a WHERE"
                     f" a.tenant_id=:t AND a.brand_id=:b AND {cond} ORDER BY a.created_at DESC LIMIT 50"),
                     {"t": tenant, "b": brand, "s": val}).mappings()]

    @staticmethod
    def _versions(conn: Any, tenant: str, brand: str, sha: str) -> list[dict[str, Any]]:
        """The same file (by role) in the other versions of the content it belongs to: the original production run and
        its regenerations, oldest first. Empty for a file no production run lists."""
        rows = conn.execute(text("""
            WITH RECURSIVE hit AS (
              SELECT DISTINCT e.execution_id, m->>'role' AS role FROM brain_executions e
                CROSS JOIN LATERAL jsonb_path_query(e.result, '$.stages[*].media[*]') m
               WHERE e.tenant_id=:t AND e.brand_id=:b AND e.objective->>'kind' = 'production_run_b9c'
                 AND m->>'asset_sha256' = :s
            ), fam AS (
              SELECT execution_id AS run FROM hit
              UNION
              SELECT CASE WHEN r.new_run_id = fam.run THEN r.source_run_id ELSE r.new_run_id END FROM fam
                JOIN content_revisions r ON r.kind IN ('regeneration', 'manual_edit') AND fam.run IN (r.new_run_id, r.source_run_id)
            )
            SELECT DISTINCT e.execution_id, e.created_at, m->>'asset_sha256' AS sha, m->>'role' AS role
              FROM fam JOIN brain_executions e ON e.execution_id = fam.run AND e.tenant_id=:t AND e.brand_id=:b
              CROSS JOIN LATERAL jsonb_path_query(e.result, '$.stages[*].media[*]') m
             WHERE m->>'role' IN (SELECT role FROM hit) AND m->>'asset_sha256' IS NOT NULL
             ORDER BY e.created_at, sha LIMIT 100"""), {"t": tenant, "b": brand, "s": sha}).mappings().all()
        order = {r: i for i, r in enumerate(dict.fromkeys(str(x["execution_id"]) for x in rows), 1)}
        return [{"version": order[str(r["execution_id"])], "production_run_id": str(r["execution_id"]),
                 "sha256": r["sha"], "asset_role": r["role"], "created_at": _iso(r["created_at"]),
                 "current": r["sha"] == sha} for r in rows]

    # ---- legal hold ------------------------------------------------------------------------------------------------
    def hold(self, tenant: str, brand: str, sha: str, action: str, *, reason: str, actor_id: str,
             actor_human: bool) -> None:
        a = self.registry.get(tenant, brand, sha)
        if a is None:
            raise LifecycleError(404, "NOT_FOUND", "asset is not registered in this brand")
        if not actor_human:
            raise LifecycleError(403, "HUMAN_REQUIRED", "a person places or releases a legal hold")
        if a["on_hold"] == (action == "PLACE"):
            raise LifecycleError(409, "HOLD_UNCHANGED", "the asset is already on legal hold" if a["on_hold"] else
                                 "the asset is not on legal hold")
        if action == "PLACE" and a["state"] == "PURGED":
            raise LifecycleError(409, "ILLEGAL_TRANSITION", "the file was purged")
        try:
            with self.db.scoped(tenant, brand) as conn:
                conn.execute(text(
                    "INSERT INTO media_asset_holds (hold_event_id, asset_id, tenant_id, brand_id, action, reason,"
                    " actor_id, actor_human) VALUES (:h, :a, :t, :b, :ac, :r, :by, :hu)"),
                    {"h": uuid.uuid4(), "a": uuid.UUID(a["asset_id"]), "t": tenant, "b": brand, "ac": action,
                     "r": reason.strip()[:500], "by": actor_id[:200], "hu": actor_human})
        except DBAPIError as e:  # the trigger decided a concurrent change
            raise LifecycleError(409, "HOLD_UNCHANGED", "the hold was changed by another request") from e

    # ---- uploads -------------------------------------------------------------------------------------------------
    def uploads(self, tenant: str, brand: str, *, state: str | None = None, limit: int = 25, offset: int = 0
                ) -> dict[str, Any]:
        args = {"t": tenant, "b": brand, "s": state, "l": limit, "o": offset}
        cond = "tenant_id=:t AND brand_id=:b AND (CAST(:s AS text) IS NULL OR state = :s)"
        with self.db.scoped(tenant, brand) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM media_upload_tasks WHERE {cond}"), args).scalar_one()
            rows = conn.execute(text(f"SELECT * FROM media_upload_tasks WHERE {cond} ORDER BY (state = 'STORED'),"
                                     " updated_at DESC, task_id LIMIT :l OFFSET :o"), args).mappings().all()
        return {"items": [deliverables._view(r) for r in rows], "total": int(total), "limit": limit, "offset": offset}

    # ---- records against files -----------------------------------------------------------------------------------
    def reconcile_working(self, store: Any, tenant: str, brand: str) -> dict[str, Any]:
        """Records without a file and files without a record on the working storage. Report only. For a managed object
        without a working copy this proves nothing: its check is the operator command ``cloudinary reconcile``."""
        with self.db.scoped(tenant, brand) as conn:
            rows = conn.execute(text(f"SELECT x.sha256, x.label, {_STATE} AS state, {_MANAGED} AS managed {_BASE}"),
                                {"t": tenant, "b": brand}).mappings().all()
        working = getattr(store, "working", store)
        have = {a.sha256: a for a in working.list(tenant, brand)}
        known = {r["sha256"] for r in rows}
        missing = [r for r in rows if r["state"] != "PURGED" and not r["managed"] and r["sha256"] not in have]
        extra = [a for s, a in have.items() if s not in known]
        return {"records": len(rows), "files": len(have),
                "missing_files": [{"sha256": r["sha256"], "label": r["label"]} for r in missing[:100]],
                "missing_files_total": len(missing),
                "unregistered_files": [{"sha256": a.sha256, "label": a.label} for a in extra[:100]],
                "unregistered_files_total": len(extra), "managed_not_checked": sum(1 for r in rows if r["managed"]),
                "managed_state": "NOT_ASKED", "managed_files": 0, "managed_missing": [], "managed_missing_total": 0, "managed_unregistered_total": 0,
                "managed_different_total": 0, "repairs_made": 0}

    def reconcile_managed(self, store: Any, tenant: str, brand: str) -> dict[str, Any]:
        """What the managed store of a server lists for this brand against the records (Mission 47). Report only; empty where nobody can ask."""
        from brain_nexus.media import cloudinary_ops, cloudinary_store

        if not (deliverables.managed(store) and cloudinary_store.on_server()):
            return {}
        try:
            r = cloudinary_ops.reconcile(self.db, store, tenant, brand)
        except MediaStoreError:
            return {"managed_state": "NOT_REACHED"}
        names = {k["sha256"]: k["label"] for k in cloudinary_ops.db_objects(self.db, tenant, brand)}
        return {"managed_state": "PARTLY" if r["listing_truncated"] else "COMPARED", "managed_not_checked": 0, "managed_files": r["listed"],
                "managed_missing": [{"sha256": x["sha256"], "label": names.get(x["sha256"], "")} for x in r["missing"][:100]],
                "managed_missing_total": len(r["missing"]), "managed_unregistered_total": len(r["orphaned"]) + len(r["purge_incomplete"]),
                "managed_different_total": len(r["mismatched"])}

    def register_found(self, store: Any, tenant: str, brand: str, *, actor_id: str, actor_human: bool) -> int:
        """Record the files of this brand that are on the storage without a record (an interrupted registration). The
        provenance is the one written with the file; a real file is registered by a person only (database rule)."""
        from brain_nexus.media import media_jobs as mj

        if not actor_human:
            raise LifecycleError(403, "HUMAN_REQUIRED", "a person registers found files")
        with self.db.scoped(tenant, brand) as conn:
            known = set(conn.execute(text("SELECT sha256 FROM media_assets WHERE tenant_id=:t AND brand_id=:b"),
                                     {"t": tenant, "b": brand}).scalars())
        shas = [a.sha256 for a in store.list(tenant, brand) if a.sha256 not in known]
        return mj.register_outputs(self.db, store, tenant, brand, shas, actor_id=actor_id, actor_human=True)

    def _purge_both(self, settings: Any, store: Any, tenant: str, brand: str, sha: str, a: dict[str, Any], *, actor_id: str, reason: str) -> dict[str, Any]:
        """The record, the managed copy and the file on the disk, or none of it: after a break the same request does the rest."""
        from brain_nexus.media.cloudinary_store import on_server

        if not deliverables.managed(store):
            raise LifecycleError(409, "MANAGED_OBJECT", "This file is also in the managed store, and the store is switched off. Switch it on, then remove the file.")
        if not on_server():
            raise LifecycleError(409, "MANAGED_OBJECT", "a file in the managed store is purged only by the operator command (./dev.sh cloudinary purge)")
        if a["state"] != "PURGE_PENDING":
            raise LifecycleError(409, "ILLEGAL_TRANSITION", f"purge needs PURGE_PENDING (state {a['state']})")
        why = None
        try:
            with self.db.scoped(tenant, brand) as conn:  # the guard refuses here, before anything is removed; its lock keeps a new hold waiting
                self.registry._event(conn, uuid.UUID(a["asset_id"]), tenant, brand, "PURGED", "PURGED", actor_id, True, reason)
                store.purge_object(tenant, brand, sha, a["storage_object"])
                store.working.delete(tenant, brand, sha)
                if still_stored(store, tenant, brand, sha) is not False:
                    raise OSError("still there")
        except DBAPIError as e:
            raise LifecycleError(409, "LEGAL_HOLD" if self.registry.on_hold(tenant, brand, sha) else "ILLEGAL_TRANSITION", "the file is on hold or its state has changed; look at it again") from e
        except (OSError, MediaStoreError) as e:
            why = str(getattr(e, "code", None) or type(e).__name__)
        with self.db.scoped(tenant, brand) as conn:
            audit_event(conn, settings, tenant=tenant, brand=brand, actor=actor_id, event_type=NOT_REMOVED if why else REMOVED, ref=f"file:{a['asset_id']}",
                        detail={"sha256": sha, "reason": reason[:300], "managed_store": True, **({"why": why} if why else {})}, ok=not why)
        if why:
            raise LifecycleError(503, "FILE_NOT_REMOVED", "The file could not be removed from both places. Nobody can open it here any more. Remove it again in a moment.")
        out = self.registry.get(tenant, brand, sha)
        assert out is not None
        return out

    def purge_local(self, settings: Any, store: Any, tenant: str, brand: str, sha: str, *, actor_id: str, actor_human: bool,
                    reason: str) -> dict[str, Any]:
        a = self.registry.get(tenant, brand, sha)
        if a is None:
            raise LifecycleError(404, "NOT_FOUND", "asset is not registered in this brand")
        if not actor_human:
            raise LifecycleError(403, "HUMAN_REQUIRED", "a person purges a file")
        if a["storage_object"] or a["backend"] == "cloudinary":
            return self._purge_both(settings, store, tenant, brand, sha, a, actor_id=actor_id, reason=reason)
        if a["on_hold"]:
            raise LifecycleError(409, "LEGAL_HOLD", "the asset is on legal hold")
        if a["state"] == "PURGED" and still_stored(store, tenant, brand, sha) is not False:
            out = a  # recorded before, but the file could not be removed then: only the file is left to do
        elif a["state"] != "PURGE_PENDING":
            raise LifecycleError(409, "ILLEGAL_TRANSITION", f"purge needs PURGE_PENDING (state {a['state']})")
        else:
            # the event first: the guard decides under its lock, so a hold placed meanwhile keeps the file
            out = self.registry.record_purged(tenant, brand, sha, actor_id=actor_id, reason=reason)
        why = "it was still there afterwards"
        try:
            getattr(store, "working", store).delete(tenant, brand, sha)
        except (OSError, MediaStoreError) as e:  # what counts is whether it is gone; the text of the error may name a folder of the server
            why = "another program had it open, or the server may not remove it" if isinstance(e, PermissionError) else f"the storage refused it ({type(e).__name__})"
        left = still_stored(store, tenant, brand, sha) is not False  # not known to be gone is not gone
        with self.db.scoped(tenant, brand) as conn:
            audit_event(conn, settings, tenant=tenant, brand=brand, actor=actor_id, event_type=NOT_REMOVED if left else REMOVED, ref=f"file:{a['asset_id']}",
                        detail={"sha256": sha, "reason": reason[:300], **({"why": why} if left else {})}, ok=not left)
        if left:
            raise LifecycleError(503, "FILE_NOT_REMOVED", "The file could not be removed; another program may have it open, or the storage does not answer. It is still stored, and nobody"
                                                          " can open it here any more. Remove it again in a moment.")
        return out


# ---- the store itself -------------------------------------------------------------------------------------------------
def store_health(build: Any, tenant: str) -> dict[str, Any]:
    """Is the configured storage usable now? Local checks and database records only: no provider is called, so a managed
    store is reported as AUTHORIZED or REFUSED, never as "reachable"."""
    from brain_nexus.media import s3_store

    backend = s3_store.selected_backend()
    out: dict[str, Any] = {"backend": backend, "managed_provider": "cloudinary" if backend == "cloudinary" else None,
                           "managed_state": "NOT_SELECTED" if backend != "cloudinary" else "REFUSED",
                           "managed_uploads": "NOT_SELECTED" if backend != "cloudinary" else "REFUSED", "codes": [],
                           "working_state": "UNAVAILABLE", "free_bytes": None, "provider_contacted": False}
    root = (os.environ.get("BN_MEDIA_STORE_DIR") or "").strip()
    store = None
    try:
        store = build()
    except Exception as e:  # noqa: BLE001 - any refusal is a state here; codes only, never a value
        codes = (getattr(e, "details", None) or {}).get("codes") if isinstance(getattr(e, "details", None), dict) else None
        out["codes"] = sorted(set(codes or getattr(e, "codes", None) or [getattr(e, "code", type(e).__name__)]))
    if backend == "s3":
        out["working_state"] = "AVAILABLE" if store is not None else "UNAVAILABLE"
        return out
    if store is not None and deliverables.managed(store):
        from brain_nexus.media.cloudinary_store import CloudinaryError

        out["managed_state"] = "AUTHORIZED"
        try:
            store.gov.require(tenant, "write")
            out["managed_uploads"] = "AUTHORIZED"
        except CloudinaryError as e:
            out["codes"] = sorted(set(e.codes or (e.code,)))
    if root and os.path.isdir(root) and os.access(root, os.W_OK):
        out["working_state"] = "AVAILABLE"
        try:
            out["free_bytes"] = shutil.disk_usage(root).free
        except OSError:
            pass
    elif root and not os.path.exists(root):
        out["working_state"] = "NOT_CREATED"  # made with the first stored file
    return out


__all__ = ["KINDS", "SORTS", "AssetNotFound", "MediaLibrary", "still_stored", "store_health"]
