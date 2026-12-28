"""The question a routine upload asks the AI review (Mission 47, PROPOSED). A seam: until the governance part is joined, the answer is no.

A piece that goes out on a standing authorization has no GO of its own, so an independent AI verdict on exactly its file has to have passed and
still be current. Who judges, how, and what a verdict means belongs to ``core.ai_governance`` (migration 0129). ``live_upload`` only asks, at every
look and again right before every request that counts, and refuses unless ``passes`` agrees. There is no setting that skips it.

To join: ``LiveUploads.routine`` gets ``core.ai_governance.routine_release``, with the arguments and the result of ``routine_release`` here.
A verdict never replaces what a person gives: the approval of the piece for publication, its rights, the trial of a place, and the GO of
regulated, high-risk or unclear content are all asked for as before.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection

NO_VERDICT = "AI_CHECK_MISSING"


@dataclass(frozen=True)
class Verdict:
    passed: bool
    code: str  # why not; "PASSED" otherwise
    verdict_id: str | None = None
    asset_sha256: str | None = None  # the file or piece it was given for
    expires_at: datetime | None = None


RoutineRelease = Callable[..., Verdict]


def routine_release(conn: Connection, *, tenant_id: str, brand_id: str, property_id: str, approval_id: uuid.UUID, asset_sha256: str,
                    content_sha256: str, platform: str, fmt: str, category_id: uuid.UUID, now: datetime) -> Verdict:
    """``conn`` is scoped to the client and brand. ``asset_sha256``: the hash of the approved piece (its words and files), as the job and the
    approval carry it. ``content_sha256``: title, description and settings of the job. The answer here is always no."""
    return Verdict(False, NO_VERDICT)


def passes(v: Verdict, asset_sha256: str, now: datetime) -> bool:
    """A yes counts only when it names itself, exactly this file, and an end that lies ahead."""
    return v.passed is True and bool(v.verdict_id) and v.asset_sha256 == asset_sha256 and v.expires_at is not None and v.expires_at > now


__all__ = ["NO_VERDICT", "RoutineRelease", "Verdict", "passes", "routine_release"]
