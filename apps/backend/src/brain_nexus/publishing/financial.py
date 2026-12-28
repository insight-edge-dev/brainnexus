"""A publication and the rules for financial content (Mission 47, PROPOSED ADR-0081 and ADR-0083): the way from a job to
``core.financial_eligibility`` and back from its receipt to ``core.trading_signals``. No rule is made here.

``refusal`` asks about a regulated piece everything that goes out with it: its approved words, and the title, description or text of the job. No
platform keeps viewers of other countries out, so it is asked for every country on record. A recorded trading signal has its own, stricter question.

``published`` is a hook of the publishing engine: after a real receipt the signal is recorded as published. A receipt is a fact and is never lost
because of it: if the signal was recalled in the meantime, the job keeps a note for people, who take the post down at the platform.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import finance_records, trading_signals
from brain_nexus.core import financial_eligibility as E

NOT_MARKED = "financial.signal_not_current"
SAID = "the rules for financial content are not met: "
WORDS = ("title", "description", "text", "tags")


@contextmanager
def _brand(conn: Connection, brand: str) -> Iterator[None]:
    put, was = text("SELECT set_config('app.brand_id', :b, true)"), conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar_one()
    conn.execute(put, {"b": brand})
    try:
        yield
    finally:
        if not conn.invalidated and conn.in_transaction():
            conn.execute(put, {"b": was})


def _signal(conn: Connection, tenant: str, brand: str, asset_sha256: str) -> tuple[Any, int, str] | None:
    """(signal, version, last step) of the recorded signal whose words this is; ``conn`` is in the scope of the brand."""
    r = conn.execute(text(
        "SELECT e.signal_id, e.version, (SELECT l.event FROM trading_signal_events l WHERE l.signal_id=e.signal_id AND l.version=e.version AND l.event <> 'approved'"
        " ORDER BY l.seq DESC LIMIT 1) FROM trading_signal_events e WHERE e.tenant_id=:t AND e.brand_id=:b AND e.assets @> ARRAY[:h]::text[] ORDER BY e.seq DESC LIMIT 1"),
        {"t": tenant, "b": brand, "h": asset_sha256}).first()
    return (r[0], r[1], r[2]) if r else None


def _said(content: Mapping[str, Any]) -> list[str]:
    out = []
    for k in WORDS:
        v = content.get(k)
        out += [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)] if v else []
    return out


def refusal(conn: Connection, *, tenant_id: str, brand_id: str, approval_id: uuid.UUID | str, asset_sha256: str, platform: str, content: Mapping[str, Any],
            now: datetime) -> str | None:
    """Why this regulated piece may not go out, in plain words; ``None``: the rules for financial content do not stand in the way."""
    from brain_nexus.publishing import destinations
    from brain_nexus.publishing.whatsapp.from_approved import piece

    with _brand(conn, brand_id):
        if _signal(conn, tenant_id, brand_id, asset_sha256) is not None:
            why = trading_signals.publish_refusal(conn, tenant_id, brand_id, platform, asset_sha256)
            return SAID + trading_signals.GATE_SENTENCE[why] if why else None
        p = piece(conn, tenant_id, brand_id, approval_id)
        if p is None:
            return SAID + "its approved words are not on record"
        people = conn.execute(text(
            "SELECT expires_at FROM approval_signoffs WHERE tenant_id=:t AND approval_id=CAST(:a AS uuid) AND asset_sha256=:h AND decision='approve' AND approver_human"),
            {"t": tenant_id, "a": str(approval_id), "h": asset_sha256}).scalars().all()
        words = "\n".join(dict.fromkeys([p["text"], *_said(content)]))
        sha = E.S.fingerprint(words)
        language = (p.get("script") or {}).get("language") or destinations.language_of(conn, tenant_id, approval_id) or "en"
        answer = E.eligible(conn, E.Piece(
            tenant_id, brand_id, platform, str(language), tuple(sorted(finance_records.countries(conn, now))), words,
            compliance_passed=trading_signals._compliance(conn, tenant_id, brand_id, asset_sha256), approval_id=approval_id,
            # nobody stated a qualification beside such a signature, so it never counts as the approval of a qualified person
            approvals=tuple({"asset_sha256": sha, "qualification_stated": None, "valid_until": until} for until in people)))
        if answer.eligible:
            return None
        return SAID + "; ".join(dict.fromkeys(f"{x.as_dict()['text'].rstrip('.')}{f' ({x.country})' if x.country else ''}" for x in answer.reasons[:4]))


def published(conn: Connection, job: Mapping[str, Any]) -> None:
    receipt = job.get("receipt") or {}
    receipt = json.loads(receipt) if isinstance(receipt, str) else receipt
    if receipt.get("synthetic") is not False:  # practice publishes nothing
        return
    with _brand(conn, job["brand_id"]):
        found = _signal(conn, job["tenant_id"], job["brand_id"], job["asset_sha256"])
        if found is None:
            return
        try:
            if found[2] != "eligible":
                raise ValueError(found[2])
            with conn.begin_nested():
                trading_signals.mark_published(conn, signal_id=found[0], version=found[1], asset_sha256=job["asset_sha256"],
                                               receipt=str(receipt.get("placement_url") or job.get("platform_ref") or job["job_id"])[:500], actor_id="system:publishing-engine")
        except (DBAPIError, ValueError):
            conn.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, code, detail, actor_id) VALUES (:t, :b, :j, :e, 'PUBLISHED', NULL,"
                              " CAST(:d AS jsonb), 'system:publishing-engine')"),
                         {"t": job["tenant_id"], "b": job["brand_id"], "j": uuid.UUID(str(job["job_id"])), "e": NOT_MARKED,
                          "d": json.dumps({"signal_id": str(found[0]), "version": found[1], "last_step": found[2]})})


__all__ = ["NOT_MARKED", "published", "refusal"]
