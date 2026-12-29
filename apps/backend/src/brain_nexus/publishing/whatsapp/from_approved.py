"""From a piece a person approved for publication to its WhatsApp job (Mission 44; PROPOSED, beyond RC4).

The job carries exactly the approved words and the finished files: nothing is typed, shortened or chosen here. Its hash is
the hash of the approval, which covers the words of the script and the finished files (``production_script.piece_sha``). Making
the job opens nothing: it waits, the engine keeps its hands off it, and only a manual release (ADR-0075, closed by default) can
let a person post it.

Mission 45: a carousel is one job with its pictures in the order of the piece; a piece that was made as text only
(``media_status.TEXT_ONLY``) is a job without a file. A run that merely lost its files is neither. A native version (its own
words for one platform, ``core.native_versions``) is planned the same way from its own approval. The link of the approved passport
is the last line of the post (``post_text``).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.media import media_status, output_class
from brain_nexus.memory import revocation
from brain_nexus.publishing import routine, routine_verdict
from brain_nexus.publishing.engine.service import EXECUTABLE, EngineError, PublishingEngine

FORMAT = "channel_update"
KIND = {"image": "image", "video": "video", "audio": "audio"}  # no PDF: WhatsApp does not let one be shared to a channel
MAX_PICTURES = 20
NOT_POSTED = ("CANCELLED", "FAILED_TERMINAL")  # such a job ended without a post: the piece may be planned again


def piece(conn: Connection, tenant: str, brand: str, approval_id: Any) -> dict[str, Any] | None:
    """The words and finished files of the production run an approval belongs to; ``None``: the run has no real script."""
    from brain_nexus.agents.central_brain.production_script import piece_sha, text_of
    from brain_nexus.core.native_versions import publishable
    from brain_nexus.core.related_content import approved_link

    if (own := publishable(conn, tenant, brand, approval_id)) is not None:
        return own if own["real_words"] else None
    r = conn.execute(text(
        "SELECT execution_id, result->'state'->'script' AS script, jsonb_path_query_first(result,"
        " '$.stages[*].evidence.design.chapters') AS chapters, jsonb_path_query_first(result,"
        " '$.stages[*].evidence.design.main_sha256') AS main, jsonb_path_exists(result, '$.stages[*] ? (@.key =="
        " \"script_generation\").provenance ? (@.kind == \"real\")') AS real_words, result->'state'->>:x = 'true' AS text_only FROM brain_executions WHERE tenant_id=:t"
        " AND brand_id=:b AND objective->>'kind'='production_run_b9c' AND result->'state'->>'approval_id'=:a"
        " ORDER BY created_at DESC LIMIT 1"), {"t": tenant, "b": brand, "a": str(approval_id), "x": media_status.TEXT_ONLY}
        ).mappings().first()
    script, main = (json.loads(x) if isinstance(x, str) else x for x in (r["script"], r["main"])) if r else (None, None)
    if not isinstance(script, dict) or not r["real_words"]:
        return None
    words, files = text_of(script), [str(x) for x in main or []]
    sha = hashlib.sha256(words.encode("utf-8")).hexdigest()
    chapters = json.loads(r["chapters"]) if isinstance(r["chapters"], str) else r["chapters"]
    return {"run_id": str(r["execution_id"]), "text": words, "text_sha256": sha, "files": files, "sha256": piece_sha(sha, files),
            "text_only": bool(r["text_only"]) and not files, "script": script, "chapters": [(int(a), str(t)) for a, t in chapters or []],
            **_post(words, approved_link(conn, tenant, approval_id)["link_line"])}


def _post(words: str, link_line: str | None) -> dict[str, Any]:
    out = f"{words}\n\n{link_line}" if link_line else words
    return {"link_line": link_line, "post_text": out, "post_sha256": hashlib.sha256(out.encode("utf-8")).hexdigest()}


def refusal(conn: Connection, tenant: str, brand: str, approval_id: Any, text_sha: str, files: list[str],
            one_file: str | None = None) -> tuple[str, str] | None:
    """Why these words and these files, in this order, are not the approved piece. Asked when the job is made and by every
    step of a release. ``one_file``: the name of a post that carries exactly one file."""
    p = piece(conn, tenant, brand, approval_id)
    if p is None:
        return "SAMPLE_WORDS", "The words of this piece are sample text. Only words written for a real piece can be posted."
    approved = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"),
                            {"a": uuid.UUID(str(approval_id))}).scalar()
    if (p.get("script") or {}).get("format") == "article":
        return "WEBSITE_OFF", "This is an article for the website. It is not a post, and publishing on a website is switched off."
    if p.get("by_hand"):
        return "POSTED_BY_HAND", "A person posts this kind of update by hand. It is never planned here."
    if text_sha != p["post_sha256"] or p["sha256"] != approved:
        return "CONTENT_CHANGED", "The words changed after the approval. The piece must be approved again."
    if not p["files"] and (one_file or not p["text_only"]):
        return "NOT_ONE_FILE" if one_file else "FILES_MISSING", "This piece has no finished file."
    if one_file and len(p["files"]) != 1:
        return "NOT_ONE_FILE", f"This piece has {len(p['files'])} finished files. One {one_file} carries one file."
    if files != p["files"]:
        return "CONTENT_CHANGED", ("The files are not the finished files that were approved, in their order. The piece must be"
                                   " approved again.")
    native = p.get("native")
    if native and native["piece_approval"] and (why := revocation.approval_block(conn, brand, native["piece_approval"])):
        return why, "The piece this version was made from was withdrawn."
    found = {} if native else media_status.of(conn, tenant, brand, files, run_id=p["run_id"])
    for st in (found[f] for f in files) if files and not native else [media_status.of_approval(conn, tenant, brand, approval_id)]:
        if (st is None or st["release"] != "APPROVED_FOR_PUBLICATION") and not media_status.instead_of_approval(conn, st, approval_id, approved):
            st = st or {"code": None, "reason": None}
            return st["code"] or "NOT_APPROVED_FOR_PUBLICATION", st["reason"] or media_status.WAITING
    return None


def approved(conn: Connection, engine: PublishingEngine, tenant: str, brand: str, row: dict[str, Any],
             one_file: str | None = None) -> dict[str, Any]:
    """The approved piece, or the first reason in plain words why it cannot become a job on any platform."""
    aid = row["approval_id"]

    def no(code: str, why: str) -> None:
        raise EngineError(409, code, why)

    if output_class.is_test_client(conn, tenant):
        no("DEVELOPMENT_TEST_OUTPUT", "This is an internal test client. Its pieces are never published.")
    if (why := revocation.approval_block(conn, brand, aid)):
        no(why, "The approval was withdrawn. The piece must be approved again.")
    if (bad := media_status.problem(conn, tenant, brand, aid)):
        no(*bad)
    free = row["decision"] == "PENDING" and routine.covered(conn, aid, row["asset_sha256"])  # Mission 47
    if row["decision"] != "GO" and not free:
        no("APPROVAL_NOT_GO", "This piece is not approved.")
    if row["approver_kind"] != media_status.PUBLICATION_KIND and not free:
        no("REHEARSAL_APPROVAL", "This piece was approved for the rehearsal only. It needs an approval for publication.")
    if AD.publish_authorization(conn, row, row["asset_sha256"], regulated_slugs=engine.settings.regulated_properties):
        no("APPROVAL_NOT_VALID", "The approval expired or is not complete. The piece must be approved again.")
    p = piece(conn, tenant, brand, aid)
    if (bad := refusal(conn, tenant, brand, aid, p["post_sha256"] if p else "", p["files"] if p else [], one_file)):
        no(*bad)
    assert p is not None
    return p


def _check(conn: Connection, engine: PublishingEngine, tenant: str, brand: str, row: dict[str, Any]) -> dict[str, Any]:
    p = approved(conn, engine, tenant, brand, row)
    mimes = {r[0]: str(r[1] or "") for r in conn.execute(text("SELECT sha256, mime_type FROM media_assets WHERE tenant_id=:t"
                                                              " AND brand_id=:b AND sha256 = ANY(:s)"),
                                                         {"t": tenant, "b": brand, "s": p["files"]})}
    kinds = [KIND.get(mimes.get(f, "").split("/", 1)[0]) for f in p["files"]]
    if None in kinds:
        raise EngineError(409, "FILE_TYPE_NOT_SUPPORTED", "WhatsApp cannot show a file of this kind in a channel.")
    if len(kinds) > 1 and (set(kinds) != {"image"} or len(kinds) > MAX_PICTURES or len(set(p["files"])) != len(kinds)):
        raise EngineError(409, "FILES_NOT_A_CAROUSEL", f"Several files are only possible as a carousel of 2 to {MAX_PICTURES}"
                          " different pictures.")
    return {**p, "media": {"media_type": "none"} if not kinds else {"media_type": "album", "media_sha256s": p["files"]}
            if len(kinds) > 1 else {"media_type": kinds[0], "media_sha256": p["files"][0]}}


def read(engine: PublishingEngine, p: Principal, *, approval_id: str, account_id: str, idempotency_key: str, platform: str,
         channel: str, check: Any, routine_piece: bool = False) -> tuple[dict[str, Any], dict[str, Any], int]:
    """``(piece, approval, earlier jobs of the piece on this channel)`` for a signed-in person with the publisher role. ``check``: the platform's own
    reading of the piece (``_check``); ``channel``: how the platform's account is called in a sentence. ``routine_piece``: only
    ``publishing.routine`` says so, for the worker, about a piece for a channel with a standing authorization: one that a person approved, or, while
    part 4 of the amendment is in force, one that the authorization covers."""
    if routine_piece:
        with engine.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            row = AD.load(conn, approval_id)
            if not routine.in_force(conn, p.scope.tenant_id, account_id) or (
                    routine_verdict.accepted(conn, routine.PART) is None and (row is None or row["decision"] != "GO")):
                raise EngineError(409, "PERSON_DECIDES", "A person plans this piece.")
    elif is_client(p) or AD.is_workload(p) or not p.human or not p.user_id:
        raise EngineError(403, "SIGNED_IN_PERSON_REQUIRED", "Only a person signed in with an own account can plan a real post.")
    if "publisher" not in p.roles:
        raise EngineError(403, "PUBLISHER_REQUIRED", "Your account does not have the publisher role.")
    from brain_nexus.core.clients import ClientError, ClientStore

    t = p.scope.tenant_id
    with engine.db.scoped(t) as conn:
        try:
            ClientStore.require_executable(conn, t, new_work=False)
        except ClientError as e:
            raise EngineError(e.status, e.code, e.message if e.code == "WORK_PAUSED" else
                              "This client is not active, so nothing new can be planned.") from None
        row = AD.load(conn, approval_id)
        if row is None or row["tenant_id"] != t or p.scope.brand_id not in (None, row["brand_id"]):
            raise EngineError(404, "APPROVAL_NOT_FOUND", "This piece was not found.")
        brand = row["brand_id"]
        acct = conn.execute(text("SELECT brand_id, property_id, platform, status FROM social_accounts WHERE tenant_id=:t"
                                 " AND account_id=:a"), {"t": t, "a": account_id}).mappings().first()
        if acct is None or acct["brand_id"] != brand:
            raise EngineError(409, "WRONG_CHANNEL", "This channel does not belong to the brand of the piece.")
        if acct["platform"] != platform:
            raise EngineError(409, "WRONG_CHANNEL", f"This is not a {channel} channel.")
        if row["property_id"] is None:  # Mission 47: about the whole brand; it goes out under the property its channel is given to
            if acct["property_id"] is None:
                raise EngineError(409, AD.PLACE_MISSING, AD.PLACE_TEXT)
        elif acct["property_id"] != row["property_id"]:
            raise EngineError(409, "WRONG_CHANNEL", "This channel belongs to another property than the piece.")
        if row["decision"] == "PENDING" and not routine.covered(conn, approval_id, row["asset_sha256"], account_id):
            raise EngineError(409, "APPROVAL_NOT_GO", "This piece is not approved.")
        if acct["status"] in ("suspended", "disabled", "archived"):
            raise EngineError(409, "CHANNEL_NOT_IN_USE", "This channel is not in use.")
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
        got = check(conn, engine, t, brand, row)
        if row["property_id"] is None and AD.under(conn, row, acct["property_id"], row["asset_sha256"],
                                                   regulated_slugs=engine.settings.regulated_properties)[1]:
            raise EngineError(409, "APPROVAL_NOT_VALID", "The approval is not enough for the property of this channel. The piece must be approved again.")
        if got.get("native") and got["native"]["platform"] != platform:
            raise EngineError(409, "OTHER_PLATFORM", f"This version was made for another platform than {channel}.")
        earlier = conn.execute(text(
            "SELECT job_id, state, idempotency_key, content_version FROM publication_jobs WHERE tenant_id=:t AND account_id=:a"
            " AND asset_sha256=:s ORDER BY created_at"), {"t": t, "a": account_id, "s": got["sha256"]}).mappings().all()
    same = next((i for i, j in enumerate(earlier) if j["idempotency_key"] == idempotency_key), None)
    if same is None and (live := next((j for j in earlier if j["state"] not in NOT_POSTED and not _outdated(j, row)), None)):
        raise EngineError(409, "DUPLICATE_PUBLICATION", "This piece already has a job for this channel. It is never planned"
                          " twice.", {"job_id": str(live["job_id"])})
    return got, row, len(earlier) if same is None else same


def _outdated(job: Any, approval: dict[str, Any]) -> bool:
    """Not sent, and planned for another version than the approved one: it can never be released any more."""
    return job["state"] in EXECUTABLE and job["content_version"] != int(approval.get("content_version") or 1)


def submit(engine: PublishingEngine, p: Principal, approval: dict[str, Any], *, account_id: str, asset_sha256: str, **kw: Any
           ) -> tuple[bool, dict[str, Any]]:
    """The job of exactly the version people approved. Unsent jobs of another version on this channel end with it."""
    made, job = engine.submit(p, account_id=account_id, asset_sha256=asset_sha256, content_version=int(approval.get("content_version") or 1),
                              approval_id=str(approval["approval_id"]), **kw)
    with engine.db.scoped(p.scope.tenant_id, approval["brand_id"]) as conn:
        for j in conn.execute(text("SELECT job_id, state, content_version FROM publication_jobs WHERE tenant_id=:t AND account_id=:a AND"
                                   " approval_id=:ap"), {"t": p.scope.tenant_id, "a": account_id, "ap": approval["approval_id"]}
                              ).mappings().all():
            if _outdated(j, approval):
                engine.cancel_in(conn, p, str(j["job_id"]), f"planned again after a new approval: {job['job_id']}")
    return made, job


def plan(engine: PublishingEngine, p: Principal, *, approval_id: str, account_id: str, idempotency_key: str
         ) -> tuple[bool, dict[str, Any]]:
    """``(created, job)``. Only a signed-in person with the publisher role; everything is read from the records."""
    got, row, again = read(engine, p, approval_id=approval_id, account_id=account_id, idempotency_key=idempotency_key,
                             platform="whatsapp", channel="WhatsApp", check=_check)
    return submit(engine, p, row, idempotency_key=idempotency_key, account_id=account_id, asset_sha256=got["sha256"], fmt=FORMAT,
                  content={"text": got["post_text"], **got["media"]}, again=again)


__all__ = ["approved", "piece", "plan", "read", "refusal", "submit", "FORMAT"]
