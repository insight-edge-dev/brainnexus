"""What the adapters of Telegram and Facebook share behind the one gateway (Mission 48, T51; PROPOSED).

A job makes at most one post. The order of a delivery:

1. A stand-in never answers for a real release, and the real way never for a rehearsal.
2. The bytes of every file are read, their hash and their form are checked. Nothing else is ever sent.
3. ``channel_sends`` is asked: an unclear send stays unclear (``SEND_OUTCOME_UNKNOWN``) and a finished one is its receipt. Neither is sent again.
4. The platform confirms the key, exactly the bound channel and the right to post (``channel_store.verified``).
5. Files that are handed over first (Facebook) leave; without the last request they make no post.
6. The check of the engine (approval, permission, kill switch, switch of the owner …), then ``UNCERTAIN`` is written, then the one request leaves.
7. Its answer closes the record. Without a usable answer it stays ``UNCERTAIN`` and only a lookup, or a person who looked, settles it.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from brain_nexus.infra.db import Database
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.publishing.engine.contracts import (
    REAL_SEND_REFUSED,
    AccountCheck,
    Capabilities,
    DeliveryContext,
    DeliveryResult,
    Issue,
    ReconcileResult,
)
from brain_nexus.publishing.platforms import channel_posts as posts
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.channel_store import (
    HELD,
    NEEDS_REAUTH,
    OTHER_CHANNEL,
    RIGHT_MISSING,
    ChannelError,
    ChannelStore,
)
from brain_nexus.publishing.platforms.channel_transport import UNSURE, ChannelApiError

UNKNOWN = "SEND_OUTCOME_UNKNOWN"
PROCESSING = "VIDEO_PROCESSING"  # youtube.adapter.PROCESSING: ``workflows.publication`` waits and asks again
REFUSED_FILM = "PROCESSING_FAILED"  # the platform took the film and then said that it does not become a post
BY_PERSON = "named_by_a_person"
KIND = {"none": "text", "image": "photo", "album": "album", "video": "video"}


def facts(data: bytes) -> dict[str, Any]:
    i = inspect_bytes(data)
    return {"mime_type": i.mime_type or "application/octet-stream", "file_size_bytes": len(data), "width": i.width or None, "height": i.height or None,
            "duration_seconds": i.duration_ms / 1000 if i.duration_ms else None}


def same_words(a: Any, b: Any) -> bool:
    """A platform may drop spaces at the ends or join line breaks; every word must be there, in order."""
    return " ".join(str(a or "").split()) == " ".join(str(b or "").split())


@dataclass(frozen=True)
class Looked:
    """What the platform says about an unclear send: ``found``, ``absent`` (it says that there is none), ``working``, or ``unknown`` (it cannot say)."""

    state: Literal["found", "absent", "working", "unknown"]
    ref: str | None = None
    answer: dict[str, Any] | None = None
    code: str = "PERSON_MUST_LOOK"


@dataclass
class ChannelAdapter:
    db: Database
    store: ChannelStore
    assets: Any  # youtube.adapter.AssetSource
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    platform = ""
    name = ""
    formats_: ClassVar[tuple[str, ...]] = ()
    lookup = False
    oauth = False
    sources: ClassVar[tuple[str, ...]] = ()

    # ---- what a platform says itself --------------------------------------------------------------------------
    def _prepare(self, ctx: DeliveryContext, token: str, c: dict[str, Any], m: formats.ChannelPost, data: list[bytes], keep: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        """Hand over the files that go before the post. ``keep`` writes what a later lookup needs."""
        return {}

    def _send(self, token: str, c: dict[str, Any], m: formats.ChannelPost, data: list[bytes], prepared: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
        """The one request that makes the post: (its reference, what the platform answered). No reference: it was taken and is worked on.
        ``ChannelApiError`` UNREADABLE when the answer names no post."""
        raise NotImplementedError

    def _find(self, ctx: DeliveryContext, row: dict[str, Any]) -> Looked:
        """Look for the post of an unclear send."""
        return Looked("unknown")

    def _confirm(self, ctx: DeliveryContext, row: dict[str, Any], ref: str) -> Looked | None:
        """A person names the post of an unclear send: what the platform says to it. ``None``: it cannot be asked."""
        return None

    def _verify(self, ctx: DeliveryContext, c: dict[str, Any], row: dict[str, Any]) -> tuple[bool, str]:
        raise NotImplementedError

    def url(self, ref: str) -> str:
        raise NotImplementedError

    def reference(self, c: dict[str, Any], said: str) -> str | None:
        """The reference of a post on exactly this channel, from what a person gives: the reference itself or the link of the post."""
        raise NotImplementedError

    # ---- declaration ------------------------------------------------------------------------------------------
    def capabilities(self) -> Capabilities:
        t = self.store.transport
        return Capabilities(platform=self.platform, adapter=self.name, formats=self.formats_, native_scheduling=False, receipt_lookup=self.lookup,
                            reconcile_by_lookup=self.lookup, resumable_upload=False, thumbnails=False, analytics=True, oauth=self.oauth,
                            delivery_queue="publisher", max_attempts=3, transport=t.name, synthetic=t.synthetic, sources=self.sources)

    def check_account(self, tenant_id: str, account_id: str) -> AccountCheck:
        c = self.store.connection(tenant_id, account_id)
        if c is None:
            return AccountCheck(False, "ACCOUNT_NOT_CONNECTED", f"no {self.store.label} connection for this account")
        if c["status"] == "revoked":
            return AccountCheck(False, "ACCOUNT_REVOKED", "the access was taken back")
        if c["status"] != "connected":
            code = f"ACCOUNT_{c['last_health_code']}" if c["last_health_code"] in ("RIGHT_MISSING", "CHANNEL_MISMATCH", "POLICY_BLOCKED") else NEEDS_REAUTH
            return AccountCheck(False, code, self.store.SAYS.get(c["last_health_code"] or "", "connect the account again"))
        return AccountCheck(True)

    def destination(self, tenant_id: str, account_id: str) -> str | None:
        c = self.store.connection(tenant_id, account_id)
        return c["external_id"] if c is not None else None

    # ---- content ----------------------------------------------------------------------------------------------
    def measured(self, tenant_id: str, brand_id: str, content: dict[str, Any], asset_sha256: str) -> dict[str, Any]:
        """The content with the facts of its stored files in their order; typed ones are dropped."""
        out = {k: v for k, v in content.items() if k != "measured"}
        many = out.get("media_sha256s")
        found = []
        for sha in many if isinstance(many, list) and many else [out["media_sha256"]] if out.get("media_sha256") else []:
            try:
                found.append(facts(self.assets.get(tenant_id, brand_id, sha)))
            except Exception:  # noqa: BLE001 - absent, refused or damaged: no facts, and then the format check says so
                return out
        return {**out, "measured": found} if found else out

    def validate(self, content: dict[str, Any], fmt: str, *, now: datetime) -> list[Issue]:
        try:
            m = formats.ChannelPost.model_validate(content)
        except ValidationError as e:
            return [Issue("CONTRACT_INVALID", ".".join(str(x) for x in err["loc"]) or "content", "error", str(err["msg"])[:200]) for err in e.errors()[:20]]
        out = [Issue(i.code, i.field, i.severity, i.message) for i in formats.validate_channel_post(self.platform, m).issues]
        if (is_ := formats.channel_format(self.platform, m)) != fmt or fmt not in self.formats_:
            out.append(Issue("FORMAT_MISMATCH", "format", "error", f"this post is a {is_}, the job says {fmt}"))
        return out

    @staticmethod
    def material(conn: Any, job: dict[str, Any]) -> tuple[str, str] | None:
        return posts.refusal(conn, job)

    def policy(self, content: dict[str, Any], fmt: str) -> list[Issue]:
        return []

    def budget_check(self, ctx: DeliveryContext, *, now: datetime) -> str | None:
        return None

    # ---- the record -------------------------------------------------------------------------------------------
    def _note(self, ctx: DeliveryContext, state: str | None = None, *, attempt: int | None = None, **kw: Any) -> None:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            posts.note(conn, ctx.job_id, attempt or ctx.attempt, state, **kw)

    def _row(self, ctx: DeliveryContext) -> dict[str, Any] | None:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            return posts.newest(conn, ctx.job_id)

    @staticmethod
    def confirm_absent(conn: Any, ctx: DeliveryContext) -> None:
        """A second person looked at the channel and says that there is no such post: the unclear send does not block a new one any more."""
        r = posts.newest(conn, ctx.job_id)
        if r is not None and r["state"] == posts.SENT:
            from brain_nexus.publishing.engine.service import EngineError

            raise EngineError(409, "POST_IS_KNOWN", "the platform confirmed this post when it was sent: record it as published, also when somebody deleted it later")
        if r is not None and r["state"] == posts.UNCERTAIN:
            posts.note(conn, ctx.job_id, r["attempt"], posts.NOT_SENT, code="PERSON_SAW_NO_POST")

    def _receipt(self, ctx: DeliveryContext, ref: str, answer: dict[str, Any], channel: str, **more: Any) -> dict[str, Any]:
        syn = self.store.transport.synthetic
        want = ctx.content.get("privacy_status") or "public"
        if answer.get(BY_PERSON):
            more["confirmed_by"] = "PERSON"
        return {"delivery_ref": f"{self.platform}:{ref}", "platform": self.platform, "post_id": ref, "channel_id": channel, "url": self.url(ref),
                "asset_sha256": ctx.asset_sha256, "requested_privacy": want, "privacy_status": answer.get("privacy_status", want), "answer": answer,
                "transport": self.store.transport.name, "synthetic": syn, "source": "SYNTHETIC" if syn else "PROVIDER", **more}

    # ---- delivery ---------------------------------------------------------------------------------------------
    def deliver(self, ctx: DeliveryContext) -> DeliveryResult:
        try:
            return self._deliver(ctx)
        except ChannelError as e:
            return self._not_possible(e)

    @staticmethod
    def _not_possible(e: ChannelError) -> DeliveryResult:
        return DeliveryResult("FAILED_RETRYABLE" if e.again else "FAILED_TERMINAL", e.code[:64], retry_after_s=e.retry_after_s)

    def _deliver(self, ctx: DeliveryContext) -> DeliveryResult:
        if (self.store.transport.synthetic is not True) != (ctx.live and ctx.guard is not None):
            return DeliveryResult("FAILED_TERMINAL", REAL_SEND_REFUSED)
        m, data = formats.ChannelPost.model_validate(ctx.content), []
        for sha in m.files:
            try:
                b = self.assets.get(ctx.tenant_id, ctx.brand_id, sha)
            except Exception:  # noqa: BLE001 - absent or damaged: never send anything else
                return DeliveryResult("FAILED_TERMINAL", "ASSET_UNAVAILABLE")
            if hashlib.sha256(b).hexdigest() != sha:
                return DeliveryResult("FAILED_TERMINAL", "ASSET_HASH_MISMATCH")
            data.append(b)
        m = m.model_copy(update={"measured": [formats.ChannelFile.model_validate(facts(b)) for b in data]})
        if (bad := next((i for i in formats.channel_file_issues(self.platform, m) if i.severity == "error"), None)):
            return DeliveryResult("FAILED_TERMINAL", f"FILE_{bad.code}"[:64])
        row = self._row(ctx)
        if row is not None and row["state"] == posts.UNCERTAIN:
            return DeliveryResult("AMBIGUOUS", UNKNOWN)
        if row is not None and row["state"] == posts.SENT:
            return DeliveryResult("SUCCEEDED", platform_ref=row["post_ref"], receipt=self._receipt(ctx, row["post_ref"], row["answer"] or {}, row["external_id"]))
        if row is not None and row["code"] == REFUSED_FILM:
            return DeliveryResult("FAILED_TERMINAL", "FILM_REFUSED_BY_PLATFORM")  # the same film is not handed over a second time
        token, c, _ = self.store.verified(ctx.tenant_id, ctx.account_id)
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            posts.begin(conn, ctx, self.platform, c["external_id"], KIND[m.media_type])
        prepared: dict[str, Any] = {}

        def keep(more: dict[str, Any]) -> None:
            prepared.update(more)
            self._note(ctx, prepared=more)

        try:
            self._prepare(ctx, token, c, m, data, keep)
        except ChannelApiError as e:
            return self._failed(ctx, c, e, counted=False)
        ctx.check()
        self._note(ctx, posts.UNCERTAIN)  # stored first: from here on the post may exist
        try:
            ref, answer = self._send(token, c, m, data, prepared)
        except ChannelApiError as e:
            return self._failed(ctx, c, e, counted=True)
        if ref is None:
            self._note(ctx, code=PROCESSING)
            return DeliveryResult("AMBIGUOUS", PROCESSING)
        self._note(ctx, posts.SENT, post_ref=ref, answer=answer)
        return DeliveryResult("SUCCEEDED", platform_ref=ref, receipt=self._receipt(ctx, ref, answer, c["external_id"]))

    def _failed(self, ctx: DeliveryContext, c: dict[str, Any], e: ChannelApiError, *, counted: bool) -> DeliveryResult:
        said = {"platform_code": e.said if e.code != "OFF" else None}
        if e.code in UNSURE and counted:
            self._note(ctx, code=e.code)
            return DeliveryResult("AMBIGUOUS", UNKNOWN, detail=said)
        self._note(ctx, posts.NOT_SENT, code=e.code)
        if e.code == "OFF":
            return DeliveryResult("FAILED_RETRYABLE", "SENDING_SWITCHED_OFF")
        if e.code == "RATE_LIMITED" or e.code in UNSURE:
            return DeliveryResult("FAILED_RETRYABLE", "RATE_LIMITED" if e.code == "RATE_LIMITED" else "HANDOVER_INTERRUPTED", retry_after_s=e.retry_after_s, detail=said)
        if e.code == "UNAUTHENTICATED":
            self.store.mark(ctx.tenant_id, c, "needs_reauth", "KEY_REFUSED")
            return DeliveryResult("FAILED_TERMINAL", NEEDS_REAUTH, detail=said)
        if e.code == "BLOCKED":
            self.store.mark(ctx.tenant_id, c, "needs_reauth", "POLICY_BLOCKED")
            return DeliveryResult("FAILED_TERMINAL", HELD, detail=said)
        if e.code == "DUPLICATE":
            return DeliveryResult("FAILED_TERMINAL", "DUPLICATE_POST_REFUSED", detail=said)
        try:  # was it the post, or did we lose the right in between?
            self.store.verified(ctx.tenant_id, ctx.account_id)
        except ChannelError as lost:
            return self._not_possible(lost)
        if e.code == "FORBIDDEN":
            self.store.mark(ctx.tenant_id, c, "needs_reauth", "RIGHT_MISSING")
            return DeliveryResult("FAILED_TERMINAL", RIGHT_MISSING, detail=said)
        return DeliveryResult("FAILED_TERMINAL", "POST_REFUSED", detail=said)

    # ---- reconciliation ---------------------------------------------------------------------------------------
    def reconcile(self, ctx: DeliveryContext, *, platform_ref: str | None = None) -> ReconcileResult:
        """Never sends. The record of the send comes first; then the platform, where it can be asked; then a person who looked and names the post."""
        row = self._row(ctx)
        if row is None or row["state"] not in (posts.UNCERTAIN, posts.SENT):
            return ReconcileResult(False, code="NOTHING_WAS_SENT")
        if row["state"] == posts.UNCERTAIN:
            named = None
            if platform_ref is not None:
                if self.reference({"external_id": row["external_id"], "username": None}, platform_ref) != platform_ref:
                    return ReconcileResult(False, code="NOT_ON_THIS_CHANNEL")
                with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
                    if posts.used_elsewhere(conn, ctx.tenant_id, self.platform, platform_ref, uuid.UUID(ctx.job_id)):
                        return ReconcileResult(False, code="POST_OF_ANOTHER_JOB")
                named = platform_ref
            try:
                got = self._confirm(ctx, row, named) if named else self._find(ctx, row)
            except (ChannelError, ChannelApiError) as e:
                return ReconcileResult(None, code=f"LOOKUP_{e.code}"[:40])
            if got is None:  # nobody can be asked: the word of the person who looked counts, and the receipt says so
                got = Looked("found", named, {BY_PERSON: True})
            if got.state == "working":
                self._note(ctx, attempt=row["attempt"], code=PROCESSING)
                return ReconcileResult(None if named else True, got.ref, self._receipt(ctx, str(got.ref), {}, row["external_id"]), PROCESSING)
            if got.state != "found":
                if got.state == "absent" and named is None:
                    self._note(ctx, posts.NOT_SENT, attempt=row["attempt"], code=got.code)
                return ReconcileResult(False if got.state == "absent" else None, code=got.code[:40])
            by_person = bool((got.answer or {}).get(BY_PERSON))
            try:
                self._note(ctx, posts.SENT, attempt=row["attempt"], post_ref=got.ref, answer=got.answer or {}, code="NAMED_BY_A_PERSON" if by_person else
                           "CONFIRMED" if named else "FOUND_BY_LOOKUP")
            except IntegrityError:  # the database knows this post from another job
                return ReconcileResult(False if named else None, code="POST_OF_ANOTHER_JOB")
            row = self._row(ctx) or row
        if platform_ref not in (None, row["post_ref"]):
            return ReconcileResult(False, code="ANOTHER_POST_WAS_MADE")
        return ReconcileResult(True, row["post_ref"], self._receipt(ctx, row["post_ref"], row["answer"] or {}, row["external_id"]), "FOUND_BY_RECORD")

    def verify_receipt(self, ctx: DeliveryContext, receipt: dict[str, Any]) -> tuple[bool, str]:
        """Only a post the platform itself named for this job; then what the platform says about it now, where it can be asked."""
        row = self._row(ctx)
        if row is not None and row["state"] == posts.UNCERTAIN and row["code"] == PROCESSING:
            return False, PROCESSING
        if row is None or row["state"] != posts.SENT or receipt.get("post_id") != row["post_ref"]:
            return False, "RECEIPT_WITHOUT_ANSWER"
        c = self.store.connection(ctx.tenant_id, ctx.account_id)
        if c is None or c["external_id"] != row["external_id"]:
            return False, OTHER_CHANNEL.removeprefix("ACCOUNT_")
        try:
            return self._verify(ctx, c, row)
        except (ChannelError, ChannelApiError) as e:
            return False, f"RECEIPT_UNVERIFIED_{e.code}"[:64]


__all__ = ["PROCESSING", "UNKNOWN", "ChannelAdapter", "Looked", "facts", "same_words"]
