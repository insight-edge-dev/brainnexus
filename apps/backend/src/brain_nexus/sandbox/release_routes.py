"""The routes of a release by hand, the same for every platform that has one (Mission 44 WhatsApp, Mission 45 YouTube; PROPOSED).

| Method | Path below the platform's prefix | Who |
|---|---|---|
| GET | ``/jobs/{job_id}/release`` | internal: is a release by hand possible here, and the last one |
| POST | ``/jobs/{job_id}/release`` | signed-in ``publisher``; closed by default. ``way`` ``application`` (Mission 47): the server uploads it itself |
| POST | ``/releases/{release_id}/review`` · ``/go`` | signed-in ``release_reviewer`` · ``release_human`` |
| POST | ``/releases/{release_id}/place`` · ``/receipt`` · ``/not-placed`` | signed-in ``publisher`` |
| POST | ``/releases/{release_id}/revoke`` | signed-in person with one of these roles |
| GET | ``/jobs/{job_id}/package/download`` | internal: the exact words and files with instructions |
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.sandbox.service import SandboxError, SandboxService
from brain_nexus.sandbox.wire_times import WireTime

_SHA = r"^[0-9a-f]{64}$"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReleaseReason(_M):
    code: str
    message: str


class ReleaseDecision(_M):
    kind: str
    actor_id: str
    reason: str
    evidence_ref: str | None
    evidence_sha256: str | None
    created_at: WireTime


class ReleaseView(_M):
    release_id: str
    brand_id: str
    account_id: str
    job_id: str
    approval_id: str
    asset_sha256: str
    content_sha256: str
    platform: Literal["whatsapp", "youtube", "telegram", "facebook"]
    channel_url: str
    environment: str
    state: Literal["REQUESTED", "REVIEWED", "GO", "PLACED", "CLOSED", "REVOKED", "EXPIRED"]
    outcome: Literal["PUBLISHED", "NOT_PLACED"] | None
    requested_by: str
    reviewed_by: str | None
    go_by: str | None
    placed_by: str | None
    placement_url: str | None
    expires_at: WireTime
    created_at: WireTime
    updated_at: WireTime
    way: Literal["by_hand", "application"] = "by_hand"
    planned_at: WireTime | None = None
    visibility: Literal["private", "unlisted", "public"] | None = None
    authorization_id: str | None = Field(default=None, description="the standing permission a hand-over rests on")
    decisions: list[ReleaseDecision]


class EarlierPost(_M):
    job_id: str
    text: str
    went_out_at: str | None
    sure: bool = Field(description="false: it may have gone out; its result is not known yet")
    share: float


class AlikeWord(_M):
    by: str
    at: str
    reason: str


class Alike(_M):
    """Earlier posts of the channel that say nearly the same as this one (G46-14)."""

    text: str
    posts: list[EarlierPost]
    confirmed: AlikeWord | None


class AlikeBody(_M):
    like: list[str] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=3, max_length=500)


class StillMissing(_M):
    """What stands between this and a real upload, in plain words, and who can give it."""

    code: str
    what: str
    who: str


class UploadStand(_M):
    """Mission 47: the upload of this job by the application itself."""

    switched_on: bool
    ready: bool
    basis: Literal["GO", "STANDING"] | None
    missing: list[StillMissing]


class ReleaseStatus(_M):
    open: bool
    reasons: list[ReleaseReason]
    release: ReleaseView | None
    alike: Alike | None
    upload: UploadStand | None = None
    roles: dict[str, str]


class ReleaseRequestBody(_M):
    channel_url: str = Field(default="", max_length=200, description="by hand, the first time: the link of the channel. Later the last one counts")
    reason: str = Field(min_length=3, max_length=500)
    way: Literal["by_hand", "application"] = "by_hand"


class ReleasePlaceBody(_M):
    asset_sha256: str = Field(pattern=_SHA)
    content_sha256: str = Field(pattern=_SHA)
    reason: str = Field(default="", max_length=500)


class ReleaseSignBody(ReleasePlaceBody):
    """The decision itself is the record. Only a record that is kept somewhere else is named, with its checksum."""

    reason: str = Field(min_length=3, max_length=500)
    evidence_ref: str | None = Field(default=None, min_length=3, max_length=300)
    evidence_sha256: str | None = Field(default=None, pattern=_SHA)


class ReleaseReceiptBody(_M):
    placement_url: str = Field(min_length=10, max_length=300)
    observed_at: datetime | None = Field(default=None, description="when the person saw the post; none: now")
    asset_sha256: str = Field(pattern=_SHA)
    note: str = Field(default="", max_length=500)
    visibility: Literal["private", "unlisted", "public"] | None = None  # YouTube: how the person sees it in YouTube Studio


class ReleaseReasonBody(_M):
    reason: str = Field(min_length=3, max_length=500)


def zipped(s: Any, p: Any, job_id: str, platform: str, archive: Callable[[dict[str, Any], dict[str, bytes]], bytes],
           call: Callable[..., Any]) -> Response:
    """The package as one file. Without every file, unchanged, there is no package."""
    pack, job = call(s.release.package, p, job_id)
    if job["platform"] != platform:
        raise SandboxError(409, f"NOT_A_{platform.upper()}_JOB", "this publication job is for another platform")
    data = {}
    for f in pack["files"]:
        try:
            data[f["sha256"]] = s.whatsapp_adapter.assets.get(job["tenant_id"], job["brand_id"], f["sha256"])
        except Exception:  # noqa: BLE001 - whatever the store says: without its files there is no package
            data[f["sha256"]] = b""
        if hashlib.sha256(data[f["sha256"]]).hexdigest() != f["sha256"]:
            raise SandboxError(409, "FILE_UNAVAILABLE", "an approved file cannot be read from the media library")
    return Response(archive(pack, data), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{platform}-package-{job_id[:8]}.zip"', "Cache-Control": "no-store"})


def release_routes(r: APIRouter, svc: SandboxService, S: Callable[[Request], Any], call: Callable[..., Any]) -> None:
    """Adds them to the router of a platform. The steps know the platform from the job itself."""
    @r.get("/jobs/{job_id}/release", response_model=ReleaseStatus)
    def release_status(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.status, svc.principal(authorization), job_id)

    @r.post("/jobs/{job_id}/release", status_code=201, response_model=ReleaseView)
    def release_request(job_id: str, body: ReleaseRequestBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.request, svc.principal(authorization), job_id, **body.model_dump())

    @r.post("/releases/{release_id}/review", response_model=ReleaseView)
    def release_review(release_id: str, body: ReleaseSignBody, request: Request,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.review, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/go", response_model=ReleaseView)
    def release_go(release_id: str, body: ReleaseSignBody, request: Request,
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.go, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/place", response_model=ReleaseView)
    def release_place(release_id: str, body: ReleasePlaceBody, request: Request,
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.place, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/receipt", response_model=ReleaseView)
    def release_receipt(release_id: str, body: ReleaseReceiptBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.receipt, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/not-placed", response_model=ReleaseView)
    def release_not_placed(release_id: str, body: ReleaseReasonBody, request: Request,
                           authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.not_placed, svc.principal(authorization), release_id, reason=body.reason)

    @r.post("/releases/{release_id}/revoke", response_model=ReleaseView)
    def release_revoke(release_id: str, body: ReleaseReasonBody, request: Request,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.revoke, svc.principal(authorization), release_id, reason=body.reason)


__all__ = ["ReleaseStatus", "ReleaseView", "StillMissing", "release_routes", "zipped"]
