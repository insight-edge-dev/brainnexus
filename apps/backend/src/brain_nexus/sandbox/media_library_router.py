"""``/sandbox/v1/media/library``: the media library of a client (Mission 43; beyond RC4; sandbox).

Reads: internal principals of the client (a client viewer sees media through its content items only) and a platform
administrator, who names the client (``tenant_id``), reads only, and whose reads are recorded in the operator audit
chain. Changes are made by the client's own people: media writers store and register files, a client administrator or an
approver places and releases legal holds, a client administrator purges a local file. Bytes are served by the existing
authorized media routes (``/creative/assets/{sha}/preview`` and ``/download``), never from here.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Path, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import (BRAND_REQUIRED, CLIENT_REQUIRED, ClientStore, is_platform_admin, operator_tenant)
from brain_nexus.core.service_names import OriginRecord, ServiceId, StoreCode, StoredLabel, StoreSetting
from brain_nexus.media import asset_scope, deliverables
from brain_nexus.media.api_models import LifecycleEvent, MadeFor, MediaStorageObject, MediaStorageUsage
from brain_nexus.media.library import MediaLibrary, still_stored, store_health
from brain_nexus.media.lifecycle import LifecycleError
from brain_nexus.media.media_status import MediaStatus
from brain_nexus.media.media_status import Origin as MediaOrigin
from brain_nexus.media.media_status import Release as MediaRelease

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
HOLD_ROLES = frozenset({"tenant_admin", "sandbox_approver"})
PURGE_ROLES = frozenset({"tenant_admin"})
Kind = Literal["image", "video", "audio", "document"]
State = Literal["ACTIVE", "SOFT_DELETED", "EXPIRED", "PURGE_PENDING", "PURGED"]
Tier = Literal["MANAGED", "WORKING"]
UploadState = Literal["QUEUED", "STORED", "FAILED", "UNCERTAIN"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LibraryUpload(_Out):
    task_id: str
    brand_id: str
    sha256: str
    asset_role: str | None
    reason: Literal["FINAL_DELIVERABLE", "REUSABLE_ASSET"]
    source_ref: str
    state: UploadState
    attempts: int
    retryable: bool
    last_code: str | None
    requested_by: str
    created_at: str | None
    updated_at: str | None
    stored_at: str | None


class LibraryContent(_Out):
    content_id: str | None
    title: str | None
    production_run_id: str


class LibraryAsset(_Out):
    asset_id: str
    sha256: str
    brand_id: str
    kind: Kind
    mime_type: str | None
    byte_size: int
    width: int | None
    height: int | None
    duration_ms: int | None
    label: StoredLabel
    source: str
    license_status: str
    synthetic: bool
    rights_status: str
    retention_days: int
    expires_at: str | None
    expired_by_date: bool
    state: State
    file_left: bool | None = Field(default=False, description="PURGED, and the file is still stored: its removal is not finished; null = the storage could not be asked")
    registered_by: str
    created_at: str | None
    asset_role: str | None
    on_hold: bool
    tier: Tier
    final_deliverable: bool
    in_use: bool
    in_use_reason: str | None
    upload: LibraryUpload | None
    media_status: MediaStatus | None = None  # Mission 44: origin and release
    made_for: MadeFor | None = None  # Mission 45: the page or channel and its people; null = nobody has named it yet
    content: LibraryContent | None  # the content the file was made for, when a run records it


class LibraryList(_Out):
    items: list[LibraryAsset]
    total: int
    limit: int
    offset: int


class LibraryUse(_Out):
    production_run_id: str
    brand_id: str
    approval_id: str
    reason: str


class LibraryHoldEvent(_Out):
    action: Literal["PLACE", "RELEASE"]
    reason: str
    actor_id: str
    created_at: str | None


class LibraryRemoval(_Out):
    """One try to remove the file itself, from the audit log."""
    removed: bool
    actor_id: str
    why: str | None = Field(description="why it is still there; null when it was removed")
    created_at: str | None


class LibraryRelated(_Out):
    sha256: str
    label: StoredLabel
    asset_role: str | None
    source: str
    created_at: str | None


class LibraryVersion(_Out):
    version: int
    production_run_id: str
    sha256: str
    asset_role: str | None
    created_at: str | None
    current: bool


class LibraryRights(_Out):
    status: str
    uses: list[str]
    expires_at: str | None
    reasons: list[str]


class LibraryMadeBy(_Out):
    kind: Literal["production"]
    id: str


class LibraryPlace(_Out):
    property_id: str
    name: str
    kind: Literal["branded", "generic", "adjacent"]


class LibraryAssetDetail(LibraryAsset):
    properties: list[LibraryPlace] = Field(description="the pages and channels of the brand it can be named for")
    made_by: LibraryMadeBy | None = None  # the execution that made it; absent for a client viewer's draft test
    provenance: OriginRecord
    storage_object: MediaStorageObject | None
    used_by: list[LibraryUse]
    holds: list[LibraryHoldEvent]
    history: list[LifecycleEvent]
    removals: list[LibraryRemoval] = Field(default_factory=list, description="every try to remove the file of a purged record, newest first")
    removed_at: str | None = Field(default=None, description="when the file was really gone; null while it is stored, and for files removed before this was recorded")
    made_from: list[LibraryRelated]
    made_from_unregistered: list[str]
    made_into: list[LibraryRelated]
    versions: list[LibraryVersion]
    rights: LibraryRights


class LibrarySize(_Out):
    files: int
    bytes: int | None  # None = nothing recorded, not zero bytes


class LibraryKindSize(LibrarySize):
    kind: Kind


class LibraryStateSize(LibrarySize):
    state: State


class LibraryBrandUsage(_Out):
    brand_id: str
    brand_name: str
    total: LibrarySize
    managed: LibrarySize
    working: LibrarySize
    by_kind: list[LibraryKindSize]
    by_state: list[LibraryStateSize]
    on_hold: int
    unnamed: int = Field(description="files without a page or channel")
    uploads_open: int
    uploads_failed: int
    managed_usage: MediaStorageUsage | None


class LibraryUsage(_Out):
    tenant_id: str
    brands: list[LibraryBrandUsage]
    total: LibrarySize
    managed: LibrarySize
    working: LibrarySize


class LibraryCopy(_Out):
    brand_id: str
    brand_name: str
    label: StoredLabel
    asset_role: str | None
    created_at: str | None
    byte_size: int
    kind: Kind


class LibraryDuplicate(_Out):
    sha256: str
    kind: Kind
    byte_size: int
    copies: list[LibraryCopy]
    extra_bytes: int


class LibraryDuplicates(_Out):
    items: list[LibraryDuplicate]
    total: int
    limit: int
    offset: int
    extra_bytes: int | None
    brands_compared: int


class LibraryUploads(_Out):
    items: list[LibraryUpload]
    total: int
    limit: int
    offset: int


class LibraryUploadFailure(_Out):
    sha256: str
    code: str
    retryable: bool


class LibraryUploadRun(_Out):
    managed_store: bool
    collected: int
    missing_files: list[str]
    unregistered_real: list[str]
    queued: int
    stored: int
    failed: list[LibraryUploadFailure]
    open_tasks: int | None
    stopped_by: str | None


class LibraryFile(_Out):
    sha256: str
    label: StoredLabel


class LibraryReconcile(_Out):
    records: int
    files: int
    missing_files: list[LibraryFile]
    missing_files_total: int
    unregistered_files: list[LibraryFile]
    unregistered_files_total: int
    managed_not_checked: int
    managed_state: Literal["NOT_ASKED", "COMPARED", "PARTLY", "NOT_REACHED"] = Field(description="did the managed store itself answer for this comparison")
    managed_files: int
    managed_missing: list[LibraryFile] = Field(description="recorded there, but not listed there; the file on the disk is the copy that is left")
    managed_missing_total: int
    managed_unregistered_total: int
    managed_different_total: int
    repairs_made: int


class LibraryRegistered(_Out):
    registered: int


class LibraryStoreHealth(_Out):
    backend: StoreSetting
    managed_provider: ServiceId | None
    managed_state: Literal["NOT_SELECTED", "AUTHORIZED", "REFUSED"]
    managed_uploads: Literal["NOT_SELECTED", "AUTHORIZED", "REFUSED"]
    codes: list[StoreCode]
    working_state: Literal["AVAILABLE", "UNAVAILABLE", "NOT_CREATED"]
    free_bytes: int | None
    provider_contacted: Literal[False]


class LibraryBrandIn(_In):
    brand_id: str | None = Field(default=None, max_length=128)


class LibraryHoldIn(LibraryBrandIn):
    action: Literal["PLACE", "RELEASE"]
    reason: str = Field(min_length=3, max_length=500)


class LibraryMadeForIn(LibraryBrandIn):
    property_id: str | None = Field(max_length=128, description="null: the file is for the whole brand")


class LibraryPurgeIn(LibraryBrandIn):
    confirm: str = Field(min_length=12, max_length=64, description="The first 12 or more characters of the file's hash")
    reason: str = Field(min_length=3, max_length=500)


Sha = Path(pattern=r"^[0-9a-f]{64}$")


def build_media_library_router(svc: Any) -> APIRouter:
    from brain_nexus.media import artifacts, media_jobs
    from brain_nexus.media.store import MediaStoreError
    from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS
    from brain_nexus.sandbox.service import SandboxError, whole_brand

    r = APIRouter(prefix="/sandbox/v1/media/library", tags=["media-library"], responses=STANDARD_ERRORS)
    lib = MediaLibrary(svc.db)
    clients = ClientStore(svc.db, svc.settings)

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except (LifecycleError, deliverables.DeliverableError) as e:
            raise SandboxError(e.status, e.code, e.message) from None

    def brands_of(tid: str, only: str | None) -> list[tuple[str, str]]:
        with svc.db.scoped(tid) as conn:
            rows = [(x[0], x[1]) for x in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t ORDER BY"
                                                            " name, brand_id"), {"t": tid})]
        if only is None:
            return rows
        got = [x for x in rows if x[0] == only]
        if not got:
            raise SandboxError(404, "NOT_FOUND", "brand not found")
        return got

    def reader(authorization: str | None, tenant_id: str | None, brand_id: str | None, what: str
               ) -> tuple[Principal, str, list[tuple[str, str]]]:
        """(principal, client, the brands it may read). A platform administrator names the client; audited."""
        p = svc.principal(authorization)
        tid = p.scope.tenant_id
        if tenant_id not in (None, tid):
            if not is_platform_admin(p):
                raise SandboxError(403, "SCOPE_DENIED", "tenant is outside the authenticated scope")
            tid = str(tenant_id)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if is_platform_admin(p) and tenant_id is None:
            raise SandboxError(422, CLIENT_REQUIRED, "tenant_id is required for a platform administrator")
        with svc.db.scoped(tid) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tid}).first() is None and \
                    tid != operator_tenant():
                raise SandboxError(404, "NOT_FOUND", "client not found")
        brands = brands_of(tid, p.scope.brand_id or brand_id)
        if tid != p.scope.tenant_id:
            clients.ensure_operator()
            clients._audit_platform_read(p, "platform.media_library.read", {"client": tid, "brand": brand_id,
                                                                            "what": what})
        return p, tid, brands

    def one(authorization: str | None, tenant_id: str | None, brand_id: str | None, what: str) -> tuple[Principal, str, str]:
        p, tid, brands = reader(authorization, tenant_id, brand_id, what)
        if not (p.scope.brand_id or brand_id):
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        return p, tid, brands[0][0]

    def writer(authorization: str | None, tenant_id: str | None, brand_id: str | None, roles: frozenset[str], need: str
               ) -> tuple[Principal, str, str]:
        p = svc.principal(authorization)
        if is_platform_admin(p) or tenant_id not in (None, p.scope.tenant_id):
            raise SandboxError(403, "CLIENT_READ_ONLY" if is_platform_admin(p) else "SCOPE_DENIED",
                               "only the client's own team changes its media library")
        if not p.roles & roles:
            raise SandboxError(403, "FORBIDDEN", need)
        return one(authorization, tenant_id, brand_id, "write")

    def own_file(p: Principal, brand: str, sha: str) -> None:
        if (why := asset_scope.not_theirs(svc.db, p, brand, sha)) is not None:  # Mission 46
            raise SandboxError(403, "SCOPE_DENIED", why)

    def store() -> Any:
        def owner_check(t: str, b: str, sha: str) -> None:
            try:
                artifacts.access_state(svc.db, t, b, sha)
            except artifacts.AccessRefused as e:
                raise SandboxError(e.status, e.code, e.message) from e

        try:
            st = media_jobs.job_store(db=svc.db, owner_check=owner_check)
        except (MediaStoreError, ValueError) as e:
            code = getattr(e, "code", None)
            raise SandboxError(503, code if code == "CLOUDINARY_NOT_AUTHORIZED" else "MEDIA_STORE_NOT_CONFIGURED",
                               str(e)[:300], details={"codes": list(e.codes)} if getattr(e, "codes", ()) else None
                               ) from e
        if st is None:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "BN_MEDIA_STORE_DIR is not set (store disabled)")
        return st

    def looked(items: list[dict[str, Any]], tid: str, b: str) -> None:
        """A file is called removed only when it is gone: for working files the records call purged, look on the storage."""
        gone = [x for x in items if x["state"] == "PURGED" and x["tier"] == "WORKING"]
        if not gone:
            return
        try:
            st = store()
        except SandboxError:
            st = None
        for x in gone:
            x["file_left"] = None if st is None else still_stored(st, tid, b, x["sha256"])

    def one_file(tid: str, b: str, sha: str) -> dict[str, Any]:
        out: dict[str, Any] = call(lib.detail, tid, b, sha)
        looked([out], tid, b)
        return out

    # ---- reads -------------------------------------------------------------------------------------------------
    @r.get("", response_model=LibraryList)
    def assets(tenant_id: str | None = None, brand_id: str | None = None, kind: Kind | None = None,
               state: State | None = None, tier: Tier | None = None, final: bool | None = None,
               origin: MediaOrigin | None = None, release: MediaRelease | None = None,
               held: bool | None = None, property_id: str | None = Query(default=None, max_length=128), unnamed: bool | None = None, q: str | None = Query(default=None, max_length=200),
               sort: Literal["newest", "finished", "largest", "expiring"] = "newest", limit: int = Query(default=24, ge=1, le=100),
               offset: int = Query(default=0, ge=0), authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _, tid, b = one(authorization, tenant_id, brand_id, "assets")
        out: dict[str, Any] = call(lib.list, tid, b, kind=kind, state=state, tier=tier, final=final, held=held, origin=origin, release=release, q=q or None, sort=sort, property_id=property_id,
                                   unnamed=unnamed, limit=limit, offset=offset)
        looked(out["items"], tid, b)
        return out

    @r.get("/usage", response_model=LibraryUsage)
    def usage(tenant_id: str | None = None, brand_id: str | None = None,
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _, tid, brands = reader(authorization, tenant_id, brand_id, "usage")
        return {"tenant_id": tid, **lib.usage(tid, brands)}

    @r.get("/duplicates", response_model=LibraryDuplicates)
    def duplicates(tenant_id: str | None = None, limit: int = Query(default=25, ge=1, le=100),
                   offset: int = Query(default=0, ge=0), authorization: str | None = Header(default=None)
                   ) -> dict[str, Any]:
        _, tid, brands = reader(authorization, tenant_id, None, "duplicates")
        return lib.duplicates(tid, brands, limit=limit, offset=offset)

    @r.get("/uploads", response_model=LibraryUploads)
    def uploads(tenant_id: str | None = None, brand_id: str | None = None, state: UploadState | None = None,
                limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _, tid, b = one(authorization, tenant_id, brand_id, "uploads")
        return lib.uploads(tid, b, state=state, limit=limit, offset=offset)

    @r.get("/store", response_model=LibraryStoreHealth)
    def health(tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        if tenant_id not in (None, p.scope.tenant_id) and not is_platform_admin(p):
            raise SandboxError(403, "SCOPE_DENIED", "tenant is outside the authenticated scope")
        return store_health(store, tenant_id or p.scope.tenant_id)

    @r.get("/reconcile", response_model=LibraryReconcile)
    def reconcile(tenant_id: str | None = None, brand_id: str | None = None,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tid, b = one(authorization, tenant_id, brand_id, "reconcile")
        st = store()
        ask = p.human and (is_platform_admin(p) or bool(p.roles & (WRITE_ROLES | PURGE_ROLES)))  # a request to the provider is for those who work with it
        return {**lib.reconcile_working(st, tid, b), **(lib.reconcile_managed(st, tid, b) if ask else {})}

    @r.get("/assets/{sha}", response_model=LibraryAssetDetail)
    def asset(sha: str = Sha, tenant_id: str | None = None, brand_id: str | None = None,
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tid, b = one(authorization, tenant_id, brand_id, f"asset {sha[:12]}")
        out = one_file(tid, b, sha)
        if is_client(p) and out["made_by"] and not lib.shown_to_clients(tid, b, out["made_by"]["id"]):
            out["made_by"] = None
        return out

    # ---- changes -------------------------------------------------------------------------------------------------
    NEED_WRITE = "media writes need the publisher or brand_editor role"

    @r.post("/uploads/run", response_model=LibraryUploadRun)
    def run_uploads(body: LibraryBrandIn, tenant_id: str | None = None,
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Bring the finished files of approved content into the library, and upload what is still open."""
        p, tid, b = writer(authorization, tenant_id, body.brand_id, WRITE_ROLES, NEED_WRITE)
        whole_brand(p)
        return call(deliverables.sync_approved, svc.db, store(), tid, b, actor_id=p.actor_id, actor_human=p.human)

    @r.post("/register-found", response_model=LibraryRegistered)
    def register_found(body: LibraryBrandIn, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tid, b = writer(authorization, tenant_id, body.brand_id, WRITE_ROLES, NEED_WRITE)
        whole_brand(p)
        return {"registered": call(lib.register_found, store(), tid, b, actor_id=p.actor_id, actor_human=p.human)}

    @r.post("/assets/{sha}/reusable", response_model=LibraryAssetDetail)
    def reusable(body: LibraryBrandIn, sha: str = Sha, tenant_id: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Keep a working file as a reusable asset in the managed store (a person's decision)."""
        p, tid, b = writer(authorization, tenant_id, body.brand_id, WRITE_ROLES, NEED_WRITE)
        own_file(p, b, sha)
        call(deliverables.mark_reusable, svc.db, store(), tid, b, sha, actor_id=p.actor_id, actor_human=p.human)
        return call(lib.detail, tid, b, sha)

    @r.post("/assets/{sha}/made-for", response_model=LibraryAssetDetail)
    def made_for(body: LibraryMadeForIn, sha: str = Sha, tenant_id: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A person says for which page or channel a file is, or that it is for the whole brand. The earlier answer stays on record."""
        p, tid, b = writer(authorization, tenant_id, body.brand_id, WRITE_ROLES | {"tenant_admin"}, "naming a file needs the publisher, brand_editor or tenant_admin role")
        if p.scope.property_id not in (None, body.property_id):
            raise SandboxError(403, "SCOPE_DENIED", "property is outside the authenticated scope")
        own_file(p, b, sha)
        call(lib.name, tid, b, sha, body.property_id, actor_id=p.actor_id, actor_human=p.human)
        return call(lib.detail, tid, b, sha)

    @r.post("/assets/{sha}/retry-upload", response_model=LibraryAssetDetail)
    def retry_upload(body: LibraryBrandIn, sha: str = Sha, tenant_id: str | None = None,
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tid, b = writer(authorization, tenant_id, body.brand_id, WRITE_ROLES, NEED_WRITE)
        own_file(p, b, sha)
        st = store()
        if not deliverables.managed(st):
            raise SandboxError(409, "MANAGED_STORE_NOT_SELECTED", "no managed media store is selected")
        call(deliverables.retry, svc.db, tid, b, sha)
        call(deliverables.run, svc.db, st, tid, b, actor_id=p.actor_id, actor_human=p.human, shas=[sha])
        return call(lib.detail, tid, b, sha)

    @r.post("/assets/{sha}/hold", response_model=LibraryAssetDetail)
    def hold(body: LibraryHoldIn, sha: str = Sha, tenant_id: str | None = None,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tid, b = writer(authorization, tenant_id, body.brand_id, HOLD_ROLES,
                           "a legal hold needs the tenant_admin or sandbox_approver role")
        own_file(p, b, sha)
        call(lib.hold, tid, b, sha, body.action, reason=body.reason, actor_id=p.actor_id, actor_human=p.human)
        return call(lib.detail, tid, b, sha)

    @r.post("/assets/{sha}/purge", response_model=LibraryAssetDetail)
    def purge(body: LibraryPurgeIn, sha: str = Sha, tenant_id: str | None = None,
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Remove one file for good, on a server also from the managed store. Needs PURGE_PENDING, a person, and the file's hash typed as confirmation. A file that could not
        be removed is answered with FILE_NOT_REMOVED; the same request removes it later (PURGED with ``file_left``)."""
        p, tid, b = writer(authorization, tenant_id, body.brand_id, PURGE_ROLES, "a purge needs the tenant_admin role")
        own_file(p, b, sha)
        if not sha.startswith(body.confirm.lower()):
            raise SandboxError(422, "CONFIRMATION_MISMATCH", "the confirmation does not match the file's hash")
        call(lib.purge_local, svc.settings, store(), tid, b, sha, actor_id=p.actor_id, actor_human=p.human, reason=body.reason)
        return one_file(tid, b, sha)

    return r


__all__ = ["build_media_library_router"]
