"""What goes to the managed media store, and what happened to it (Mission 43, D5; operator OP-12, beyond RC4; sandbox).

``media_upload_tasks`` (0048) holds one row per asset that is to be kept in the managed store:

* a FINAL DELIVERABLE (``asset_roles``) of approved content (``sync_approved``) or of a finished benchmark stage;
* a REUSABLE ASSET a person chose in the media library (``mark_reusable``). A real (non-synthetic) asset needs rights
  that a human cleared; a synthetic one is stored with its synthetic label.

``run`` uploads the open tasks through ``TieredStore.promote``: one asset, one provider upload, one GO request. A failure
is recorded on its task and never undoes the work that made the asset; the next ``run`` tries the retryable ones again.
An upload whose outcome is unknown stays UNCERTAIN: the store looks the object up before it sends the bytes again.
On a server ``resume`` does all of this by itself for every finished real piece, approved or still waiting for its approval (``start_resume``,
in the API: the only program that uploads there). The copy is private; storing it approves nothing.
Every authorization is the managed store's own (tenant allow-list, activation records, GO, kill switch). Without a
managed store selected there is nothing to upload and no task is made: the local copy is the stored copy.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.media import asset_roles
from brain_nexus.media.store import AssetCorrupted, AssetNotFound, MediaStoreError

REASONS = ("FINAL_DELIVERABLE", "REUSABLE_ASSET")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")  # a bare file or pipeline name, never a path
MAX_RUN = 25  # uploads of one request; the rest stay queued and are reported


class DeliverableError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def managed(store: Any) -> bool:
    return getattr(store, "backend", None) == "cloudinary" and hasattr(store, "promote")


def _view(r: Any) -> dict[str, Any]:
    from brain_nexus.media.lifecycle import _iso

    return {"task_id": str(r["task_id"]), "brand_id": r["brand_id"], "sha256": r["sha256"], "asset_role": r["asset_role"],
            "reason": r["reason"], "source_ref": r["source_ref"], "state": r["state"], "attempts": int(r["attempts"]),
            "retryable": bool(r["retryable"]), "last_code": r["last_code"], "requested_by": r["requested_by"],
            "created_at": _iso(r["created_at"]), "updated_at": _iso(r["updated_at"]), "stored_at": _iso(r["stored_at"])}


def enqueue(db: Any, tenant_id: str, brand_id: str, items: list[tuple[str, str | None]], *, reason: str,
            source_ref: str, actor_id: str, actor_human: bool) -> int:
    """Queue registered assets that have no managed copy yet. Idempotent per asset. Returns the number of new tasks."""
    if reason not in REASONS:
        raise ValueError(reason)
    n = 0
    with db.scoped(tenant_id, brand_id) as conn:
        for sha, role in dict(items).items():
            n += conn.execute(text(
                "INSERT INTO media_upload_tasks (task_id, tenant_id, brand_id, sha256, asset_role, reason, source_ref,"
                " requested_by, requested_human) SELECT :id, a.tenant_id, a.brand_id, a.sha256, CAST(:role AS text), :why,"
                " :src, :by, :hu FROM media_assets a WHERE a.tenant_id=:t AND a.brand_id=:b AND a.sha256=:s AND NOT EXISTS"
                " (SELECT 1 FROM media_storage_objects o WHERE o.asset_id = a.asset_id)"
                " ON CONFLICT (tenant_id, brand_id, sha256) DO NOTHING"),
                {"id": uuid.uuid4(), "t": tenant_id, "b": brand_id, "s": sha, "role": asset_roles.clean(role),
                 "why": reason, "src": source_ref[:200], "by": actor_id[:200], "hu": actor_human}).rowcount
    return n


def approved_finals(db: Any, tenant_id: str, brand_id: str, *, approval_id: str | None = None, waiting: bool = False) -> list[dict[str, Any]]:
    """Final deliverables of the brand's approved (GO) content that have neither a managed copy nor an upload task. ``waiting``: of the last
    ``FINISHED_DAYS`` days, and also the real files of a finished piece that nobody has decided about yet."""
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT m.item->>'sha' AS sha, m.item->>'role' AS role, e.execution_id FROM brain_executions e
              JOIN approvals ap ON ap.tenant_id = e.tenant_id AND (ap.decision = 'GO' OR (:w AND ap.decision = 'PENDING'))
                               AND ap.approval_id::text = e.result->'state'->>'approval_id'
              CROSS JOIN LATERAL (
                SELECT jsonb_build_object('sha', x->>'asset_sha256', 'role', x->>'role') AS item
                  FROM jsonb_path_query(e.result, '$.stages[*].media[*]') x
                UNION
                SELECT jsonb_build_object('sha', x->>'sha256', 'role', x->>'role')
                  FROM jsonb_path_query(e.result, '$.state.package.files[*]') x) m
              JOIN media_assets a ON a.tenant_id = e.tenant_id AND a.brand_id = e.brand_id AND a.sha256 = m.item->>'sha'
             WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c'
               AND (CAST(:a AS text) IS NULL OR ap.approval_id::text = :a) AND (ap.decision = 'GO' OR NOT a.synthetic)
               AND (NOT :w OR e.created_at > clock_timestamp() - make_interval(days => :days))
               AND NOT EXISTS (SELECT 1 FROM media_storage_objects o WHERE o.asset_id = a.asset_id)
               AND NOT EXISTS (SELECT 1 FROM media_upload_tasks k WHERE k.tenant_id = a.tenant_id
                               AND k.brand_id = a.brand_id AND k.sha256 = a.sha256)"""),
            {"t": tenant_id, "b": brand_id, "a": approval_id, "w": waiting, "days": FINISHED_DAYS}).mappings().all()
    return [{"sha256": r["sha"], "role": r["role"], "production_run_id": str(r["execution_id"])} for r in rows
            if asset_roles.is_final(asset_roles.clean(r["role"]))]


def collect_approved(db: Any, store: Any, tenant_id: str, brand_id: str, *, actor_id: str, actor_human: bool,
                     approval_id: str | None = None) -> dict[str, Any]:
    """Bring the final deliverables of approved content into the media library: a production run keeps its files in its
    own artifact folder, so the finished video or image was in no store and in no ``media_assets`` row. Each file is
    read from the run, verified against the recorded hash, stored (working tier) and registered with its role.

    Only synthetic files are collected here. A real (non-synthetic) file that is not registered has no provenance record
    to register it with, and none is invented: it is reported as ``unregistered_real``."""
    from brain_nexus.agents.central_brain.production_b9c import runs_dir
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media.rights import Provenance

    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text("""
            SELECT e.execution_id, e.objective->>'pipeline' AS pipeline, x->>'asset_sha256' AS sha, x->>'role' AS role,
                   x->>'file' AS file, coalesce(x->>'synthetic', 'true') AS synthetic
              FROM brain_executions e
              JOIN approvals ap ON ap.tenant_id = e.tenant_id AND ap.decision = 'GO'
                               AND ap.approval_id::text = e.result->'state'->>'approval_id'
              CROSS JOIN LATERAL jsonb_path_query(e.result, '$.stages[*].media[*]') x
             WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c'
               AND (CAST(:a AS text) IS NULL OR ap.approval_id::text = :a)
               AND NOT EXISTS (SELECT 1 FROM media_assets a WHERE a.tenant_id = e.tenant_id AND a.brand_id = e.brand_id
                               AND a.sha256 = x->>'asset_sha256')"""),
            {"t": tenant_id, "b": brand_id, "a": approval_id}).mappings().all()
    collected, real, seen = 0, [], set()
    for r in rows:
        sha, role = r["sha"], asset_roles.clean(r["role"])
        if not sha or sha in seen or not asset_roles.is_final(role):
            continue
        if r["synthetic"] != "true":
            real.append(sha)
            seen.add(sha)
            continue
        name, pipe = r["file"], r["pipeline"]
        if not (name and pipe and _NAME.match(name) and _NAME.match(pipe)):
            continue  # another record of the same file may name it
        root = (runs_dir() / str(r["execution_id"]) / pipe / "artifacts" / "media").resolve()
        path = (root / name).resolve()
        if path.parent != root or not path.is_file():
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            continue
        rec = store.put(tenant_id, brand_id, data, Provenance(source="synthetic", license_status="SYNTHETIC",
                                                              synthetic=True, recorded_by=actor_id[:120]),
                        label=f"{role} of production run {str(r['execution_id'])[:8]} (SYNTHETIC)")
        mj.register_outputs(db, store, tenant_id, brand_id, [rec.sha256], actor_id=actor_id, actor_human=actor_human,
                            roles={rec.sha256: role or ""}, run=str(r["execution_id"]))
        seen.add(sha)
        collected += 1
    missing = sorted({r["sha"] for r in rows if r["sha"] and asset_roles.is_final(asset_roles.clean(r["role"]))} - seen)
    return {"collected": collected, "missing_files": missing, "unregistered_real": sorted(real)}


def _finish(db: Any, t: str, b: str, task_id: Any, state: str, *, code: str | None, retryable: bool) -> None:
    with db.scoped(t, b) as conn:
        conn.execute(text(
            "UPDATE media_upload_tasks SET state=:st, last_code=:c, retryable=:r, updated_at=clock_timestamp(),"
            " stored_at = CASE WHEN CAST(:st AS text) = 'STORED' THEN clock_timestamp() END WHERE task_id=:id"),
            {"st": state, "c": code, "r": retryable, "id": task_id})


def run(db: Any, store: Any, tenant_id: str, brand_id: str, *, actor_id: str, actor_human: bool,
        limit: int = MAX_RUN, shas: list[str] | None = None) -> dict[str, Any]:
    """Upload open tasks, oldest first. One worker per brand at a time (advisory lock); stops at a refusal that every
    further upload would meet as well (no authorization, GO used up)."""
    from brain_nexus.connectors.development_mode import started_by
    from brain_nexus.media.cloudinary_ops import storage_identity
    from brain_nexus.media.cloudinary_store import CloudinaryNotAuthorized
    from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry

    if not managed(store):
        raise DeliverableError(409, "MANAGED_STORE_NOT_SELECTED",
                               "no managed media store is selected: stored files stay on local storage")
    reg = MediaAssetRegistry(db)
    stored, failed, stopped = 0, [], None
    lock = f"media_upload:{tenant_id}:{brand_id}"
    with db.scoped(tenant_id, brand_id) as guard:
        if not guard.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"), {"k": lock}).scalar():
            raise DeliverableError(409, "UPLOAD_RUN_ACTIVE", "an upload run of this brand is in progress")
        tasks = [dict(r) for r in guard.execute(text(
            "SELECT * FROM media_upload_tasks WHERE tenant_id=:t AND brand_id=:b AND state <> 'STORED' AND retryable"
            " AND (CAST(:s AS text[]) IS NULL OR sha256 = ANY(:s)) ORDER BY created_at, task_id LIMIT :l"),
            {"t": tenant_id, "b": brand_id, "s": shas, "l": max(1, min(limit, MAX_RUN))}).mappings()]
        for k in tasks:
            sha = k["sha256"]
            with db.scoped(tenant_id, brand_id) as conn:
                conn.execute(text("UPDATE media_upload_tasks SET attempts = attempts + 1, updated_at = clock_timestamp()"
                                  " WHERE task_id=:id"), {"id": k["task_id"]})
            try:
                a = reg.get(tenant_id, brand_id, sha)
                if a is None or a["state"] != "ACTIVE":
                    raise LifecycleError(409, "ASSET_NOT_ACTIVE", "only an active asset is uploaded")
                with started_by(actor_id, actor_human):  # a development test is a named person's work
                    rec = store.promote(tenant_id, brand_id, sha)
                be, key, obj = storage_identity(store, tenant_id, brand_id, sha)
                reg.register(tenant_id, brand_id, rec, backend=be, storage_key=key, actor_id=actor_id,
                             actor_human=actor_human, storage_object=obj)
            except CloudinaryNotAuthorized as e:
                code = (e.codes or (e.code,))[0]
                _finish(db, tenant_id, brand_id, k["task_id"], "FAILED", code=code, retryable=True)
                failed.append({"sha256": sha, "code": code, "retryable": True})
                stopped = code
                break
            except (AssetNotFound, AssetCorrupted) as e:
                code = "WORKING_COPY_MISSING" if isinstance(e, AssetNotFound) else "ASSET_CORRUPTED"
                _finish(db, tenant_id, brand_id, k["task_id"], "FAILED", code=code, retryable=False)
                failed.append({"sha256": sha, "code": code, "retryable": False})
            except (MediaStoreError, LifecycleError, ValueError, OSError) as e:
                code = str(getattr(e, "code", None) or type(e).__name__)[:80]
                again = bool(getattr(e, "retryable", False))
                up = store.managed._upload_journal(tenant_id, brand_id, sha) or {}
                state = "UNCERTAIN" if up.get("state") in ("PENDING", "UNCERTAIN") else "FAILED"
                _finish(db, tenant_id, brand_id, k["task_id"], state, code=code, retryable=again or state == "UNCERTAIN")
                failed.append({"sha256": sha, "code": code, "retryable": again or state == "UNCERTAIN"})
            else:
                _finish(db, tenant_id, brand_id, k["task_id"], "STORED", code=None, retryable=False)
                stored += 1
    with db.scoped(tenant_id, brand_id) as conn:
        left = conn.execute(text("SELECT count(*) FROM media_upload_tasks WHERE tenant_id=:t AND brand_id=:b AND"
                                 " state <> 'STORED'"), {"t": tenant_id, "b": brand_id}).scalar_one()
    return {"stored": stored, "failed": failed, "open_tasks": int(left), "stopped_by": stopped}


RESUME_EVERY_S, WAIT_MIN, WAIT_MAX, TRIES = 120.0, 10, 360, 40  # seconds; minutes per try so far, at most; then a person has to ask
FINISHED_DAYS = 30
SYSTEM = "system:media-store"


def resume(db: Any, store: Any) -> dict[str, int]:
    """Every client and brand: the finished files of each real piece go to the store by themselves, nobody confirms a file; and uploads that
    were interrupted or refused for a while are tried again, later after each failure."""
    from brain_nexus.core.clients import ClientStore, operator_tenant

    with db.scoped(operator_tenant()) as conn:
        tenants = dict.fromkeys([operator_tenant(), *ClientStore.tenant_ids_in(conn)])
    out = {"queued": 0, "stored": 0, "failed": 0}
    for t in tenants:
        with db.scoped(t) as conn:
            brands = list(conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": t}).scalars())
        for b in brands:
            for x in approved_finals(db, t, b, waiting=True):
                out["queued"] += enqueue(db, t, b, [(x["sha256"], x["role"])], reason="FINAL_DELIVERABLE", source_ref=f"production_run:{x['production_run_id']}",
                                         actor_id=SYSTEM, actor_human=False)
            with db.scoped(t, b) as conn:  # a task is seen in the scope of its brand only
                due = conn.execute(text(
                    "SELECT sha256, requested_by, requested_human FROM media_upload_tasks WHERE tenant_id=:t AND brand_id=:b AND state <> 'STORED' AND retryable"
                    " AND attempts < :n AND (attempts = 0 OR updated_at < clock_timestamp() - make_interval(mins => least(attempts * :w, :m)))"
                    " ORDER BY created_at, task_id LIMIT :l"), {"t": t, "b": b, "n": TRIES, "w": WAIT_MIN, "m": WAIT_MAX, "l": MAX_RUN}).all()
            for sha, who, human in due:
                try:
                    r = run(db, store, t, b, actor_id=who, actor_human=bool(human), shas=[sha])
                except DeliverableError:  # a person's run of this brand is at work
                    break
                out["stored"] += r["stored"]
                out["failed"] += len(r["failed"])
                if r["stopped_by"]:  # every further upload of this brand would meet it as well
                    break
    return out


def start_resume(db: Any, stop: threading.Event) -> threading.Thread | None:
    """In the API of a server with the managed store switched on; nothing elsewhere."""
    from brain_nexus.media.cloudinary_store import on_server
    from brain_nexus.media.media_jobs import job_store

    if not on_server():
        return None

    def loop() -> None:
        while not stop.wait(RESUME_EVERY_S):
            try:
                resume(db, job_store(db=db))
            except Exception as e:  # noqa: BLE001 - goes on after a restart of the database; the open uploads stay on record
                logging.getLogger(__name__).warning("the open uploads were not looked at: %s", getattr(e, "code", None) or type(e).__name__)

    t = threading.Thread(target=loop, name="open-uploads", daemon=True)
    t.start()
    return t


def retry(db: Any, tenant_id: str, brand_id: str, sha: str) -> None:
    """A person asks for another attempt, also after an answer that is not retried automatically."""
    with db.scoped(tenant_id, brand_id) as conn:
        n = conn.execute(text("UPDATE media_upload_tasks SET retryable=true, updated_at=clock_timestamp() WHERE"
                              " tenant_id=:t AND brand_id=:b AND sha256=:s AND state <> 'STORED'"),
                         {"t": tenant_id, "b": brand_id, "s": sha}).rowcount
    if not n:
        raise DeliverableError(404, "NOT_FOUND", "no open upload for this asset")


def store_finals(db: Any, store: Any, tenant_id: str, brand_id: str, items: list[tuple[str, str]], *, source_ref: str,
                 actor_id: str, actor_human: bool) -> dict[str, Any] | None:
    """Queue and upload the final deliverables among ``items``; None when no managed store is selected."""
    if not managed(store):
        return None
    finals = [(s, r) for s, r in items if asset_roles.is_final(r)]
    enqueue(db, tenant_id, brand_id, finals, reason="FINAL_DELIVERABLE", source_ref=source_ref, actor_id=actor_id,
            actor_human=actor_human)
    if not finals:
        return {"stored": 0, "failed": [], "open_tasks": 0, "stopped_by": None}
    return run(db, store, tenant_id, brand_id, actor_id=actor_id, actor_human=actor_human, shas=[s for s, _ in finals])


def sync_approved(db: Any, store: Any, tenant_id: str, brand_id: str, *, actor_id: str, actor_human: bool,
                  approval_id: str | None = None) -> dict[str, Any]:
    """Collect the final deliverables of approved content into the library, queue those that are not in the managed
    store yet and upload the open tasks. With ``approval_id``, only that approval's deliverables. Without a managed
    store only the collection happens."""
    got = collect_approved(db, store, tenant_id, brand_id, actor_id=actor_id, actor_human=actor_human,
                           approval_id=approval_id)
    if not managed(store):
        return {**got, "managed_store": False, "queued": 0, "stored": 0, "failed": [], "open_tasks": 0,
                "stopped_by": None}
    due = approved_finals(db, tenant_id, brand_id, approval_id=approval_id)
    queued = 0
    for x in due:
        queued += enqueue(db, tenant_id, brand_id, [(x["sha256"], x["role"])], reason="FINAL_DELIVERABLE",
                          source_ref=f"production_run:{x['production_run_id']}", actor_id=actor_id,
                          actor_human=actor_human)
    if approval_id is not None and not due:
        return {**got, "managed_store": True, "queued": 0, "stored": 0, "failed": [], "open_tasks": None,
                "stopped_by": None}
    out = run(db, store, tenant_id, brand_id, actor_id=actor_id, actor_human=actor_human,
              shas=[x["sha256"] for x in due] if approval_id is not None else None)
    return {**got, "managed_store": True, "queued": queued, **out}


def mark_reusable(db: Any, store: Any, tenant_id: str, brand_id: str, sha: str, *, actor_id: str,
                  actor_human: bool) -> dict[str, Any]:
    from brain_nexus.media import rights_records
    from brain_nexus.media.lifecycle import MediaAssetRegistry

    if not actor_human:
        raise DeliverableError(403, "HUMAN_REQUIRED", "a person decides that an asset is reusable")
    if not managed(store):
        raise DeliverableError(409, "MANAGED_STORE_NOT_SELECTED",
                               "no managed media store is selected: stored files stay on local storage")
    a = MediaAssetRegistry(db).get(tenant_id, brand_id, sha)
    if a is None:
        raise DeliverableError(404, "NOT_FOUND", "asset is not registered in this brand")
    if a["storage_object"]:
        raise DeliverableError(409, "ALREADY_STORED", "the asset is already in the managed store")
    if a["state"] != "ACTIVE":
        raise DeliverableError(409, "ASSET_NOT_ACTIVE", f"the asset is {a['state']}")
    if not a["synthetic"]:
        with db.scoped(tenant_id, brand_id) as conn:
            eff = rights_records.effective(conn, tenant_id, brand_id, sha)
        if eff["status"] != "CLEARED":
            raise DeliverableError(409, "RIGHTS_NOT_CLEARED",
                                   "a real asset is kept as reusable only with rights a human cleared")
    enqueue(db, tenant_id, brand_id, [(sha, a["asset_role"])], reason="REUSABLE_ASSET", source_ref=f"person:{actor_id}",
            actor_id=actor_id, actor_human=True)
    return run(db, store, tenant_id, brand_id, actor_id=actor_id, actor_human=True, shas=[sha])


__all__ = ["DeliverableError", "MAX_RUN", "REASONS", "approved_finals", "collect_approved", "enqueue", "managed", "mark_reusable", "resume", "retry",
           "run", "start_resume", "store_finals", "sync_approved"]
