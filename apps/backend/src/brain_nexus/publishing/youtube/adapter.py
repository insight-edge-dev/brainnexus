"""YouTube Data API v3 adapter for the universal publishing engine (Mission 39 lane YT; sandbox, pre-T00).

Declared capabilities (sources in ``docs/sandbox/YOUTUBE_INTEGRATION.md``): Shorts and long-form via ``videos.insert``
(resumable protocol), native scheduling via ``status.publishAt`` (private videos only), ``thumbnails.set``, receipt
verification and reconciliation by ``videos.list``/upload-session status query, analytics via the Analytics and
Reporting APIs. There is no documented ``videos.insert`` field that marks a video as a Short: the format only selects
the validation rules (duration <= 180 s).

Every delivery is reached only through ``publishing.gate.PublishGate.publish`` (sandbox mode; the engine passes this
adapter as the per-call delivery). With the mock transport every receipt is ``synthetic: true``. The gate has no live
mode, so a delivery over any other transport is refused here (``REAL_SEND_REQUIRES_LIVE_GATE``, Mission 42) before the
asset is read, a token is refreshed or a single request is made: checking the receipt afterwards would be too late. Mission 47: the one
exception is a send the gate allowed in live mode (``DeliveryContext.live``, with its check before every request that counts).

Mission 44, one job makes at most one video:

* the session URI is stored before the first byte; a later attempt, on any worker, continues that session. A resumable
  session yields one video, so two senders of one session cannot make two;
* ``DeliveryContext.check`` runs before the session is opened and before every chunk;
* the video, its cover and its caption track are checked alike (``material``), and their facts are measured (``files``);
* a Short gets its cover only after YouTube finished processing it (Google: earlier it may be lost). Until then the job is
  not published but waits (``VIDEO_PROCESSING``); the lookup that finds the video processed sets the cover;
* the session is marked ``UNCERTAIN`` before the final chunk leaves. From then on a video may exist: if the session can
  no longer be queried the outcome stays unknown (reconciliation, then a person) and nothing is uploaded again.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.infra.db import Database
from brain_nexus.publishing.engine.contracts import (REAL_SEND_REFUSED, AccountCheck, Capabilities, DeliveryContext,
                                                     DeliveryResult, Issue, ReconcileResult, SendRefused)
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.limits import PT, quota_day
from brain_nexus.publishing.youtube import files, quota
from brain_nexus.publishing.youtube.connections import YouTubeConnectionStore, YouTubeError
from brain_nexus.publishing.youtube.google_api import GoogleApiError
from brain_nexus.publishing.youtube.upload import ResumableUploader, UploadInterrupted, UploadState
from brain_nexus.publishing.youtube.vault import VaultError, make_ref

SOURCES = ("https://developers.google.com/youtube/v3/docs/videos/insert",
           "https://developers.google.com/youtube/v3/docs/videos",
           "https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol",
           "https://developers.google.com/youtube/v3/docs/thumbnails/set",
           "https://developers.google.com/youtube/v3/docs/captions/insert",
           "https://developers.google.com/youtube/v3/determine_quota_cost")
MAX_INTERRUPTIONS = 3
MAX_THUMBNAIL_BYTES = 50 * 1024 * 1024   # thumbnails.set, documented limit since 2026-09 (read 2026-12-25)
MAX_CAPTION_BYTES = 100 * 1024 * 1024    # captions.insert, documented limit
CAPTION_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
OPENNESS = {"private": 0, "unlisted": 1, "public": 2}
PROCESSING = "VIDEO_PROCESSING"          # the video exists, YouTube is not finished with it (workflows.publication waits)
WAITING = "WAITING_FOR_PROCESSING"       # receipt: the cover is set as soon as it is
BAD_UPLOAD = frozenset({"failed", "rejected", "deleted"})
RETRYABLE = frozenset({"RATE_LIMITED", "TEMPORARY_UNAVAILABLE", "QUOTA_EXCEEDED"})


def caption_track_ok(b: bytes) -> bool:
    """A text subtitle file (SRT or WebVTT) with at least one timed cue."""
    try:
        return 0 < len(b) <= MAX_CAPTION_BYTES and "-->" in b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False


class AssetSource(Protocol):
    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes: ...


class AssetUnavailable(RuntimeError):
    pass


def _seconds_to_pt_midnight(now: datetime) -> float:
    local = now.astimezone(PT)
    nxt = (local + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
    return max(60.0, (nxt - local).total_seconds())


def video_body(m: formats.YouTubeMetadata) -> dict[str, Any]:
    """The documented ``video`` resource (camelCase on the Google wire only)."""
    snippet: dict[str, Any] = {"title": m.title, "description": m.description, "tags": list(m.tags)}
    if m.category_id:
        snippet["categoryId"] = m.category_id
    if m.language:
        snippet |= {"defaultLanguage": m.language, "defaultAudioLanguage": m.language}
    status: dict[str, Any] = {"privacyStatus": m.privacy_status}
    if m.publish_at is not None:
        at = m.publish_at if m.publish_at.tzinfo else m.publish_at.replace(tzinfo=timezone.utc)
        status["publishAt"] = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    if m.self_declared_made_for_kids is not None:
        status["selfDeclaredMadeForKids"] = m.self_declared_made_for_kids
    if m.contains_synthetic_media is not None:
        status["containsSyntheticMedia"] = m.contains_synthetic_media
    paid = {} if m.paid_promotion is None else {"paidProductPlacementDetails": {"hasPaidProductPlacement": m.paid_promotion}}
    return {"snippet": snippet, "status": status, **paid}


@dataclass
class YouTubeAdapter:
    db: Database
    connections: YouTubeConnectionStore
    assets: AssetSource
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    processing_polls: int = 3
    platform: str = "youtube"

    # ---- declaration -----------------------------------------------------------------------------------------
    def capabilities(self) -> Capabilities:
        t = self.connections.transport
        return Capabilities(platform="youtube", adapter="youtube_data_api_v3", formats=("short_video", "long_video"),
                            native_scheduling=True, receipt_lookup=True, reconcile_by_lookup=True,
                            resumable_upload=True, thumbnails=True, analytics=True, oauth=True,
                            delivery_queue="publisher", max_attempts=3, transport=t.name, synthetic=t.synthetic,
                            sources=SOURCES)

    @property
    def _cfg(self):
        return self.connections.config

    def check_account(self, tenant_id: str, account_id: str) -> AccountCheck:
        c = self.connections.connection(tenant_id, account_id)
        if c is None:
            return AccountCheck(False, "ACCOUNT_NOT_CONNECTED", "no YouTube connection for this account")
        if c["status"] == "revoked":
            return AccountCheck(False, "ACCOUNT_REVOKED", "the YouTube authorization was revoked")
        if c["status"] != "connected":
            return AccountCheck(False, "ACCOUNT_NEEDS_REAUTH", c.get("last_health_code") or "reconnect required")
        return AccountCheck(True)

    def destination(self, tenant_id: str, account_id: str) -> str | None:
        """The channel the account is bound to (stored on the job when it is accepted)."""
        c = self.connections.connection(tenant_id, account_id)
        return c["youtube_channel_id"] if c is not None else None

    @staticmethod
    def confirm_absent(conn: Any, ctx: DeliveryContext) -> None:
        """A person confirmed that no video exists: the job's sessions no longer count as an uncertain upload."""
        conn.execute(text("UPDATE youtube_upload_sessions SET state='FAILED', updated_at=now() WHERE job_id=:j"
                          " AND state IN ('UNCERTAIN', 'COMPLETE')"), {"j": uuid.UUID(ctx.job_id)})

    def _token_of_channel(self, ctx: DeliveryContext) -> tuple[str, dict[str, Any]] | None:
        """An access token that Google confirms to belong to the bound channel, or None when it does not."""
        token, c = self.connections.access_token(ctx.tenant_id, ctx.account_id)
        self._reserve(ctx, "channels.list")
        try:
            mine = self.connections.api().my_channels(token)
        except GoogleApiError as e:
            if e.code != "UNAUTHENTICATED":
                raise
            # the stored access token was rejected (revoked/rotated at Google): refresh once and retry
            token, c = self.connections.access_token(ctx.tenant_id, ctx.account_id, force_refresh=True)
            mine = self.connections.api().my_channels(token)
        return (token, c) if [m.get("id") for m in mine] == [c["youtube_channel_id"]] else None

    def _meta(self, content: dict[str, Any]) -> formats.YouTubeMetadata:
        return formats.YouTubeMetadata.model_validate(content)

    def validate(self, content: dict[str, Any], fmt: str, *, now: datetime) -> list[Issue]:
        try:
            m = self._meta(content)
        except ValidationError as e:
            return [Issue("CONTRACT_INVALID", ".".join(str(x) for x in err["loc"]) or "content", "error",
                          str(err["msg"])[:200]) for err in e.errors()[:20]]
        out = [Issue(i.code, i.field, i.severity, i.message) for i in formats.validate_youtube(m, now=now).issues]
        if m.format != fmt:
            out.append(Issue("FORMAT_MISMATCH", "format", "error", f"content format {m.format} != job format {fmt}"))
        if m.width is None or m.height is None:
            out.append(Issue("FILE_NOT_MEASURED", "width", "error" if m.format == "short_video" else "warning",
                             "the size of the picture could not be read from the stored file"))
        return out

    def measured(self, tenant_id: str, brand_id: str, content: dict[str, Any], asset_sha256: str) -> dict[str, Any]:
        """The content with the facts of the stored files; typed ones are dropped (Mission 44)."""
        def facts(sha: Any, keys: tuple[str, ...]) -> dict[str, Any] | None:
            return files.only(files.of_stored(self.db, self.assets, tenant_id, brand_id, sha), keys) if sha else None

        return files.fill(content, facts(content.get("media_sha256") or asset_sha256, files.VIDEO),
                          facts(content.get("thumbnail_sha256"), files.COVER))

    @staticmethod
    def material(conn: Any, job: dict[str, Any]) -> tuple[str, str] | None:
        """Why one of the files or words of this job may not be sent (test material, approval, rights)."""
        from brain_nexus.publishing.youtube import from_approved

        return from_approved.refusal(conn, job["tenant_id"], job["brand_id"], job["approval_id"], job["asset_sha256"],
                                     job["content"])

    def policy(self, content: dict[str, Any], fmt: str) -> list[Issue]:
        m = self._meta(content)
        out = []
        if m.contains_synthetic_media is None:
            out.append(Issue("SYNTHETIC_MEDIA_UNDECLARED", "contains_synthetic_media", "error",
                             "decide the altered/synthetic content disclosure before publishing"))
        if m.self_declared_made_for_kids is None:
            out.append(Issue("AUDIENCE_UNDECLARED", "self_declared_made_for_kids", "error",
                             "the made-for-kids declaration must be decided by the channel owner"))
        return out

    def budget_check(self, ctx: DeliveryContext, *, now: datetime) -> str | None:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            u = quota.usage(conn, quota_day(now))
        if u["videos.insert"] + 1 > self._cfg.daily_uploads:
            return "QUOTA_EXHAUSTED"
        need = 2 + (quota.COST["thumbnails.set"] if ctx.content.get("thumbnail_sha256") else 0)
        need += quota.COST["captions.insert"] if ctx.content.get("captions_sha256") else 0
        if u["default"] + need > self._cfg.daily_units:
            return "QUOTA_EXHAUSTED"
        return None

    # ---- helpers ---------------------------------------------------------------------------------------------
    def _reserve(self, ctx: DeliveryContext, method: str) -> None:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            quota.reserve(conn, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, method=method, at=self.clock(),
                          daily_units=self._cfg.daily_units, daily_uploads=self._cfg.daily_uploads,
                          source=self._cfg.quota_source, synthetic=self.connections.transport.synthetic,
                          job_id=ctx.job_id)

    def _session(self, ctx: DeliveryContext) -> dict[str, Any] | None:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            r = conn.execute(text("SELECT * FROM youtube_upload_sessions WHERE job_id=:j ORDER BY attempt DESC LIMIT 1"),
                             {"j": uuid.UUID(ctx.job_id)}).mappings().first()
        return dict(r) if r else None

    def _session_uri(self, ctx: DeliveryContext, s: dict[str, Any]) -> str | None:
        if not s.get("session_ref"):
            return None
        try:
            with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
                uri, _ = self.connections.vault().get(conn, tenant_id=ctx.tenant_id, ref=s["session_ref"])
            return uri
        except (VaultError, YouTubeError):
            return None

    def _save_session(self, ctx: DeliveryContext, *, total: int, uri: str | None = None, state: str | None = None,
                      confirmed: int | None = None, video_id: str | None = None, interrupted: bool = False) -> None:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            ref = None
            if uri is not None:
                ref = make_ref(ctx.tenant_id, "upload_session", f"{ctx.job_id}-{ctx.attempt}")
                self.connections.vault().put(conn, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, ref=ref,
                                             kind="upload_session", secret=uri,
                                             expires_at=self.clock() + timedelta(days=7))
                conn.execute(text(
                    "INSERT INTO youtube_upload_sessions (tenant_id, brand_id, job_id, attempt, session_ref, total_bytes,"
                    " chunk_bytes, state) VALUES (:t, :b, :j, :a, :r, :n, :c, 'OPEN') ON CONFLICT (job_id, attempt) DO"
                    " UPDATE SET session_ref=EXCLUDED.session_ref, state='OPEN', confirmed_bytes=0, updated_at=now()"),
                    {"t": ctx.tenant_id, "b": ctx.brand_id, "j": uuid.UUID(ctx.job_id), "a": ctx.attempt, "r": ref,
                     "n": total, "c": self._cfg.chunk_bytes})
                return
            sets, args = ["updated_at=now()"], {"j": uuid.UUID(ctx.job_id), "a": ctx.attempt}
            if state is not None:
                sets.append("state=:s")
                args["s"] = state
            if confirmed is not None:
                sets.append("confirmed_bytes=:cb")
                args["cb"] = confirmed
            if video_id is not None:
                sets.append("video_id=:v")
                args["v"] = video_id
            if interrupted:
                sets.append("interruptions=interruptions+1")
            conn.execute(text(f"UPDATE youtube_upload_sessions SET {', '.join(sets)} WHERE job_id=:j AND attempt=:a"),
                         args)

    def _receipt(self, ctx: DeliveryContext, video: dict[str, Any], channel_id: str, total: int,
                 thumbnail: str | None, captions: str | None = None) -> dict[str, Any]:
        st = video.get("status") or {}
        return {"delivery_ref": f"youtube:{video.get('id')}", "platform": "youtube", "video_id": video.get("id"),
                "channel_id": channel_id, "upload_status": st.get("uploadStatus"),
                "privacy_status": st.get("privacyStatus"), "publish_at": st.get("publishAt"),
                "processing_status": (video.get("processingDetails") or {}).get("processingStatus"),
                "bytes_uploaded": total, "asset_sha256": ctx.asset_sha256,
                "file_sha256": ctx.content.get("media_sha256") or ctx.asset_sha256, "thumbnail": thumbnail,
                "captions": captions, "requested_privacy": ctx.content.get("privacy_status") or "private",
                "url": f"https://www.youtube.com/watch?v={video.get('id')}",
                "transport": self.connections.transport.name, "synthetic": self.connections.transport.synthetic,
                "source": "SYNTHETIC" if self.connections.transport.synthetic else "PROVIDER"}

    def _poll(self, token: str, video_id: str) -> dict[str, Any] | None:
        last = None
        for _ in range(max(1, self.processing_polls)):
            items = self.connections.api().videos(token, [video_id])
            if not items:
                return last
            last = items[0]
            if (last.get("processingDetails") or {}).get("processingStatus") in ("succeeded", "failed", "terminated"):
                break
        return last

    @staticmethod
    def _processing(video: dict[str, Any]) -> str:
        """``processing`` | ``succeeded`` | ``failed`` as YouTube reports it; without a report the upload status counts."""
        st = (video.get("processingDetails") or {}).get("processingStatus")
        if st in ("failed", "terminated"):
            return "failed"
        up = (video.get("status") or {}).get("uploadStatus")
        return "succeeded" if st == "succeeded" or (st is None and up == "processed") else "processing"

    def _set_cover(self, ctx: DeliveryContext, token: str, vid: str, m: formats.YouTubeMetadata, image: bytes) -> str:
        """The video exists: whatever happens here is written on the receipt and never fails the publication."""
        try:
            ctx.check()  # an approval withdrawn during a long upload also stops the cover
            self._reserve(ctx, "thumbnails.set")
            self.connections.api().set_thumbnail(token, vid, image, m.thumbnail_mime or "image/jpeg")
            return "SET"
        except (quota.QuotaExceeded, GoogleApiError, SendRefused) as e:
            return f"NOT_SET:{getattr(e, 'code', 'QUOTA_EXCEEDED')}"

    def _late_cover(self, ctx: DeliveryContext, token: str, vid: str, video: dict[str, Any], ours: bool) -> str | None:
        """The cover of a video a lookup found: set once, and for a Short only when its processing is finished. ``ours``:
        this job's own upload made the video; one a person merely named never gets a cover from here."""
        had = (ctx.receipt or {}).get("thumbnail")
        if had not in (None, WAITING):
            return had
        m = self._meta(ctx.content)
        if not m.thumbnail_sha256:
            return None
        done = self._processing(video)
        if done == "failed" or not ours:
            return "NOT_SET:PROCESSING_FAILED" if ours else "NOT_SET:NOT_THE_UPLOAD_OF_THIS_JOB"
        real = self.connections.transport.synthetic is not True
        if ctx.guard is None or (real and not ctx.live) or (formats.is_short(m) and done != "succeeded"):
            return WAITING
        try:
            image = self.assets.get(ctx.tenant_id, ctx.brand_id, m.thumbnail_sha256)
        except Exception:  # noqa: BLE001
            return "NOT_SET:THUMBNAIL_UNAVAILABLE"
        if hashlib.sha256(image).hexdigest() != m.thumbnail_sha256:
            return "NOT_SET:THUMBNAIL_HASH_MISMATCH"
        return self._set_cover(ctx, token, vid, m, image)

    # ---- delivery --------------------------------------------------------------------------------------------
    def deliver(self, ctx: DeliveryContext) -> DeliveryResult:
        try:
            return self._deliver(ctx)
        except YouTubeError as e:
            terminal = e.code in ("ACCOUNT_NEEDS_REAUTH", "ACCOUNT_NOT_CONNECTED", "TOKEN_KEY_MISSING",
                                  "TOKEN_KEY_INVALID", "CREDENTIAL_MISSING", "CREDENTIAL_UNDECRYPTABLE")
            return DeliveryResult("FAILED_TERMINAL" if terminal else "FAILED_RETRYABLE", e.code)

    def _deliver(self, ctx: DeliveryContext) -> DeliveryResult:
        # before any side effect: an upload cannot be undone. A stand-in never answers for a real release, and the other way round
        if (self.connections.transport.synthetic is not True) != (ctx.live and ctx.guard is not None):
            return DeliveryResult("FAILED_TERMINAL", REAL_SEND_REFUSED)
        # the video: of a piece, the finished file its approval covers (``material`` proves that); else the job's own hash
        file_sha = ctx.content.get("media_sha256") or ctx.asset_sha256
        try:
            data = self.assets.get(ctx.tenant_id, ctx.brand_id, file_sha)
        except Exception:  # noqa: BLE001 - absent / corrupt asset: never upload anything else
            return DeliveryResult("FAILED_TERMINAL", "ASSET_UNAVAILABLE")
        if hashlib.sha256(data).hexdigest() != file_sha:
            return DeliveryResult("FAILED_TERMINAL", "ASSET_HASH_MISMATCH")
        cover = {k: v for k, v in ctx.content.items() if k in files.COVER}
        m = self._meta(files.fill(ctx.content, files.only(files.of_bytes(data), files.VIDEO), cover))
        if (bad := next((i for i in formats.youtube_file_issues(m) if i.severity == "error"), None)):
            return DeliveryResult("FAILED_TERMINAL", f"FILE_{bad.code}"[:64])  # the bytes are not what the job was made for
        thumb = None
        if m.thumbnail_sha256:
            try:
                thumb = self.assets.get(ctx.tenant_id, ctx.brand_id, m.thumbnail_sha256)
            except Exception:  # noqa: BLE001
                return DeliveryResult("FAILED_TERMINAL", "THUMBNAIL_UNAVAILABLE")
            if hashlib.sha256(thumb).hexdigest() != m.thumbnail_sha256:
                return DeliveryResult("FAILED_TERMINAL", "THUMBNAIL_HASH_MISMATCH")
            if not 0 < len(thumb) <= MAX_THUMBNAIL_BYTES:
                return DeliveryResult("FAILED_TERMINAL", "THUMBNAIL_TOO_LARGE")
            if (seen := files.only(files.of_bytes(thumb), files.COVER)) is None:
                return DeliveryResult("FAILED_TERMINAL", "THUMBNAIL_NOT_AN_IMAGE")
            m = m.model_copy(update=seen)
        track = None
        if m.captions_sha256:  # checked before the upload: a wrong subtitle file never leaves a half-finished video
            try:
                track = self.assets.get(ctx.tenant_id, ctx.brand_id, m.captions_sha256)
            except Exception:  # noqa: BLE001
                return DeliveryResult("FAILED_TERMINAL", "CAPTIONS_UNAVAILABLE")
            if hashlib.sha256(track).hexdigest() != m.captions_sha256:
                return DeliveryResult("FAILED_TERMINAL", "CAPTIONS_HASH_MISMATCH")
            if not caption_track_ok(track):
                return DeliveryResult("FAILED_TERMINAL", "CAPTIONS_NOT_A_SUBTITLE_FILE")
        try:
            who = self._token_of_channel(ctx)
        except quota.QuotaExceeded:
            return DeliveryResult("FAILED_RETRYABLE", "QUOTA_EXCEEDED",
                                  retry_after_s=_seconds_to_pt_midnight(self.clock()))
        except GoogleApiError as e:
            if e.code == "QUOTA_EXCEEDED":  # Mission 48 (R3.12): the platform says so itself; the next try is after its new day began
                return DeliveryResult("FAILED_RETRYABLE", e.code, retry_after_s=_seconds_to_pt_midnight(self.clock()))
            if e.code == "PERMISSION_DENIED":  # a person has to look at the channel or its permission; another try changes nothing
                return DeliveryResult("FAILED_TERMINAL", "ACCOUNT_PERMISSION_DENIED")
            return DeliveryResult("FAILED_RETRYABLE", f"CHANNEL_CHECK_{e.code}"[:64], retry_after_s=e.retry_after_s)
        if who is None:
            return DeliveryResult("FAILED_TERMINAL", "ACCOUNT_CHANNEL_MISMATCH")
        token, conn_row = who
        channel_id = conn_row["youtube_channel_id"]
        up = ResumableUploader(self.connections.api(), self._cfg.chunk_bytes)
        total, mime = len(data), m.mime_type or "application/octet-stream"
        # Crash recovery: the job's latest session continues from what the platform confirms, whichever attempt opened it.
        prior = self._session(ctx)
        if prior and prior["total_bytes"] != total:
            return DeliveryResult("FAILED_TERMINAL", "UPLOAD_SESSION_MISMATCH")
        row, uri, uncertain = ctx, None, False
        state = UploadState("INCOMPLETE", 0)
        if prior and prior["state"] == "COMPLETE" and prior["video_id"]:
            row = replace(ctx, attempt=prior["attempt"])
            state = UploadState("COMPLETE", total, {"id": prior["video_id"]})
        elif prior and prior["state"] != "EXPIRED" and not prior["video_id"]:
            row, uncertain = replace(ctx, attempt=prior["attempt"]), prior["state"] == "UNCERTAIN"
            uri = self._session_uri(ctx, prior)
            if uri is not None:
                try:
                    state = up.query(uri, token, total)
                except GoogleApiError:
                    return DeliveryResult(*(("AMBIGUOUS", "UPLOAD_OUTCOME_UNKNOWN") if uncertain else
                                            ("FAILED_RETRYABLE", "UPLOAD_INTERRUPTED")))
            if (uri is None or state.status == "EXPIRED") and uncertain:
                return DeliveryResult("AMBIGUOUS", "UPLOAD_SESSION_LOST")
            if uri is None or state.status == "EXPIRED":  # the final chunk never left: no video can exist
                if uri is not None:
                    self._save_session(row, total=total, state="EXPIRED")
                row, uri, state = ctx, None, UploadState("INCOMPLETE", 0)

        def before(final: bool) -> None:
            ctx.check()
            if final:  # stored first: whatever happens from here on, this upload may have become a video
                self._save_session(row, total=total, state="UNCERTAIN")

        def progress(n: int) -> None:
            self._save_session(row, total=total, confirmed=n, state="OPEN" if n < total else None)

        try:
            if not uri and state.status == "INCOMPLETE":
                ctx.check()
                try:
                    self._reserve(ctx, "videos.insert")
                except quota.QuotaExceeded:
                    return DeliveryResult("FAILED_RETRYABLE", "QUOTA_EXCEEDED",
                                          retry_after_s=_seconds_to_pt_midnight(self.clock()))
                uri = up.init_session(token, video_body(m), total, mime)
                self._save_session(ctx, total=total, uri=uri)
            interruptions, refreshed = 0, False
            while state.status == "INCOMPLETE":
                uncertain = False  # the platform just said it does not have every byte
                try:
                    state = up.send(uri, token, data, state.next_offset, on_progress=progress, before=before)
                except GoogleApiError as e:
                    if e.code != "UNAUTHENTICATED" or refreshed:
                        raise
                    refreshed = True  # the access token ran out during a long upload: renew it once and go on
                    token, conn_row = self.connections.access_token(ctx.tenant_id, ctx.account_id, force_refresh=True)
                    state = up.query(uri, token, total)
                except UploadInterrupted as ui:
                    interruptions += 1
                    uncertain = ui.final
                    self._save_session(row, total=total, interrupted=True)
                    try:
                        state = up.query(uri, token, total)  # resume via the documented status query
                    except GoogleApiError:
                        if ui.final:
                            return DeliveryResult("AMBIGUOUS", "UPLOAD_OUTCOME_UNKNOWN",
                                                  detail={"interruptions": interruptions})
                        return DeliveryResult("FAILED_RETRYABLE", "UPLOAD_INTERRUPTED")
                    if state.status == "INCOMPLETE":
                        self._save_session(row, total=total, state="OPEN")
                    if interruptions > MAX_INTERRUPTIONS and state.status == "INCOMPLETE":
                        return DeliveryResult("FAILED_RETRYABLE", "UPLOAD_INTERRUPTED")
                if state.status == "EXPIRED" and uncertain:  # the final chunk left and nobody can say what came of it
                    return DeliveryResult("AMBIGUOUS", "UPLOAD_SESSION_LOST")
                if state.status == "EXPIRED":
                    self._save_session(row, total=total, state="EXPIRED")
                    return DeliveryResult("FAILED_RETRYABLE", "UPLOAD_SESSION_EXPIRED")
        except GoogleApiError as e:  # an answer of the platform (a lost answer is UploadInterrupted): no video exists
            code = e.code
            self._save_session(row, total=total, state="OPEN" if code in RETRYABLE else "FAILED")
            if e.code == "UNKNOWN_OUTCOME":  # session init lost: no bytes sent, no video can exist
                return DeliveryResult("FAILED_RETRYABLE", "UPLOAD_INIT_LOST")
            return DeliveryResult("FAILED_RETRYABLE" if code in RETRYABLE else "FAILED_TERMINAL", code,
                                  retry_after_s=_seconds_to_pt_midnight(self.clock()) if code == "QUOTA_EXCEEDED"
                                  else e.retry_after_s)
        video = state.video or {}
        vid = video.get("id")
        if not vid:
            return DeliveryResult("AMBIGUOUS", "UPLOAD_COMPLETE_WITHOUT_ID")
        self._save_session(row, total=total, state="COMPLETE", confirmed=total, video_id=vid)
        short = formats.is_short(m)
        thumb_state = None if thumb is None else WAITING if short else self._set_cover(ctx, token, vid, m, thumb)
        cap_state = None
        if track is not None:
            if CAPTION_SCOPE not in (conn_row.get("granted_scopes") or []):
                cap_state = "NOT_SET:SCOPE_NOT_GRANTED"  # the owner reconnects with the caption permission
            else:
                try:
                    ctx.check()
                    self._reserve(ctx, "captions.insert")
                    self.connections.api().insert_caption(token, vid, m.captions_language or "", m.captions_name, track)
                    cap_state = "SET"
                except (quota.QuotaExceeded, GoogleApiError, SendRefused) as e:
                    cap_state = f"NOT_SET:{getattr(e, 'code', 'QUOTA_EXCEEDED')}"
        try:
            self._reserve(ctx, "videos.list")
            polled = self._poll(token, vid) or video
        except (quota.QuotaExceeded, GoogleApiError):
            polled = video
        if thumb is not None and short and (done := self._processing(polled)) != "processing":
            thumb_state = self._set_cover(ctx, token, vid, m, thumb) if done == "succeeded" else "NOT_SET:PROCESSING_FAILED"
        return DeliveryResult("SUCCEEDED", "OK", platform_ref=vid,
                              receipt=self._receipt(ctx, polled, channel_id, total, thumb_state, cap_state))

    # ---- receipts / reconciliation ----------------------------------------------------------------------
    def verify_receipt(self, ctx: DeliveryContext, receipt: dict[str, Any]) -> tuple[bool, str]:
        vid = receipt.get("video_id")
        if not vid:
            return False, "RECEIPT_WITHOUT_VIDEO_ID"
        try:
            token, c = self.connections.access_token(ctx.tenant_id, ctx.account_id)
            self._reserve(ctx, "videos.list")
            items = self.connections.api().videos(token, [vid])
        except (YouTubeError, GoogleApiError, quota.QuotaExceeded) as e:
            return False, f"RECEIPT_UNVERIFIED_{getattr(e, 'code', 'QUOTA')}"[:64]
        if not items:
            return False, "VIDEO_NOT_FOUND"
        v = items[0]
        if (v.get("snippet") or {}).get("channelId") != c["youtube_channel_id"]:
            return False, "VIDEO_ON_ANOTHER_CHANNEL"
        if (v.get("status") or {}).get("uploadStatus") in BAD_UPLOAD:
            return False, f"UPLOAD_{str(v['status']['uploadStatus']).upper()}"
        # Mission 43: a video that is more visible than approved is never reported as a clean publication
        want, at = ctx.content.get("privacy_status") or "private", ctx.content.get("publish_at")
        due = at is not None and datetime.fromisoformat(str(at).replace("Z", "+00:00")) <= self.clock()
        got = (v.get("status") or {}).get("privacyStatus")
        if not due and OPENNESS.get(got, 2) > OPENNESS.get(want, 0):
            return False, "PRIVACY_MORE_OPEN_THAN_APPROVED"
        # Mission 44: a video YouTube is still working on is not published yet, nor is a Short whose cover still waits
        done = self._processing(v)
        if done == "failed":
            return False, "PROCESSING_FAILED"
        if done == "processing" or receipt.get("thumbnail") == WAITING:
            return False, PROCESSING
        return True, "VERIFIED"

    def _found(self, ctx: DeliveryContext, token: str, video: dict[str, Any], c: dict[str, Any],
               s: dict[str, Any] | None) -> dict[str, Any]:
        """The receipt of a video a lookup found. What an attempt recorded stays; a caption track of which nothing is
        recorded is not claimed and not sent a second time: a person looks in YouTube Studio."""
        had = ctx.receipt or {}
        vid = str(video.get("id"))
        ours = s is not None and s["video_id"] in (None, vid)  # None: found through the upload session itself
        cap = had.get("captions") or ("NOT_CONFIRMED" if ctx.content.get("captions_sha256") else None)
        return self._receipt(ctx, video, c["youtube_channel_id"], had.get("bytes_uploaded") or (s or {}).get("total_bytes") or 0,
                             self._late_cover(ctx, token, vid, video, ours), cap)

    def reconcile(self, ctx: DeliveryContext, *, platform_ref: str | None = None) -> ReconcileResult:
        """Provider lookup before any new attempt: never a blind retry."""
        try:
            token, c = self.connections.access_token(ctx.tenant_id, ctx.account_id)
        except YouTubeError as e:
            return ReconcileResult(None, code=e.code)
        api = self.connections.api()
        s = self._session(ctx)
        if platform_ref:
            try:
                self._reserve(ctx, "videos.list")
                video = next(iter(api.videos(token, [platform_ref])), None)
            except (GoogleApiError, quota.QuotaExceeded):
                return ReconcileResult(None, code="LOOKUP_FAILED")
            ok = video is not None and (video.get("snippet") or {}).get("channelId") == c["youtube_channel_id"]
            if not ok and s is not None and s["video_id"] == platform_ref:
                # Mission 44: this upload did make the video. Not listed (yet) is never a reason to upload it again.
                return ReconcileResult(None, code="VIDEO_NOT_LISTED")
            if not ok:
                return ReconcileResult(False, code="NOT_FOUND_BY_ID")
            return ReconcileResult(True, platform_ref, self._found(ctx, token, video, c, s), "FOUND_BY_ID")
        if s is None:
            return ReconcileResult(False, code="NO_UPLOAD_SESSION")  # nothing was ever sent
        if s["video_id"]:
            return self.reconcile(ctx, platform_ref=s["video_id"])
        uri = self._session_uri(ctx, s)
        if uri is None:
            return ReconcileResult(None if s["state"] == "UNCERTAIN" else False, code="SESSION_UNAVAILABLE")
        try:
            st = ResumableUploader(api, self._cfg.chunk_bytes).query(uri, token, s["total_bytes"])
        except GoogleApiError:
            return ReconcileResult(None, code="SESSION_QUERY_FAILED")
        if st.status == "COMPLETE" and (st.video or {}).get("id"):
            vid = st.video["id"]
            self._save_session(DeliveryContext(**{**ctx.__dict__, "attempt": s["attempt"]}), total=s["total_bytes"],
                               state="COMPLETE", confirmed=s["total_bytes"], video_id=vid)
            try:
                self._reserve(ctx, "videos.list")
                video = next(iter(api.videos(token, [vid])), st.video)
            except (GoogleApiError, quota.QuotaExceeded):
                video = st.video
            return ReconcileResult(True, vid, self._found(ctx, token, video, c, s), "FOUND_BY_SESSION")
        if st.status == "INCOMPLETE":
            return ReconcileResult(False, code="SESSION_INCOMPLETE")  # not all bytes arrived: no video exists
        return ReconcileResult(None if s["state"] == "UNCERTAIN" else False, code="SESSION_EXPIRED")


class StoreAssetSource:
    """The configured media store (local ``BN_MEDIA_STORE_DIR``, S3/Garage or, Mission 41 lane B, Cloudinary),
    resolved lazily. Cloudinary reads are governed by the live activation records (``db``) and pass the DB/RLS owner
    check (``artifacts.access_state``) before any provider request; a refusal is ``AssetUnavailable`` (fail closed)."""

    def __init__(self, db: Any = None):
        self.db = db

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        import os

        from brain_nexus.media import s3_store
        from brain_nexus.media.store import LocalAssetStore, MediaStoreError

        root = os.environ.get("BN_MEDIA_STORE_DIR")
        backend = s3_store.selected_backend()
        if backend == "s3":
            return s3_store.store_from_env(root).get(tenant_id, brand_id, sha)
        if backend == "cloudinary":
            from brain_nexus.media import artifacts

            if self.db is None:
                raise AssetUnavailable("the Cloudinary store needs the database (activation records)")
            try:
                st = s3_store.store_from_env(root, db=self.db, owner_check=lambda t, b, s: artifacts.access_state(
                    self.db, t, b, s))
                return st.get(tenant_id, brand_id, sha)
            except (MediaStoreError, artifacts.AccessRefused) as e:
                raise AssetUnavailable(f"media store refused the read: {getattr(e, 'code', type(e).__name__)}") \
                    from None
        if not root:
            raise AssetUnavailable("media store not configured")
        return LocalAssetStore(root).get(tenant_id, brand_id, sha)


__all__ = ["YouTubeAdapter", "StoreAssetSource", "AssetSource", "video_body"]
