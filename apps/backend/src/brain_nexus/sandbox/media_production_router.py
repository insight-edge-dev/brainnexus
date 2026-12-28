"""/sandbox/v1/creative/production: end-to-end media production (Mission 39 lane F, 2026-12-23; sandbox, pre-T00).

Internal principals only (a client principal is refused); every call is brand scoped; mock providers only; nothing is
published (``publish: BLOCKED``, ``approval_effect: NONE``).

* ``GET  /formats``                         every production format (dimensions, durations, status, workflow)
* ``POST /render``                          one production (``media.composer.produce``): in-process in dev, a
                                            ``production_render`` media job on a media worker in queue mode. Every
                                            output is registered in ``media_assets`` (lifecycle + retention).
                                            Durable submission: ``POST /sandbox/v1/media/jobs`` (job_type
                                            ``production_render``).
* ``POST /artifacts/{sha}/access``          short-lived HMAC access token (TTL <= 900 s) for a registered, ACTIVE,
                                            unexpired, not-held artifact of the brand (``media.artifacts``)
* ``GET  /artifacts/content?token=``        the bytes for a valid token; scope comes from the token; the access
                                            state is re-checked on every read (revocation after minting wins)
* ``POST /artifacts/revocation-sweep``      apply active tombstones to the brand's media: holds (direct +
                                            propagated along provenance), synthetic held assets soft-deleted
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.media import asset_roles
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService, whole_brand

WRITE_ROLES = frozenset({"publisher", "brand_editor"})


class FormatsOut(BaseModel):
    formats: list[dict[str, Any]]
    refused: list[dict[str, str]]
    synthetic: bool = True


class RenderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    request: dict[str, Any]


class ProductionOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str = "production"
    format: str
    status: str
    primary_sha256: str
    assets: list[dict[str, Any]]
    registered_assets: int
    synthetic: bool
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


class AccessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    purpose: Literal["preview", "download"] = "preview"
    ttl_s: int = Field(default=300, ge=1, le=900)


class AccessOut(BaseModel):
    token: str
    expires_at_epoch: int
    ttl_s: int
    purpose: str
    content_path: str
    asset_sha256: str
    synthetic: bool


class SweepBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)


class SweepOut(BaseModel):
    direct_holds: list[dict[str, Any]]
    propagated_holds: list[dict[str, Any]]
    held_assets: list[str]
    soft_deleted: list[str]
    purge_requested: list[str]
    needs_human_purge: list[str]
    physical_delete: Literal["NEVER_BY_CODE"] = "NEVER_BY_CODE"
    synthetic: bool = True


def build_media_production_router(svc: SandboxService) -> APIRouter:
    from brain_nexus.media import artifacts as art
    from brain_nexus.media import media_jobs as mj

    # Mission 43: a platform administrator may read one client's brand here (GET only, audited; core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/creative/production", dependencies=[Depends(client_scope)])

    def scope(authorization: str | None, brand_id: str | None, *, write: bool = False) -> tuple[Principal, str]:
        p = svc.principal(authorization)  # a client principal is refused
        if write and not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "media production needs the publisher or brand_editor role")
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, b

    def store() -> Any:
        from brain_nexus.media.store import MediaStoreError

        def owner_check(t: str, b: str, sha: str) -> None:  # DB/RLS ownership + lifecycle before a provider read
            try:
                art.access_state(svc.db, t, b, sha)
            except art.AccessRefused as e:
                raise _refused(e) from e

        try:  # Mission 41 lane B: Cloudinary is governed by the live activation records (database)
            st = mj.job_store(db=svc.db, owner_check=owner_check)
        except (MediaStoreError, ValueError) as e:
            code = getattr(e, "code", None)
            raise SandboxError(503, code if code == "CLOUDINARY_NOT_AUTHORIZED" else "MEDIA_STORE_NOT_CONFIGURED",
                               str(e)[:300], details={"codes": list(e.codes)} if getattr(e, "codes", ()) else None
                               ) from e
        if st is None:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "BN_MEDIA_STORE_DIR is not set (store disabled)")
        return st

    def _refused(e: art.AccessRefused) -> SandboxError:
        return SandboxError(e.status, e.code, e.message)

    @r.get("/formats", response_model=FormatsOut)
    def formats(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        from brain_nexus.media.composer.spec import FORMAT_KEYS, FormatRefused, spec_for

        ok, refused = [], []
        for k in FORMAT_KEYS:
            try:
                ok.append(spec_for(k).model_dump(mode="json"))
            except FormatRefused as e:  # a disabled platform provably denies
                refused.append({"format": k, "code": e.code})
        return {"formats": ok, "refused": refused, "synthetic": True}

    @r.post("/render", response_model=ProductionOut)
    def render(body: RenderBody, request: Request, authorization: str | None = Header(default=None)) -> dict:
        from pydantic import ValidationError

        from brain_nexus.media.composer.produce import ProductionError, produce_dispatch
        from brain_nexus.media.composer.request import ProductionRequest
        from brain_nexus.media.render import remote
        from brain_nexus.media.render.pipelines import RenderContext

        p, b = scope(authorization, body.brand_id, write=True)
        svc.require_client_executable(p.scope.tenant_id)  # suspended clients start nothing
        try:
            req = ProductionRequest.model_validate(body.request)
        except ValidationError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "invalid production request",
                               details={"errors": [str(x.get("msg", "invalid"))[:200] for x in e.errors()][:16]}) from e
        st = store()
        ctx = RenderContext(store=st, tenant_id=p.scope.tenant_id, brand_id=b, as_of=format_utc(utc_now_ms()),
                            recorded_by=p.actor_id[:120],
                            correlation_id=getattr(request.state, "correlation_id", "missing-correlation-id"))
        try:
            res = produce_dispatch(ctx, req, idempotency_key=request.headers.get("Idempotency-Key"))
        except ProductionError as e:
            code = {"RENDERER_UNAVAILABLE": 503, "INPUT_ASSET_NOT_FOUND": 404}.get(e.code, 422)
            raise SandboxError(code, e.code, str(e)[:400], details=getattr(e, "details", None) or None) from e
        except (mj.MediaJobError, mj.MediaJobUnavailable) as e:
            raise SandboxError(e.status, e.code, str(e)[:400]) from e
        except remote.MediaJobFailed as e:  # the media job FAILED / was CANCELLED on the worker
            code = 503 if e.code in ("RENDERER_UNAVAILABLE", "WORKER_SHUTDOWN") else 422
            raise SandboxError(code, e.code, str(e.detail)[:400], details={"job_id": e.job_id}) from e
        shas = [a["asset_sha256"] for a in res.get("assets", [])]
        n = mj.register_outputs(svc.db, st, p.scope.tenant_id, b, shas, actor_id=p.actor_id, actor_human=p.human,
                                roles=asset_roles.roles_of(res.get("assets", [])), run=getattr(request.state, "correlation_id", None))
        return {**res, "registered_assets": n}

    @r.post("/artifacts/{sha}/access", response_model=AccessOut)
    def access(sha: str, body: AccessBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id)
        try:
            a = art.access_state(svc.db, p.scope.tenant_id, b, sha)
            tok = art.sign_access(p.scope.tenant_id, b, sha, purpose=body.purpose, ttl_s=body.ttl_s)
        except art.AccessRefused as e:
            raise _refused(e) from e
        return {**tok, "content_path": "/sandbox/v1/creative/production/artifacts/content", "asset_sha256": sha,
                "synthetic": bool(a["synthetic"])}

    @r.get("/artifacts/content", response_class=Response,
           responses={200: {"description": "artifact bytes; X-Content-SHA256 carries the verified hash",
                            "content": {"application/octet-stream": {}}}})
    def content(token: str = Query(min_length=10, max_length=1024)) -> Response:
        try:
            data, a = art.read_for_token(svc.db, store(), token)
        except art.AccessRefused as e:
            raise _refused(e) from e
        except Exception as e:  # noqa: BLE001 - AssetNotFound / AssetCorrupted: never serve unverified bytes
            name = type(e).__name__
            if name == "AssetCorrupted":
                raise SandboxError(500, "ASSET_CORRUPTED", "stored bytes failed the checksum") from e
            if name == "AssetNotFound":
                raise SandboxError(404, "NOT_FOUND", "artifact bytes not found") from e
            raise
        disp = "attachment" if a["purpose"] == "download" else "inline"
        return Response(content=data, media_type=a.get("mime_type") or "application/octet-stream",
                        headers={"X-Content-SHA256": a["sha256"], "Cache-Control": "private, no-store",
                                 "Content-Disposition": f'{disp}; filename="{a["sha256"][:16]}"',
                                 "X-Content-Type-Options": "nosniff"})

    @r.post("/artifacts/revocation-sweep", response_model=SweepOut)
    def sweep(body: SweepBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        whole_brand(p)
        return art.apply_revocation(svc.db, p.scope.tenant_id, b, actor_id=f"system:media-revocation:{p.actor_id}"[:120])

    return r


__all__ = ["build_media_production_router"]
