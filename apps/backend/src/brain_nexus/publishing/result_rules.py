"""Which reports about a visit count (Mission 46). Plain functions: the caller brings what is stored, nothing here reads or writes.

Three questions, asked in this order by ``publishing.conversions``:

1. ``fault``: is everything a journey names true at this moment? It is asked for every new event, never for a taking-back.
2. ``follows`` / ``undone``: does the event fit what the same visit already has?
3. ``timing``: can it have happened at that time, and is it reported soon enough?

An answer is a ``Refusal`` or, when nothing stands in the way, ``None``.

**How late a report may be.** Two limits, because the two mistakes differ.

* ``NEW_EVENT_LIMIT``, four weeks, for clicks, qualified visits and results. They raise a figure. A website knows a returning visitor only
  through what the browser keeps, which many browsers and people clear within days or weeks, so an older link between a click and a
  result is a guess. Reports themselves come at once or in a daily or weekly file; four weeks leave room for a file that was
  forgotten. Whole weeks hold every weekday equally often, so no weekday is favoured at the edge.
* ``TAKE_BACK_LIMIT``, half a year, for taking a result back. That only lowers a figure, so lateness does no harm and refusing does: a
  result that was refunded would stay counted. A purchase is often undone long after it: shops take goods back for weeks or a few
  months, and a disputed card payment can commonly be opened up to about 120 days later and then needs weeks to be decided. 180
  days hold both. The limit is about the time between the refund and its report, never about the age of the result.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

from brain_nexus.core import evidence

NEW_EVENT_LIMIT = timedelta(weeks=4)
TAKE_BACK_LIMIT = timedelta(days=180)
SKEW_S = 300  # clocks of two servers differ a little


class Refusal(NamedTuple):
    status: int
    code: str
    message: str


@dataclass(frozen=True)
class Step:
    word: str
    after: str | None  # what the visit needs before it
    carries: str | None  # the one extra field that this kind, and no other, has
    limit: timedelta


STEPS: dict[str, Step] = {
    "click": Step("click", None, None, NEW_EVENT_LIMIT),
    "qualified": Step("qualified visit", "click", "definition", NEW_EVENT_LIMIT),
    "conversion": Step("result", "click", None, NEW_EVENT_LIMIT),
    "reversal": Step("taking-back", "conversion", "reverses", TAKE_BACK_LIMIT),
}
MAX_AGE: dict[str, timedelta] = {kind: s.limit for kind, s in STEPS.items()}
_CARRIED = {"definition": "the definition it was counted under", "reverses": "the result it takes back"}


# ---- the report itself -------------------------------------------------------------------------------------------------------
def fields(kind: str, **given: str | None) -> Refusal | None:
    """Every kind has its own extra field, or none; a field of another kind is a mistake of the sender."""
    step = STEPS.get(kind)
    if step is None:
        return Refusal(422, "EVENT_INVALID", f"an event is one of: {', '.join(STEPS)}")
    for name, value in given.items():
        if (step.carries == name) != (value is not None):
            owner = next(s.word for s in STEPS.values() if s.carries == name)
            return Refusal(422, "EVENT_INVALID", f"a {owner} names {_CARRIED[name]}; no other event does")
    return None


def repeated(stored_sha256: str, sha256: str) -> Refusal | None:
    """A key that is known. The same words again are a repetition and harmless; other words under it are not."""
    return None if stored_sha256 == sha256 else Refusal(409, "EVENT_CONFLICT", "this event was recorded before with other content")


def timing(kind: str, at: datetime, now: datetime, public_since: datetime | None = None) -> Refusal | None:
    limit = MAX_AGE[kind]
    if at > now + timedelta(seconds=SKEW_S):
        why = "this time is in the future"
    elif now - at > limit:
        why = f"a {STEPS[kind].word} is reported within {limit.days} days"
    elif public_since is not None and at < public_since.replace(second=0, microsecond=0):  # people write whole minutes
        why = "nobody could see the piece at this time"
    else:
        return None
    return Refusal(422, "EVENT_TIME", why)


# ---- the journey -------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Ground:
    """What is so right now about everything a journey names. An empty value: it is not there, or not approved any more."""

    piece: Mapping[str, Any] | None  # state, platform_ref, receipt
    practice: bool
    approved: bool  # the approval of the piece still stands
    removed: bool  # a person saw that it is gone from the platform
    public_since: datetime | None
    linked: bool
    page: bool
    consent: Mapping[str, Any] | None
    source: Mapping[str, Any] | None
    source_page: bool  # the source reports about the page of the journey


def public_since(receipt: Mapping[str, Any] | None, first_out: datetime | None, opened: datetime | None, practice: bool) -> datetime | None:
    """From when people could see the piece. ``opened``: two people recorded that a private upload was made public. What a person posted counts
    from the time they saw it there. Practice was never public; it takes the time of its stand-in."""
    r = receipt or {}
    if r.get("privacy_status") == "private" and not practice:
        return opened
    try:
        seen = datetime.fromisoformat(str(r["observed_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return first_out
    return seen if seen.tzinfo is not None else first_out


def fault(journey: Mapping[str, Any], g: Ground, today: date) -> tuple[str, str] | None:
    """The first thing about a journey that is not true (any more): (code, sentence)."""
    if g.piece is None:
        return "PIECE_NOT_FOUND", "this publication does not exist for this brand"
    if g.piece["state"] != "PUBLISHED" or not g.piece["receipt"] or not g.piece["platform_ref"]:
        return "PIECE_NOT_PUBLISHED", "this piece is not published, or nothing confirms it"
    if not g.approved:
        return "PIECE_WITHDRAWN", "the approval of this piece was withdrawn"
    if g.removed:
        return "PIECE_WITHDRAWN", "this piece was removed from the platform"
    if evidence.expired(g.piece["receipt"]):
        return "RECEIPT_EXPIRED", "the confirmation of this publication has run out"
    if g.public_since is None:
        return "PIECE_NOT_PUBLISHED", "it is not recorded since when the public can see this piece"
    if not g.page:
        return "DESTINATION_NOT_REGISTERED", "the page of this journey is not registered and approved"
    if not g.linked:
        return "LINK_NOT_IN_PIECE", "the published text has no link to this page"
    if g.consent is None:
        return "CONSENT_MISSING", "the consent to measure is not recorded and approved, or it was withdrawn"
    if journey.get("source"):
        if g.source is None:
            return "SOURCE_NOT_REGISTERED", "the source of this journey is not registered and approved"
        if not g.source_page:
            return "SOURCE_OF_ANOTHER_PAGE", "the source of this journey reports about another page"
    if date.fromisoformat(journey["expires_on"]) < today:  # its last day still counts
        return "JOURNEY_EXPIRED", "the last day of this journey has passed"
    return None


def reporter(journey: Mapping[str, Any], via: str, source: str | None) -> Refusal | None:
    """A website reports only for the journeys that name it. A person may record for each of them."""
    if via == "callback" and journey.get("source") != source:
        return Refusal(409, "SOURCE_OF_ANOTHER_JOURNEY", "this source does not report for this journey")
    return None


# ---- the visit --------------------------------------------------------------------------------------------------------------
Visit = Mapping[str, Mapping[str, Any]]  # the stored events of one visit by their kind


def _mixed(visit: Visit, via: str) -> Refusal | None:
    if any(e["recorded_via"] != via for e in visit.values()):
        return Refusal(409, "MIXED_SOURCES", "a visit is either reported by the website or recorded by a person, never both")
    return None


def _taken(visit: Visit, kind: str) -> Refusal | None:
    return Refusal(409, "ALREADY_COUNTED", f"this visit already has its {STEPS[kind].word}") if kind in visit else None


def follows(visit: Visit, kind: str, at: datetime, via: str, job_id: Any) -> Refusal | None:
    """A new event of a visit: the first of its kind, after the step it needs, and that step came from the same piece (a journey can be
    recorded again with another one)."""
    if (bad := _mixed(visit, via) or _taken(visit, kind)) is not None:
        return bad
    need = STEPS[kind].after
    if need is None:
        return None
    before = visit.get(need)
    word, first = STEPS[kind].word, STEPS[need].word
    if before is None or before["occurred_at"] > at:
        return Refusal(409, "ORDER", f"a {word} needs an earlier {first} of the same visit")
    if str(before["job_id"]) != str(job_id):
        return Refusal(409, "ORDER", f"the {first} of this visit came from another piece than the one this journey names now")
    return None


def once(others: list[Mapping[str, Any]], kind: str, provider: str, account: str, practice: bool) -> Refusal | None:
    """One visitor, one result, also when several pieces brought the same visit (TR05-04): the result counts for the piece it was reported
    for. ``others``: what the visit has in other journeys. Practice, another website and what a person recorded are other figures."""
    if kind == "conversion" and any((e["kind"], e["provider"], e["account_name"], e["synthetic"]) == ("conversion", provider, account, practice) for e in others):
        return Refusal(409, "ALREADY_COUNTED", "this visit already has its result: it counts for the piece it was reported for, and the others helped")
    return None


def undone(visit: Visit, named: str | None, at: datetime, via: str, provider: str, account: str) -> Refusal | None:
    """A result is taken back once, by whoever reported it, by its name (its own key or its number here), and not before it happened."""
    result = visit.get("conversion")
    if result is None or named not in (str(result["event_id"]), result["report_key"]):
        return Refusal(409, "ORDER", "a taking-back names the counted result of the same visit")
    if (bad := _mixed(visit, via)) is not None:
        return bad
    if (result["provider"], result["account_name"]) != (provider, account):
        return Refusal(409, "SOURCE_OF_ANOTHER_JOURNEY", "only the source that reported this result can take it back")
    if (bad := _taken(visit, "reversal")) is not None:
        return bad
    if at < result["occurred_at"]:
        return Refusal(409, "ORDER", "a result cannot be taken back before it happened")
    return None


def definition(named: str | None, in_force: str | None) -> Refusal | None:
    """A visit is qualified under the words that two people agreed on, and only while they are in force."""
    if in_force is None:
        return Refusal(409, "DEFINITION_MISSING", "nobody recorded and approved what a qualified visit is")
    if named != in_force:
        return Refusal(409, "DEFINITION_CHANGED", "a qualified visit is counted under the definition in force, and this is another one")
    return None


__all__ = ["Ground", "MAX_AGE", "NEW_EVENT_LIMIT", "Refusal", "SKEW_S", "STEPS", "TAKE_BACK_LIMIT", "definition", "fault", "fields", "follows",
           "public_since", "repeated", "reporter", "timing", "undone"]
