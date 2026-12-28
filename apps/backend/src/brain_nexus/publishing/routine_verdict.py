"""Three questions a routine publication asks other parts of the product (Mission 47, PROPOSED). While one of those parts is missing, its answer is no.

* ``routine_release``: did the AI review pass exactly this version? ``core.ai_governance`` answers (migration 0129).
* ``accepted``: is this part of the amendment of the specification in force? ``core.amendments`` answers (until migration 0129: no).
* ``eligible``: do the rules for financial content let this piece out? ``core.financial_eligibility`` answers, through ``publishing.financial``.

To join ``routine_release``: import the real function here under the same name. Every caller asks through this module at the moment of the action.

A piece that goes out on a standing authorization has no GO of its own, so an independent AI verdict on exactly its file has to have passed and
still be current. Who judges, how, and what a verdict means belongs to ``core.ai_governance`` (migration 0129). ``live_upload`` only asks, at every
look and again right before every request that counts, and refuses unless ``passes`` agrees. There is no setting that skips it.

A verdict alone never replaces what a person gives: the rights of the files, the trial of a place, and the GO of regulated, high-risk or unclear
content are asked for as before, and so is the approval of the piece unless ``accepted(conn, 4)`` says otherwise (``publishing.routine``).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import Connection

from brain_nexus.core import amendments

NO_VERDICT, COUNTRY = "AI_CHECK_MISSING", "COUNTRY_NOT_CLEARED"


@dataclass(frozen=True)
class Verdict:
    passed: bool
    code: str  # why not; "PASSED" otherwise
    verdict_id: str | None = None
    asset_sha256: str | None = None  # the file or piece it was given for
    expires_at: datetime | None = None


RoutineRelease = Callable[..., Verdict]


def routine_release(conn: Connection, *, tenant_id: str, brand_id: str, property_id: str, approval_id: uuid.UUID, asset_sha256: str,
                    content_sha256: str | None, platform: str, fmt: str, category_id: uuid.UUID, now: datetime) -> Verdict:
    """``conn`` is scoped to the client and brand. ``asset_sha256``: the hash of the approved piece (its words and files), as the job and the
    approval carry it. ``content_sha256``: title, description and settings of the job, ``None`` while it has none yet. Always no here."""
    return Verdict(False, NO_VERDICT)


class Acceptance(Protocol):
    """What a caller keeps in its own record as the reason why no person was asked."""

    decision_seq: int
    decision_sha256: str


def accepted(conn: Connection, part: int) -> Acceptance | None:
    """The acceptance of this part of the amendment if it is in force now. ``None``: the specification as it is, a person decides."""
    return amendments.accepted(conn, part)


def eligible(conn: Connection, *, tenant_id: str, brand_id: str, property_id: str, approval_id: uuid.UUID, account_id: str, platform: str,
             regulated: bool, asset_sha256: str, content: Mapping[str, Any], now: datetime) -> tuple[str, str] | None:
    """``None``: the rules for financial content do not stand in the way of this piece; else the code and, in plain words, what is missing."""
    from brain_nexus.publishing import financial

    if not regulated:
        return None
    why = financial.refusal(conn, tenant_id=tenant_id, brand_id=brand_id, approval_id=approval_id, asset_sha256=asset_sha256, platform=platform, content=content, now=now)
    return (COUNTRY, why) if why else None


def passes(v: Verdict, asset_sha256: str, now: datetime) -> bool:
    """A yes counts only when it names itself, exactly this file, and an end that lies ahead."""
    return v.passed is True and bool(v.verdict_id) and v.asset_sha256 == asset_sha256 and v.expires_at is not None and v.expires_at > now


__all__ = ["COUNTRY", "NO_VERDICT", "Acceptance", "RoutineRelease", "Verdict", "accepted", "eligible", "passes", "routine_release"]
