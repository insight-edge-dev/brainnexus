"""Creative references of a brand (Mission 45, PROPOSED beyond RC4; sandbox, pre-T00).

* ``GET  /sandbox/v1/creative/references``                    the examples with their characteristics, and what they mean now
* ``POST /sandbox/v1/creative/references``                    a stored file of this brand (or a palette) becomes a reference
* ``POST /sandbox/v1/creative/references/logo``               the brand's logo (PNG, SVG or JPEG): cleaned, measured, stored; it waits for approval
* ``GET  /sandbox/v1/creative/references/{id}``               one reference with its history
* ``POST /sandbox/v1/creative/references/{id}/characteristics``  what a person sees in it; an earlier decision falls away
* ``POST /sandbox/v1/creative/references/{id}/decision``      approve or refuse it, with a reason
* ``POST /sandbox/v1/creative/references/{id}/archive``       it guides nothing any more

The file itself is stored first through ``POST /sandbox/v1/creative/assets``. No provider is called and nothing is trained.
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import date
from pathlib import Path as FsPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi import Path as UrlPath
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text

from brain_nexus.core.authz import property_in_scope
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.contracts import AnswerTimestamp, utc_now_ms
from brain_nexus.core.work_people import deciding
from brain_nexus.media.creative import logo as LG
from brain_nexus.media.creative import references as R
from brain_nexus.media.rights import Provenance
from brain_nexus.sandbox.models import Deciding

WRITE_ROLES = frozenset({"publisher", "brand_editor", "tenant_admin"})
DECIDE_ROLES = frozenset({"tenant_admin", "sandbox_approver"})
MAX_BYTES = 64 * 1024 * 1024
Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$", to_upper=True)]
Id = Annotated[str, UrlPath(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)


class ReferenceIn(_In):
    kind: R.Kind
    title: Text
    asset_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    rights: R.Rights
    rights_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    expires_on: date | None = None
    primary_colour: Colour | None = None
    accent_colour: Colour | None = None

    @model_validator(mode="after")
    def _complete(self) -> ReferenceIn:
        if self.asset_sha256 is None and (self.kind != "palette" or self.primary_colour is None):
            raise ValueError("a reference needs a stored file; only a palette can be given as colours alone")
        if self.rights in ("licensed", "permission") and len(self.rights_note) < 3:
            raise ValueError("say which licence or whose permission allows the use")
        return self


class CharacteristicsIn(_In):
    recorded: dict[str, str] = Field(max_length=len(R.PARTS))
    primary_colour: Colour | Literal[""] | None = None
    accent_colour: Colour | Literal[""] | None = None


class DecisionIn(_In):
    verdict: Literal["approved", "rejected"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class ReferenceArchiveIn(_In):
    """Which brand; nothing else is asked."""


class Characteristic(BaseModel):
    part: str
    value: str
    origin: Literal["measured", "recorded", "unknown"]


class ReferenceEvent(BaseModel):
    event: str
    actor: str
    at: AnswerTimestamp


class ReferenceOut(BaseModel):
    reference_id: str
    brand_id: str
    kind: str
    variant: str
    title: str
    asset_sha256: str | None
    mime_type: str | None
    rights: str
    rights_note: str
    expires_on: date | None
    verdict: str
    verdict_reason: str | None
    decided_by: str | None
    decided_at: AnswerTimestamp | None
    characteristics: list[Characteristic]
    measured: dict[str, Any]
    primary_colour: str | None
    accent_colour: str | None
    archived: bool
    guides: bool
    guides_not_because: str
    used_in_briefs: int
    created_by: str
    created_at: AnswerTimestamp
    history: list[ReferenceEvent] = []


class GuideOut(BaseModel):
    format_kind: str
    guide: R.ReferenceGuide | None


class ReferencesOut(BaseModel):
    items: list[ReferenceOut]
    guides: list[GuideOut]
    vocabulary: dict[str, list[str]]
    analyzer: str
    may_add: bool
    may_upload: bool = Field(description="false: this person may add a reference, but storing a file needs the editor or publisher role")
    storing: Deciding = Field(description="who may store the file of a reference")
    may_decide: bool
    note: str = ("A reference guides new pieces only after a person approved it. Its characteristics are used, never its picture or its text. "
                 "This is stored knowledge: no model is trained.")
    synthetic: bool = True


def build_creative_references_router(svc: Any) -> APIRouter:
    from brain_nexus.core.clients import BRAND_REQUIRED
    from brain_nexus.media import artifacts, asset_scope, media_jobs
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.lifecycle import MediaAssetRegistry
    from brain_nexus.media.store import AssetCorrupted, AssetNotFound, MediaStoreError
    from brain_nexus.sandbox.media_router import WRITE_ROLES as MEDIA_WRITE_ROLES
    from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS
    from brain_nexus.sandbox.service import SandboxError, whole_brand

    r = APIRouter(prefix="/sandbox/v1/creative/references", tags=["creative-references"], responses=STANDARD_ERRORS,
                  dependencies=[Depends(client_scope)])  # a platform administrator reads one client's references here (GET only, recorded)
    refs = R.References(svc.db)

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except R.ReferenceError_ as e:
            raise SandboxError(e.status, e.code, e.message) from None

    def scope(authorization: str | None, brand_id: str | None, *, roles: frozenset[str] | None = None,
              need: str = "") -> tuple[Any, str, str]:
        p = svc.principal(authorization)
        t = p.scope.tenant_id
        if roles is not None and not (p.roles & roles):
            raise SandboxError(403, "FORBIDDEN", need)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(t, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": b, "t": t}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, t, b

    def out(row: dict[str, Any], used: dict[str, int], events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        why = R.usable(row, utc_now_ms().date())
        return {**{k: v for k, v in row.items() if k not in ("recorded", "characteristics")},
                "characteristics": [{"part": k, "value": v["value"], "origin": v["from"]} for k, v in row["characteristics"].items()],
                "guides": not why, "guides_not_because": why, "used_in_briefs": used.get(row["reference_id"], 0),
                "history": [{"event": e["event"], "actor": e["actor"], "at": e["at"]} for e in events or []]}

    def full(t: str, b: str, row: dict[str, Any]) -> dict[str, Any]:
        return out(row, refs.used_by(t, b), refs.events(t, b, row["reference_id"]))

    def read(t: str, b: str, sha: str) -> tuple[bytes, Any]:
        """The bytes of this brand's own stored file."""
        def owner_check(tt: str, bb: str, s: str) -> None:
            artifacts.access_state(svc.db, tt, bb, s)

        try:
            st = media_jobs.job_store(db=svc.db, owner_check=owner_check)
            if st is None:
                raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "no place to store files is set up")
            if st.head(t, b, sha).byte_size > MAX_BYTES:
                raise SandboxError(422, "REFERENCE_SIZE_NOT_SUPPORTED", "the file is larger than 64 MB")
            data = st.get(t, b, sha)
        except AssetNotFound as e:
            raise SandboxError(404, "NOT_FOUND", "this brand has no such stored file") from e
        except artifacts.AccessRefused as e:
            raise SandboxError(e.status, e.code, e.message) from e
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "the stored file does not match its fingerprint") from e
        except (MediaStoreError, ValueError) as e:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "the stored file cannot be read at the moment") from e
        return data, inspect_bytes(data)

    @r.get("", response_model=ReferencesOut)
    def listing(brand_id: str | None = Query(default=None, max_length=128),
                archived: bool = False, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, brand_id)
        rows, used, today = refs.rows(t, b, archived=archived), refs.used_by(t, b), utc_now_ms().date()
        return {"items": [out(x, used) for x in rows], "guides": [{"format_kind": k, "guide": R.guide(rows, k, today)} for k in ("static", "carousel", "thumbnail", "video")],
                "vocabulary": {k: list(v) for k, v in R.VOCAB.items()}, "analyzer": R.ANALYZER,
                "may_add": bool(p.roles & WRITE_ROLES), "may_upload": (may := bool(p.roles & MEDIA_WRITE_ROLES)),
                "storing": deciding(svc.db, p, t, b, may=may, roles=MEDIA_WRITE_ROLES), "may_decide": p.human and bool(p.roles & DECIDE_ROLES) and property_in_scope(p, None)}

    @r.post("", status_code=201, response_model=ReferenceOut)
    def add(body: ReferenceIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, body.brand_id, roles=WRITE_ROLES, need="adding a reference needs the publisher or brand_editor role")
        if body.kind == "logo":
            raise SandboxError(422, "LOGO_HAS_ITS_OWN_UPLOAD", "send the logo itself to /creative/references/logo: it is cleaned and measured there")
        svc.require_client_executable(t)
        measured: dict[str, Any] = {}
        mime = None
        if body.asset_sha256 is not None:
            data, info = read(t, b, body.asset_sha256)
            mime = info.mime_type
            if info.kind == "video":
                with tempfile.TemporaryDirectory(prefix="bn-reference-") as d:
                    measured = call(R.measure_video, data, FsPath(d))
            else:
                measured = call(R.measure, data)
        row = call(refs.add, t, b, kind=body.kind, title=body.title, rights=body.rights, rights_note=body.rights_note, expires_on=body.expires_on,
                   asset_sha256=body.asset_sha256, mime_type=mime, measured=measured, primary=body.primary_colour or "",
                   accent=body.accent_colour or "", actor=p.actor_id)
        return full(t, b, row)

    @r.post("/logo", status_code=201, response_model=ReferenceOut, openapi_extra={"requestBody": {"required": True, "content": {
        "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    async def add_logo(request: Request, brand_id: str | None = Query(default=None, max_length=128), variant: LG.Variant = "any",
                       rights: Literal["own", "licensed", "permission"] = Query(), rights_confirmed: bool = False,
                       rights_note: str = Query(default="", max_length=500), expires_on: date | None = None,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        if int(request.headers.get("content-length") or 0) > LG.MAX_BYTES:
            raise SandboxError(413, "LOGO_TOO_LARGE", "a logo is a file of at most 5 MB")
        data = await request.body()
        return await run_in_threadpool(_add_logo, authorization, brand_id, data, variant, rights, rights_confirmed, rights_note.strip(), expires_on)

    def _add_logo(authorization: str | None, brand_id: str | None, data: bytes, variant: str, rights: str, confirmed: bool, note: str,
                  until: date | None) -> dict[str, Any]:
        p, t, b = scope(authorization, brand_id, roles=WRITE_ROLES | DECIDE_ROLES, need="uploading the logo needs an editor, publisher or administrator role")
        whole_brand(p)  # what the pictures of every property follow
        svc.require_client_executable(t)
        if not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "a person uploads the logo and confirms the right to use it")
        if not confirmed:
            raise SandboxError(422, "RIGHTS_NOT_CONFIRMED", "confirm that the brand may use this logo")
        if rights != "own" and len(note) < 3:
            raise SandboxError(422, "RIGHTS_NOT_CONFIRMED", "say which licence or whose permission allows the use")
        try:
            png, measured = LG.prepare(data)
        except LG.LogoRefused as e:
            raise SandboxError(e.status, e.code, e.message) from None
        try:
            st = media_jobs.job_store(db=svc.db, owner_check=lambda tt, bb, s: artifacts.access_state(svc.db, tt, bb, s))
            if st is None:
                raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "no place to store files is set up")
            rec = st.put(t, b, png, Provenance(source="manual_upload", recorded_by=p.actor_id), label="brand logo")
            media_jobs.register_outputs(svc.db, st, t, b, [rec.sha256], actor_id=p.actor_id, actor_human=True, roles={rec.sha256: "logo"})
            own = MediaAssetRegistry(svc.db).get(t, b, rec.sha256)
            with svc.db.scoped(t, b) as conn:  # the logo is the brand's, on every page and channel
                asset_scope.name(conn, t, b, own["asset_id"], None, by=p.actor_id)  # type: ignore[index]
        except (MediaStoreError, ValueError) as e:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "the logo could not be stored") from e
        row = call(refs.add, t, b, kind="logo", variant=variant, title={"any": "Logo", "on_dark": "Logo for dark pages", "on_light": "Logo for light pages"}[variant],
                   rights=rights, rights_note=note, expires_on=until, asset_sha256=rec.sha256, mime_type="image/png", measured=measured, actor=p.actor_id)
        return full(t, b, row)

    @r.get("/{reference_id}", response_model=ReferenceOut)
    def one(reference_id: Id, brand_id: str | None = Query(default=None, max_length=128),
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _p, t, b = scope(authorization, brand_id)
        return full(t, b, call(refs.one, t, b, str(uuid.UUID(reference_id))))

    @r.post("/{reference_id}/characteristics", response_model=ReferenceOut)
    def describe(body: CharacteristicsIn, reference_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, body.brand_id, roles=WRITE_ROLES, need="describing a reference needs the publisher or brand_editor role")
        whole_brand(p)  # a changed description takes an approved one out of use
        return full(t, b, call(refs.record, t, b, reference_id, recorded=body.recorded, primary=body.primary_colour, accent=body.accent_colour, actor=p.actor_id))

    @r.post("/{reference_id}/decision", response_model=ReferenceOut)
    def decide(body: DecisionIn, reference_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, body.brand_id, roles=DECIDE_ROLES, need="deciding about a reference needs the approver or administrator role")
        whole_brand(p)  # what the pictures of every property follow
        if not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "a person decides about a reference")
        return full(t, b, call(refs.decide, t, b, reference_id, verdict=body.verdict, reason=body.reason, actor=p.actor_id))

    @r.post("/{reference_id}/archive", response_model=ReferenceOut)
    def archive(body: ReferenceArchiveIn, reference_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, body.brand_id, roles=DECIDE_ROLES | WRITE_ROLES, need="archiving a reference needs an editor or approver role")
        whole_brand(p)  # what the pictures of every property follow
        return full(t, b, call(refs.archive, t, b, reference_id, actor=p.actor_id))

    return r


__all__ = ["build_creative_references_router"]
