"""The website behind the same engine and the same gate as every other place (Mission 45; G46-09, D47-13; PROPOSED).

Nothing here decides who may publish: the engine and the gate ask for the approval, the role, the kill switches, the owner's off, the way out,
the links, the rights and the day, as for WhatsApp and YouTube. This file adds what only a page has:

* the job carries the page a person approved: the digest of the page is the hash of the approval;
* the site is the account of the job, its address comes from the record of that account, and the exact page is an approved page of the brand;
* the hand-over names the version it was made for, and one job has one key: a repeat never makes a second page;
* published is only what a look at the page confirms. A page the builder keeps as a draft waits for it.

``take_back`` puts the version from before back and looks again. It is refused when somebody changed the page in between.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core import property_gate
from brain_nexus.core.authz import Principal
from brain_nexus.infra.db import Database
from brain_nexus.publishing import destinations
from brain_nexus.publishing.engine.contracts import (REAL_SEND_REFUSED, AccountCheck, Capabilities, DeliveryContext, DeliveryResult, Issue,
                                                     ReconcileResult)
from brain_nexus.publishing.website import contract as C

DRAFT, SILENT = "ACCEPTED_NOT_VISIBLE", "BUILDER_SILENT"
WHY = {
    "APPROVAL_REQUIRED": "A page needs the approval of exactly this page.",
    "NOT_THE_APPROVED_PAGE": "This is not the page that was approved. It has to be approved again.",
    "OTHER_SITE": "This page was approved for another website.",
    "SITE_ADDRESS_MISSING": "The address of this website is not recorded.",
    "PAGE_NOT_APPROVED": "Nobody has approved this address as a page of the brand.",
    "NEEDED_THING_RAN_OUT": "Something this page stands on counts no longer.",
    "FILE_NOT_KNOWN": "A picture of this page is not in the library of this brand.",
}
BACK, ASKED, OPEN = "website.taken_back", "website.take_back_asked", "website.take_back_open"


def origin_of(handle: str | None) -> str | None:
    """``https://host`` of the recorded address of a site; nothing else may stand there."""
    try:
        u = urlsplit((handle or "").strip())
        good = u.scheme == "https" and u.hostname and not u.username and not u.password and u.port in (None, 443) and u.path in ("", "/")
    except ValueError:
        return None
    return f"https://{u.hostname}" if good and not u.query and not u.fragment else None


@dataclass
class WebsiteAdapter:
    db: Database
    builder: C.WebsiteBuilder
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    platform: str = "website"

    def capabilities(self) -> Capabilities:
        return Capabilities(platform="website", adapter=f"website_contract_{C.CONTRACT}", formats=(C.FORMAT,), native_scheduling=False, receipt_lookup=True,
                            reconcile_by_lookup=True, resumable_upload=False, thumbnails=False, analytics=False, oauth=False, delivery_queue="publisher",
                            max_attempts=3, transport=self.builder.name, synthetic=self.builder.synthetic)

    # ---- the site ------------------------------------------------------------------------------------------------
    @staticmethod
    def _site(conn: Connection, tenant: str, account: str) -> dict[str, Any] | None:
        r = conn.execute(text("SELECT handle, status, property_id FROM social_accounts WHERE tenant_id=:t AND account_id=:a AND platform='website'"),
                         {"t": tenant, "a": account}).mappings().first()
        return dict(r) | {"origin": origin_of(r["handle"])} if r else None

    def check_account(self, tenant_id: str, account_id: str) -> AccountCheck:
        with self.db.scoped(tenant_id) as conn:
            site = self._site(conn, tenant_id, account_id)
        if site is None or site["status"] in ("disabled", "archived", "suspended"):
            return AccountCheck(False, "ACCOUNT_NOT_IN_USE")
        return AccountCheck(True) if site["origin"] and site["property_id"] else AccountCheck(False, "SITE_ADDRESS_MISSING", WHY["SITE_ADDRESS_MISSING"])

    def destination(self, tenant_id: str, account_id: str) -> str | None:
        """Bound to the job when it is made; a site that moved to another address since then is another site."""
        with self.db.scoped(tenant_id) as conn:
            return (self._site(conn, tenant_id, account_id) or {}).get("origin")

    # ---- the page ------------------------------------------------------------------------------------------------
    def validate(self, content: dict[str, Any], fmt: str, *, now: datetime) -> list[Issue]:
        return [Issue("PAGE_NOT_READABLE", "content", "error", x) for x in C.read(content)[1]]

    def policy(self, content: dict[str, Any], fmt: str) -> list[Issue]:
        return []

    def budget_check(self, ctx: DeliveryContext, *, now: datetime) -> str | None:
        return None  # a page costs nothing to hand over

    def material(self, conn: Connection, job: dict[str, Any]) -> tuple[str, str] | None:
        """Asked when the job is made and right before every request that could change the site."""
        page = C.read(job["content"])[0]
        no = lambda code: (code, WHY[code])  # noqa: E731
        if job["approval_id"] is None:
            return no("APPROVAL_REQUIRED")
        if page is None or C.digest(page) != job["asset_sha256"]:
            return no("NOT_THE_APPROVED_PAGE")
        if page.site != job["account_id"]:
            return no("OTHER_SITE")
        site = self._site(conn, job["tenant_id"], job["account_id"])
        if site is None or not site["origin"] or not job["property_id"]:
            return no("SITE_ADDRESS_MISSING")
        may = property_gate.check(conn, job["tenant_id"], job["brand_id"], "website", job["property_id"])
        if not may.allowed:
            return str(may.code), str(may.message)
        if destinations.unregistered(conn, job["tenant_id"], job["brand_id"], [site["origin"] + page.path], job["property_id"]):
            return no("PAGE_NOT_APPROVED")
        if C.ended(page, self.clock().date()):
            return no("NEEDED_THING_RAN_OUT")
        ours = set(conn.execute(text("SELECT sha256 FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256 = ANY(:s)"),
                                {"t": job["tenant_id"], "b": job["brand_id"], "s": page.files()}).scalars()) if page.files() else set()
        return no("FILE_NOT_KNOWN") if set(page.files()) - ours else None

    # ---- hand over -------------------------------------------------------------------------------------------------
    @staticmethod
    def key(job_id: str) -> str:
        return f"page:{job_id}"

    def _page(self, ctx: DeliveryContext) -> tuple[C.Page, str]:
        page, origin = C.read(ctx.content)[0], self.destination(ctx.tenant_id, ctx.account_id)
        if page is None or origin is None or C.digest(page) != ctx.asset_sha256:
            raise C.BuilderRefused("NOT_THE_APPROVED_PAGE")
        return page, origin

    @staticmethod
    def _receipt(r: C.Receipt) -> dict[str, Any]:
        return {"delivery_ref": f"website:{r.ref}", "contract": C.CONTRACT, **r.model_dump(mode="json")}

    def deliver(self, ctx: DeliveryContext) -> DeliveryResult:
        if self.builder.synthetic is not True:
            return DeliveryResult("REFUSED", REAL_SEND_REFUSED)
        asked = False
        try:
            page, origin = self._page(ctx)
            ctx.check()
            asked = True
            r = self.builder.hand_over(C.HandOver(
                contract=C.CONTRACT, key=self.key(ctx.job_id), correlation_id=ctx.job_id, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                property_id=str(ctx.property_id), origin=origin, digest=ctx.asset_sha256, approval_id=self._approval(ctx), page=page))
        except C.BuilderRefused as e:
            return DeliveryResult("FAILED_TERMINAL", e.code)
        except C.BuilderBusy:
            return DeliveryResult("FAILED_RETRYABLE", "BUILDER_BUSY")
        except C.BuilderSilent:
            return DeliveryResult("AMBIGUOUS" if asked else "FAILED_RETRYABLE", SILENT)
        if r.state != "LIVE":
            return DeliveryResult("AMBIGUOUS", DRAFT, platform_ref=r.ref, receipt=self._receipt(r))
        return DeliveryResult("SUCCEEDED", platform_ref=r.ref, receipt=self._receipt(r))

    def _approval(self, ctx: DeliveryContext) -> str:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            return str(conn.execute(text("SELECT approval_id FROM publication_jobs WHERE tenant_id=:t AND job_id=:j"),
                                    {"t": ctx.tenant_id, "j": uuid.UUID(ctx.job_id)}).scalar_one())

    def reconcile(self, ctx: DeliveryContext, *, platform_ref: str | None = None) -> ReconcileResult:
        """What became of this job's key. It never hands anything over."""
        try:
            page, origin = self._page(ctx)
            r = self.builder.find(ctx.tenant_id, origin, self.key(ctx.job_id))
            if r is None:
                return ReconcileResult(False, code="NEVER_ARRIVED")
            if platform_ref not in (None, r.ref):
                return ReconcileResult(None, code="OTHER_RECEIPT")
            if r.state != "LIVE":
                return ReconcileResult(None, platform_ref=r.ref, code=DRAFT)
            return ReconcileResult(True, platform_ref=r.ref, receipt=self._receipt(r), code="FOUND")
        except C.BuilderSilent:
            return ReconcileResult(None, code=SILENT)
        except C.BuilderRefused as e:
            return ReconcileResult(None, code=e.code)

    def verify_receipt(self, ctx: DeliveryContext, receipt: dict[str, Any]) -> tuple[bool, str]:
        """The receipt says it, the page shows it."""
        try:
            page, origin = self._page(ctx)
            r = C.Receipt.model_validate({k: receipt.get(k) for k in C.Receipt.model_fields})
            code = "OTHER_RECEIPT" if r.key != self.key(ctx.job_id) else C.differs(page, r, origin, self.builder.look(ctx.tenant_id, origin, page.path))
        except C.BuilderSilent:
            return False, SILENT
        except (C.BuilderRefused, ValueError):
            return False, "RECEIPT_NOT_READABLE"
        return (True, "PAGE_LOOKED_AT") if code is None else (False, code)


def _events(conn: Connection, tenant: str, job_id: str, *names: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT event, code, detail, actor_id, created_at FROM publication_job_events WHERE tenant_id=:t AND job_id=:j AND event = ANY(:e) ORDER BY seq DESC"),
        {"t": tenant, "j": uuid.UUID(job_id), "e": list(names)}).mappings()]


def take_back(engine: Any, p: Principal, job_id: str, reason: str) -> dict[str, Any]:
    """A person takes a published page back: the version from before stands there again. Repeating it changes nothing more."""
    from brain_nexus.publishing.engine.service import EngineError

    engine._internal(p)
    if not p.human or not p.user_id or "publisher" not in p.roles:
        raise EngineError(403, "HUMAN_PUBLISHER_REQUIRED", "Only a signed-in person with the publisher role takes a page back.")
    tenant = p.scope.tenant_id
    with engine.db.scoped(tenant) as conn:
        job = engine._job(conn, tenant, job_id)
    engine._visible(p, job)
    engine._delivery_principal(p, job)
    if job["platform"] != "website":
        raise EngineError(409, "NOT_A_PAGE", "Only a page of a website can be taken back here.")
    ad = engine.adapter("website")
    if ad.capabilities().synthetic is not True:
        raise EngineError(409, REAL_SEND_REFUSED, "The real website is not connected.")
    with engine._alone(job_id) as alone:
        if not alone:
            raise EngineError(409, "DELIVERY_IN_PROGRESS", "another worker is sending or checking this job")
        with engine.db.scoped(tenant, job["brand_id"]) as conn:
            job = engine._job(conn, tenant, job_id)
            if done := _events(conn, tenant, job_id, BACK):
                return _back_view(job_id, "TAKEN_BACK", None, done[0]["detail"]["receipt"])
            asked_before = _events(conn, tenant, job_id, ASKED)
        if job["state"] != "PUBLISHED":
            raise EngineError(409, "NOT_PUBLISHED", "This page is not published, so there is nothing to take back.")
        ctx = engine._ctx(job, p.actor_id, max(1, job["attempts"]))
        try:
            page, origin = ad._page(ctx)
        except C.BuilderRefused:
            raise EngineError(409, "SITE_ADDRESS_CHANGED", "The recorded address of this website changed. The page has to be taken back by hand.") from None
        if job["destination_ref"] not in (None, origin):
            raise EngineError(409, "SITE_ADDRESS_CHANGED", "The recorded address of this website changed. The page has to be taken back by hand.")
        ours, key = C.Receipt.model_validate({k: job["receipt"].get(k) for k in C.Receipt.model_fields}), f"back:{job_id}"
        if not asked_before:  # written before anything is asked for: a page is never changed without a trace
            with engine.db.scoped(tenant, job["brand_id"]) as conn:
                engine._event(conn, job, ASKED, p.actor_id, state=job["state"], detail={"reason": reason[:500], "version": ours.version})
        code, r = None, None
        try:
            r = ad.builder.restore(tenant, origin, page.path, key=key, now_version=ours.version, to_version=ours.before_version)
            code = _not_back(r, ours, ad.builder.look(tenant, origin, page.path))
        except C.BuilderRefused as e:
            code = e.code
        except C.BuilderBusy:
            code = "BUILDER_BUSY"
        except C.BuilderSilent:
            code = SILENT
        with engine.db.scoped(tenant, job["brand_id"]) as conn:
            detail = {"reason": reason[:500], "receipt": ad._receipt(r) if r else None}
            engine._event(conn, job, BACK if code is None else OPEN, p.actor_id, state=job["state"], code=code, detail=detail, ok=code is None)
        return _back_view(job_id, "TAKEN_BACK" if code is None else "NOT_CONFIRMED", code, detail["receipt"])


def _not_back(r: C.Receipt, ours: C.Receipt, seen: C.Look) -> str | None:
    """Looked at apart from the receipt: the content from before is there again, or the page is gone."""
    if (r.version, r.digest) != (ours.version + 1, ours.before_digest) or seen.version != r.version:
        return "OTHER_VERSION"
    if seen.digest != ours.before_digest or seen.address != ours.address:
        return "OTHER_CONTENT"
    return None if (seen.status in (404, 410)) == (ours.before_digest is None) else "PAGE_STILL_THERE" if ours.before_digest is None else "PAGE_NOT_THERE"


NEXT = {None: "The version from before is there again.", SILENT: "The website did not answer. Ask again: nothing happens twice.",
        "BUILDER_BUSY": "The website is busy. Ask again in a moment.",
        "PAGE_CHANGED_SINCE": "Somebody changed this page after it was published. It is not covered up: take it back on the website itself."}


def _back_view(job_id: str, state: str, code: str | None, receipt: dict[str, Any] | None) -> dict[str, Any]:
    return {"job_id": job_id, "state": state, "code": code, "receipt": receipt,
            "message": NEXT.get(code, "The page does not show the version from before. Look at the website itself.")}


def about() -> dict[str, Any]:
    """What is agreed, and what is missing before a real website is reached. Without the name of any site."""
    return {"contract": C.CONTRACT, "format": C.FORMAT, "on": False, "tried_with": "stand-in", "synthetic": True,
            "missing": [{"code": "SITE_NOT_NAMED", "text": "the real website and who runs it"}, {"code": "BUILDER_SOURCE_MISSING", "text": "the program that builds it"},
                        {"code": "SITE_KEY_MISSING", "text": "the key it accepts pages with"}],
            "page_schema": C.Page.model_json_schema(), "receipt_schema": C.Receipt.model_json_schema()}


__all__ = ["WHY", "WebsiteAdapter", "about", "origin_of", "take_back"]
