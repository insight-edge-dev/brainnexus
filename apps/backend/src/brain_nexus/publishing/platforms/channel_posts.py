"""From an approved piece to one post on a Telegram channel or a Facebook Page, and the record of sending it (Mission 48, T07, T51; PROPOSED).

The rules of a piece are those of WhatsApp and YouTube and are used, not repeated (``whatsapp.from_approved``): exactly the approved words and files in
their order, the approval of exactly this version, no sample text, no test material, no withdrawn piece. Here comes what differs: which files the
platform takes, the rights of each file for this platform, and the few decisions of a person (``Decisions``). Nothing is shortened, chosen or typed.

``channel_sends`` is written before the request that can make a post exist, and closed with the answer of the platform. The database lets one job have one
send that is unclear or done; as long as that stands, nothing is sent again.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Connection, text

from brain_nexus.connectors import development_mode as dev
from brain_nexus.core.authz import Principal
from brain_nexus.media import media_status, rights_records
from brain_nexus.publishing import routine
from brain_nexus.publishing.engine.contracts import DeliveryContext
from brain_nexus.publishing.engine.service import EngineError, PublishingEngine, _sha
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.channel_release import LABEL, maybe_sent
from brain_nexus.publishing.whatsapp import from_approved as piece_of
from brain_nexus.publishing.whatsapp.package import text_sha

PAID_ON_FACEBOOK = "Facebook wants its own label for paid partnerships, and the application cannot set it. A person posts this on the Page"
UNCERTAIN, SENT, NOT_SENT = "UNCERTAIN", "SENT", "NOT_SENT"


class Decisions(BaseModel):
    """What a person decides about the post. Everything else is read from the records."""

    model_config = ConfigDict(extra="forbid")
    paid_promotion: bool
    privacy_status: str | None = None  # Facebook only: ``private`` stays unpublished on the Page
    contains_synthetic_media: bool | None = None  # Facebook only, and only for a reel


def content_of(platform: str, p: dict[str, Any], mimes: dict[str, str], d: Decisions) -> dict[str, Any]:
    """What the job holds, from the piece and the decisions."""
    kinds = [mimes.get(f, "").split("/", 1)[0] for f in p["files"]]
    if any(k not in ("image", "video") for k in kinds):
        raise EngineError(409, "FILE_TYPE_NOT_SUPPORTED", f"This piece has a file that is no picture and no video. It is not posted to {LABEL[platform]} from here.")
    if len(kinds) > 1 and set(kinds) != {"image"}:
        raise EngineError(409, "FILES_NOT_A_CAROUSEL", "Several files are only possible as an album of pictures.")
    media = {"media_type": "none"} if not kinds else {"media_type": "album", "media_sha256s": p["files"]} if len(kinds) > 1 else {
        "media_type": kinds[0], "media_sha256": p["files"][0]}
    out: dict[str, Any] = {"text": p["post_text"], **media, "paid_promotion": d.paid_promotion}
    if platform == "facebook":
        out["privacy_status"] = d.privacy_status or "private"
        if media["media_type"] == "video":
            out["contains_synthetic_media"] = d.contains_synthetic_media
        if d.paid_promotion:
            raise EngineError(409, "PAID_PARTNERSHIP_BY_HAND", PAID_ON_FACEBOOK + ".")
    elif d.privacy_status is not None or d.contains_synthetic_media is not None:
        raise EngineError(422, "NOT_ON_THIS_PLATFORM", "A post in a Telegram channel is public at once, and Telegram has no mark for content made with AI.")
    return out


def _model(content: dict[str, Any]) -> formats.ChannelPost:
    return formats.ChannelPost.model_validate(content)


def refusal(conn: Connection, job: dict[str, Any]) -> tuple[str, str] | None:
    """Why this job may not send its words or one of its files: (code, sentence); ``None``: it may. The engine asks when the job is made and, with
    everything else, right before the request that counts."""
    tenant, brand, sha, platform = job["tenant_id"], job["brand_id"], job["asset_sha256"], job["platform"]
    m = _model(job["content"])
    for f in m.files:
        if dev.is_test_output(conn, tenant, brand, f):
            return dev.OUTPUT_CODE, "One of the files is a development test. Such files are never published."
    row = conn.execute(text("SELECT asset_sha256, approver_kind, decision FROM approvals WHERE approval_id=:a AND tenant_id=:t AND brand_id=:b"),
                       {"a": job["approval_id"], "t": tenant, "b": brand}).mappings().first()
    free = row is not None and row["decision"] == "PENDING" and routine.covered(conn, job["approval_id"], sha)
    real = free or row is not None and row["approver_kind"] == media_status.PUBLICATION_KIND
    own = sha == (text_sha(m.text) if not m.files else m.files[0] if len(m.files) == 1 else None)
    if not real and own:
        return None  # a rehearsal with a text or a file of its own: the engine and the gate check the approval of that hash
    if row is None:
        return "APPROVAL_REQUIRED", "The job names a piece but not its approval."
    if row["asset_sha256"] != sha:
        return "CONTENT_CHANGED", "This is not the approved version of the piece. It must be approved again."
    if (bad := piece_of.refusal(conn, tenant, brand, job["approval_id"], text_sha(m.text), m.files)):
        return bad
    p = piece_of.piece(conn, tenant, brand, job["approval_id"])
    if p is None or p["sha256"] != sha:
        return "CONTENT_CHANGED", "This is not the approved version of the piece. It must be approved again."
    if p.get("native") and p["native"]["platform"] != platform:
        return "OTHER_PLATFORM", f"This version was made for another platform than {LABEL[platform]}."
    for f in m.files:
        if platform not in rights_records.effective(conn, tenant, brand, f)["uses"]:
            return "RIGHTS_NOT_CLEARED", f"The rights of a file of this piece are not cleared for {LABEL[platform]}."
    return None


# ---- plan and preview ---------------------------------------------------------------------------------------------------------------------
def _ready(engine: PublishingEngine, p: Principal, platform: str, *, approval_id: str, account_id: str, idempotency_key: str, decisions: dict[str, Any],
           by_routine: bool = False) -> tuple[dict[str, Any], str, dict[str, Any], int]:
    try:
        d = Decisions.model_validate(decisions)
    except ValidationError as e:
        raise EngineError(422, "DECISION_MISSING", "Decide whether the post contains paid promotion. Words and facts about the files are not typed.",
                          {"fields": [".".join(str(x) for x in i["loc"]) for i in e.errors()[:10]]}) from None

    def check(conn: Connection, eng: PublishingEngine, tenant: str, brand: str, row: dict[str, Any]) -> dict[str, Any]:
        got = piece_of.approved(conn, eng, tenant, brand, row)
        mimes = {r[0]: str(r[1] or "") for r in conn.execute(text("SELECT sha256, mime_type FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND"
                                                                  " sha256 = ANY(:s)"), {"t": tenant, "b": brand, "s": got["files"]})}
        return {**got, "content": content_of(platform, got, mimes, d)}

    got, row, again = piece_of.read(engine, p, approval_id=approval_id, account_id=account_id, idempotency_key=idempotency_key, platform=platform,
                                    channel=LABEL[platform], check=check, routine_piece=by_routine)
    content = engine.adapter(platform).measured(p.scope.tenant_id, row["brand_id"], got["content"], got["sha256"])  # type: ignore[attr-defined]
    try:
        fmt = formats.channel_format(platform, _model(content))
    except ValidationError:
        raise EngineError(422, "DECISION_MISSING", f"One of the decisions is not possible on {LABEL[platform]}.") from None
    return content, fmt, row, again


def plan(engine: PublishingEngine, p: Principal, platform: str, *, approval_id: str, account_id: str, idempotency_key: str, decisions: dict[str, Any],
         not_before: datetime | None = None, seen: str | None = None, by_routine: bool = False, only_format: str | None = None) -> tuple[bool, dict[str, Any]]:
    """``(created, job)``. ``seen``: the fingerprint of the preview the person agreed to. ``by_routine``: the worker plans a piece that a standing
    permission covers, and only in the format it names."""
    content, fmt, row, again = _ready(engine, p, platform, approval_id=approval_id, account_id=account_id, idempotency_key=idempotency_key, decisions=decisions,
                                      by_routine=by_routine)
    if only_format is not None and fmt != only_format:
        raise EngineError(409, "WRONG_FORMAT", "The standing authorization names another format.")
    if seen is not None and seen != _sha(content):
        raise EngineError(409, "PREVIEW_CHANGED", "This is no longer what the preview showed. Look at the preview again.")
    return piece_of.submit(engine, p, row, idempotency_key=idempotency_key, account_id=account_id, asset_sha256=row["asset_sha256"], fmt=fmt, content=content,
                           not_before=not_before, again=again)


def preview(engine: PublishingEngine, p: Principal, platform: str, *, approval_id: str, account_id: str, decisions: dict[str, Any],
            not_before: datetime | None = None) -> dict[str, Any]:
    """Exactly what a job with these decisions would send, or the same refusal. Makes nothing."""
    content, fmt, row, _ = _ready(engine, p, platform, approval_id=approval_id, account_id=account_id, idempotency_key="", decisions=decisions)
    ready = engine.prepare(p, account_id=account_id, asset_sha256=row["asset_sha256"], fmt=fmt, content=content, not_before=not_before,
                           approval_id=str(row["approval_id"]))
    with engine.db.scoped(p.scope.tenant_id, row["brand_id"]) as conn:
        c = channel_of(conn, p.scope.tenant_id, account_id)
    return {**shown(platform, ready.content, fmt), "approval_id": str(row["approval_id"]), "account_id": account_id, "asset_sha256": row["asset_sha256"],
            "content_sha256": _sha(content), "planned_at": ready.not_before, "channel": c,
            "warnings": [i.message for i in ready.issues if i.severity == "warning" and i.code != "LIMIT_PENDING"]}


def shown(platform: str, content: dict[str, Any], fmt: str) -> dict[str, Any]:
    m = _model(content)
    return {"platform": platform, "format": fmt, "text": m.text, "characters": len(m.text), "media_type": m.media_type,
            "files": [{"sha256": s, **f.model_dump()} for s, f in zip(m.files, m.measured, strict=False)], "paid_promotion": m.paid_promotion,
            "visibility": m.privacy_status or "public", "contains_synthetic_media": m.contains_synthetic_media}


def channel_of(conn: Connection, tenant: str, account_id: str) -> dict[str, Any] | None:
    r = conn.execute(text("SELECT external_id, title, username, status, synthetic FROM channel_connections WHERE tenant_id=:t AND account_id=:a AND"
                          " status <> 'revoked'"), {"t": tenant, "a": account_id}).mappings().first()
    return dict(r) if r else None


def package(engine: PublishingEngine, p: Principal, job_id: str, release: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the reviewer and the person who gives the GO look at: the exact words, files, channel, time and visibility."""
    job = engine.get(p, job_id)
    with engine.db.scoped(p.scope.tenant_id, job["brand_id"]) as conn:
        c = channel_of(conn, p.scope.tenant_id, job["account_id"])
        name = conn.execute(text("SELECT display_name FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), {"t": p.scope.tenant_id, "a": job["account_id"]}).scalar()
    return {**shown(job["platform"], job["content"], job["format"]), "job_id": job["job_id"], "account_id": job["account_id"], "account_name": name, "channel": c,
            "asset_sha256": job["asset_sha256"], "content_sha256": _sha(job["content"]), "planned_at": job["not_before"], "work_order": None, "release": release}, job


# ---- the record of a send -----------------------------------------------------------------------------------------------------------------
def newest(conn: Connection, job_id: Any) -> dict[str, Any] | None:
    """The send that is unclear or done, else the newest one."""
    r = conn.execute(text("SELECT * FROM channel_sends WHERE job_id=:j ORDER BY state IN ('UNCERTAIN', 'SENT') DESC, attempt DESC LIMIT 1"),
                     {"j": uuid.UUID(str(job_id))}).mappings().first()
    return dict(r) if r else None


def begin(conn: Connection, ctx: DeliveryContext, platform: str, external_id: str, kind: str) -> None:
    conn.execute(text("INSERT INTO channel_sends (tenant_id, brand_id, job_id, attempt, account_id, platform, external_id, kind, state, synthetic) VALUES"
                      " (:t, :b, :j, :n, :a, :p, :x, :k, 'OPEN', :s) ON CONFLICT (job_id, attempt) DO NOTHING"),
                 {"t": ctx.tenant_id, "b": ctx.brand_id, "j": uuid.UUID(ctx.job_id), "n": ctx.attempt, "a": ctx.account_id, "p": platform, "x": external_id, "k": kind,
                  "s": not ctx.live})


def note(conn: Connection, job_id: Any, attempt: int, state: str | None = None, *, prepared: dict[str, Any] | None = None, code: str | None = None,
         post_ref: str | None = None, answer: dict[str, Any] | None = None) -> None:
    sets, a = ["updated_at=clock_timestamp()"], {"j": uuid.UUID(str(job_id)), "n": attempt}
    if state is not None:
        sets.append("state=:s")
        a["s"] = state
        if state == UNCERTAIN:
            sets.append("sent_at=clock_timestamp()")
    if prepared is not None:
        sets.append("prepared=prepared || CAST(:pr AS jsonb)")
        a["pr"] = json.dumps(prepared)
    for k, v in (("code", code[:64] if code else None), ("post_ref", post_ref)):
        if v is not None:
            sets.append(f"{k}=:{k}")
            a[k] = v
    if answer is not None:
        sets.append("answer=CAST(:an AS jsonb)")
        a["an"] = json.dumps(answer)
    conn.execute(text(f"UPDATE channel_sends SET {', '.join(sets)} WHERE job_id=:j AND attempt=:n"), a)


def used_elsewhere(conn: Connection, tenant: str, platform: str, ref: str, job: uuid.UUID) -> bool:
    return conn.execute(text("SELECT 1 FROM publication_jobs WHERE tenant_id=:t AND platform=:p AND platform_ref=:r AND job_id<>:j UNION ALL SELECT 1 FROM"
                             " channel_sends WHERE tenant_id=:t AND platform=:p AND post_ref=:r AND job_id<>:j LIMIT 1"),
                        {"t": tenant, "p": platform, "r": ref, "j": job}).first() is not None


__all__ = [
    "LABEL",
    "PAID_ON_FACEBOOK",
    "Decisions",
    "begin",
    "channel_of",
    "maybe_sent",
    "newest",
    "note",
    "package",
    "plan",
    "preview",
    "refusal",
    "shown",
    "used_elsewhere",
]
