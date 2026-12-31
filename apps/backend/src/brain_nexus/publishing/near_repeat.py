"""An update that says nearly the same as an earlier one on its channel waits for a person (Mission 45, G46-14; PROPOSED threshold).

The same piece is never planned twice, and the same text is refused elsewhere. Here it is about words that were changed a little: people who
follow a channel read it as the same post once more. Nothing is decided about it by a rule alone: the update waits, a person sees both texts,
and says that it may go out all the same. That word counts for exactly this text and exactly the earlier posts the person saw.

It counts for WhatsApp and, since Mission 48, for Telegram and Facebook (``COMPARED``). Compared are only posts of the same channel that went out, or may have gone out. Practice is compared with practice. ``share`` counts words,
whatever their language, without links and punctuation; figures are words too, so the numbers of another day make another text.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Mapping
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import PublishMode, PublishRequest, format_utc
from brain_nexus.publishing.day_limit import WENT_OUT, automatic_formats

NEAR = "SAYS_NEARLY_THE_SAME"
SENTENCE = {NEAR: "this update says nearly the same as an earlier one on this channel; a person has to look at both and say that it may go out"}
CONFIRMED = "near_repeat.confirmed"
ROLES = frozenset({"publisher", "brand_editor", "release_reviewer"})
COMPARED = frozenset({"whatsapp", "telegram", "facebook"})
ENOUGH = 0.8  # PROPOSED: four of five words
FEW, RUN, LOOKED = 4, 3, 500  # shorter texts only when they are equal; words in a row that count as taken over; newest posts compared


def words(s: str) -> list[str]:
    plain = " ".join(w for w in unicodedata.normalize("NFKC", s).casefold().split() if "://" not in w and not w.startswith("www."))
    return "".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in plain).split()


def share(a: list[str], b: list[str]) -> float:
    """How much of two texts is the same, 0 to 1: over both, or a shorter one that stands inside the longer one."""
    if a == b:
        return 1.0 if a else 0.0
    short = min(len(a), len(b))
    if short < FEW:
        return 0.0
    both = sum((Counter(a) & Counter(b)).values())
    over_both = 2 * both / (len(a) + len(b))
    if over_both >= ENOUGH or both / short < ENOUGH:
        return over_both
    taken = sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size >= RUN)
    return max(over_both, taken / short)


def alike(conn: Connection, tenant: str, account: str, asset_sha256: str, said: str, practice: bool, platform: str = "whatsapp") -> list[dict[str, Any]]:
    """The earlier posts of this channel that say nearly the same, the newest first. Another job of the same piece is not asked here."""
    mine = words(said)
    if not mine:
        return []
    rows = conn.execute(text(
        f"SELECT j.job_id::text AS job_id, j.content->>'text' AS said, j.state, {WENT_OUT} AS at FROM publication_jobs j WHERE j.tenant_id=:t AND"
        " j.account_id=:a AND j.platform=:pl AND j.asset_sha256 <> :h AND j.synthetic = :p AND j.state IN ('PUBLISHED', 'DELIVERING',"
        " 'RECONCILE_REQUIRED') ORDER BY j.updated_at DESC, j.job_id LIMIT :l"),
        {"t": tenant, "a": account, "h": asset_sha256, "p": practice, "l": LOOKED, "pl": platform}).mappings().all()
    return [{"job_id": r["job_id"], "text": r["said"], "went_out_at": format_utc(r["at"]) if r["at"] else None, "sure": r["state"] == "PUBLISHED",
             "share": round(s, 2)} for r in rows if (s := share(mine, words(r["said"] or ""))) >= ENOUGH]


def _sha(said: str) -> str:
    return hashlib.sha256(said.encode("utf-8")).hexdigest()


def confirmed(conn: Connection, tenant: str, job_id: Any, said: str, found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The word of a person about exactly this text and all of these posts. A similar post that went out since then asks again."""
    r = conn.execute(text(
        "SELECT actor_id, created_at, detail FROM publication_job_events WHERE tenant_id=:t AND job_id=CAST(:j AS uuid) AND event=:e AND"
        " detail->>'text_sha256'=:s AND detail->'like' @> CAST(:l AS jsonb) ORDER BY seq DESC LIMIT 1"),
        {"t": tenant, "j": str(job_id), "e": CONFIRMED, "s": _sha(said), "l": json.dumps([x["job_id"] for x in found])}).mappings().first()
    return {"by": r["actor_id"], "at": format_utc(r["created_at"]), "reason": r["detail"].get("reason", "")} if r else None


def refusal(conn: Connection, job: Mapping[str, Any], practice: bool) -> str | None:
    """Why this job waits, or ``None``. ``job``: tenant, account, platform, content and hash as they are stored."""
    if job["platform"] not in COMPARED:
        return None
    said = str((job["content"] or {}).get("text") or "")
    found = alike(conn, job["tenant_id"], job["account_id"], job["asset_sha256"], said, practice, job["platform"])
    return NEAR if found and confirmed(conn, job["tenant_id"], job["job_id"], said, found) is None else None


def _job_of(conn: Connection, req: PublishRequest) -> Mapping[str, Any] | None:
    kind, _, ref = req.idempotency_key.partition(":")
    q = ("SELECT j.* FROM publication_jobs j WHERE j.tenant_id=:t AND j.job_id::text=:r" if kind == "pub" else
         "SELECT j.* FROM publication_jobs j JOIN manual_releases m ON m.tenant_id=j.tenant_id AND m.job_id=j.job_id WHERE j.tenant_id=:t AND m.release_id::text=:r")
    return conn.execute(text(q), {"t": req.route.scope.tenant_id, "r": ref.partition(":")[0]}).mappings().first() if kind in ("pub", "release") else None


def at_the_gate(conn: Connection, req: PublishRequest) -> str | None:
    """Asked for a release by hand, and for every send of the system itself on a way out registered as automatic. A rehearsal that starts by hand
    publishes nothing and is not asked."""
    if req.route.platform not in COMPARED:
        return None
    practice = req.mode is PublishMode.sandbox
    if practice and req.route.format not in automatic_formats(conn, req.route.scope.tenant_id, req.route.account_id):
        return None
    job = _job_of(conn, req)
    return refusal(conn, job, practice) if job is not None else None


def view(conn: Connection, job: Mapping[str, Any], practice: bool) -> dict[str, Any] | None:
    """What the page shows: both texts, and whether somebody has said that it may go out."""
    said = str((job["content"] or {}).get("text") or "")
    found = alike(conn, job["tenant_id"], job["account_id"], job["asset_sha256"], said, practice, job["platform"]) if job["platform"] in COMPARED else []
    if not found:
        return None
    return {"text": said, "posts": found, "confirmed": confirmed(conn, job["tenant_id"], job["job_id"], said, found)}


def is_practice(conn: Connection, job: Mapping[str, Any]) -> bool:
    """A job that people approved for publication, or that a standing authorization took over for its channel, is compared with real posts, also
    before its work order made it real. The refusal compares it so; a person who is asked must see the same posts."""
    return bool(job["synthetic"]) and conn.execute(text(
        "SELECT 1 FROM approvals a WHERE a.approval_id=CAST(:a AS uuid) AND (a.approver_kind='HUMAN_PUBLICATION' OR EXISTS (SELECT 1 FROM routine_approvals r"
        " WHERE r.tenant_id=a.tenant_id AND r.approval_id=a.approval_id AND r.asset_sha256=:h AND r.account_id=:c))"),
        {"a": str(job["approval_id"]) if job["approval_id"] else None, "h": job["asset_sha256"], "c": job["account_id"]}).first() is None


def confirm(engine: Any, p: Any, job_id: str, *, like: list[str], reason: str) -> dict[str, Any]:
    """A person looked at both and says that this one may go out. Whoever planned the update cannot say it about it."""
    from brain_nexus.core.separation import is_same_person
    from brain_nexus.publishing.engine.service import EXECUTABLE, EngineError

    engine._internal(p)
    if not p.human or not p.user_id or not p.roles & ROLES:
        raise EngineError(403, "SIGNED_IN_PERSON_REQUIRED", "A signed-in publisher, brand editor or release reviewer says this.")
    with engine.db.scoped(p.scope.tenant_id) as conn:
        engine._visible(p, job := engine._job(conn, p.scope.tenant_id, job_id))
    with engine.db.scoped(p.scope.tenant_id, job["brand_id"]) as conn:
        job = engine._job(conn, p.scope.tenant_id, job_id, lock=True)
        if job["state"] not in EXECUTABLE:
            raise EngineError(409, "JOB_NOT_WAITING", "This update does not wait any more.")
        now = view(conn, job, is_practice(conn, job))
        if now is None:
            raise EngineError(409, "NOTHING_ALIKE", "No earlier update on this channel says nearly the same.")
        if now["confirmed"]:
            return now
        if is_same_person(conn, p.scope.tenant_id, p, job["created_by"]):
            raise EngineError(409, "SAME_PERSON", "You planned this update. Another person looks at both.")
        if sorted(like) != sorted(x["job_id"] for x in now["posts"]):
            raise EngineError(409, "LOOK_AGAIN", "Another similar update went out since you looked. Look at all of them.")
        engine._event(conn, job, CONFIRMED, p.actor_id, state=job["state"], detail={"text_sha256": _sha(now["text"]), "like": sorted(like), "reason": reason[:500]})
        return view(conn, job, is_practice(conn, job)) or now


__all__ = ["CONFIRMED", "NEAR", "SENTENCE", "alike", "at_the_gate", "confirm", "confirmed", "is_practice", "refusal", "share", "view", "words"]
