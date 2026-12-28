"""One lifecycle for every piece of content (Mission 43; operator OP-03/OP-04, beyond RC4; sandbox). Pure.

Requested -> Researching -> Planning -> Generating -> Rendering -> Quality review -> Awaiting approval -> Approved ->
Scheduled -> Publishing -> Published -> Performance -> Learning; and an item can stop: held, rejected, failed, cancelled or
revision requested. ``phases`` is the only place that says where an item is. Both portals and the content requests read it
through one endpoint (``GET /sandbox/v1/content/lifecycle/{item_id}``).

It is computed from the stored records on every read (``content_items.Facts`` and the production stages) and stores
nothing. There is no percentage: a phase is done when its records say so. "Published" needs a verified platform receipt.
Performance and learning follow a publication, so synthetic observations of an unpublished item complete neither.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from brain_nexus.core.content_items import FINAL_STAGE, STATUS_LABELS, Facts, derive, ended_early

PHASES: tuple[tuple[str, str], ...] = (
    ("requested", "Requested"), ("researching", "Researching"), ("planning", "Planning"), ("generating", "Generating"),
    ("rendering", "Rendering"), ("quality_review", "Quality review"), ("awaiting_approval", "Awaiting approval"),
    ("approved", "Approved"), ("scheduled", "Scheduled"), ("publishing", "Publishing"), ("published", "Published"),
    ("performance", "Performance"), ("learning", "Learning"))
LABEL = dict(PHASES)
ORDER = [k for k, _ in PHASES]
STAGES_OF: dict[str, tuple[int, ...]] = {"researching": (1, 2), "planning": (3, 4, 5), "generating": tuple(range(6, 14)),
                                         "rendering": (14,), "quality_review": (15,)}
# What a phase that has not begun waits for. The page shows it, so nobody has to guess why nothing happens there.
WAITS = {"researching": "waits until the work on the piece is taken up", "planning": "waits for the research",
         "generating": "waits for the plan: the topic and the brief", "rendering": "waits for the script, the pictures and the voice",
         "quality_review": "waits for the finished files", "awaiting_approval": "waits for the quality review",
         "approved": "waits for a person who made no part of the piece", "scheduled": "waits for the approval",
         "publishing": "waits for its date and for a person who releases it", "published": "waits for the receipt of the platform",
         "performance": "waits for figures of the published piece", "learning": "waits for figures of the published piece"}
State = Literal["done", "current", "held", "failed", "rejected", "cancelled", "not_needed", "not_started"]
Stop = Literal["held", "rejected", "failed", "cancelled", "revision_requested"]
STOP_LABEL = {"held": "Held", "rejected": "Rejected", "failed": "Failed", "cancelled": "Cancelled",
              "revision_requested": "Revision requested"}


def nothing_stored(s: dict[str, Any]) -> bool:
    """The brand's memory had no match for the topic. The run goes on without it and nobody has to resolve anything;
    the claims stay unverified, which the evidence stage says by itself."""
    return s["index"] == 7 and s["status"] == "HELD" and str(s["reason"] or "").startswith("NO_RETRIEVAL_HITS")


def _group(ss: list[dict[str, Any]]) -> State:
    st = ["NOT_APPLICABLE" if nothing_stored(s) else s["status"] for s in ss]
    if not st or all(x == "PENDING" for x in st):
        return "not_started"
    if "FAILED" in st:
        return "failed"
    if "HELD" in st or "BLOCKED" in st:
        return "held"
    if all(x == "NOT_APPLICABLE" for x in st):
        return "not_needed"
    return "done" if all(x in FINAL_STAGE for x in st) else "current"


def _phase(key: str, state: State = "not_started", *, started: str | None = None, finished: str | None = None,
           note: str | None = None) -> dict[str, Any]:
    return {"key": key, "label": LABEL[key], "state": state, "started_at": started, "finished_at": finished,
            "note": note or None, "outputs": []}


def _say_what_waits(out: dict[str, dict[str, Any]], stopped_at: str | None = None) -> None:
    for key, p in out.items():
        if p["state"] == "not_started" and not p["note"]:
            p["note"] = f"not reached: the piece stopped at {LABEL[stopped_at]}" if stopped_at else WAITS[key]


def _day(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %b %Y, %H:%M UTC").lstrip("0")
    except ValueError:
        return iso


def stop_of(f: Facts, status: str) -> Stop | None:
    """Why an item is not moving, or None."""
    if status == "revision_required":
        return "rejected" if f.approval == "REJECTED" and not f.revision_feedback else "revision_requested"
    return status if status in ("held", "failed", "cancelled") else None  # type: ignore[return-value]


def phases(f: Facts, stages: list[dict[str, Any]], *, requested_at: str | None, requested_by: str | None,
           approval: dict[str, Any] | None = None, intent: dict[str, Any] | None = None,
           published_at: str | None = None, published_note: str | None = None) -> dict[str, Any]:
    """The thirteen phases of one version. ``approval``: requested_at, decided_at, note. ``intent``: created_at,
    scheduled_at, state. Times that no record carries stay ``None``."""
    status, reason, action = derive(f)
    by = {s["index"]: s for s in stages}
    out = {k: _phase(k) for k in ORDER}
    out["requested"] = _phase("requested", "done", started=requested_at, finished=requested_at,
                              note=f"by {requested_by}" if requested_by else None)
    for key, idx in STAGES_OF.items():
        ss = [by[i] for i in idx if i in by] if f.has_run else []
        state = _group(ss)
        starts = [s["started_at"] for s in ss if s["started_at"]]
        ends = [s["finished_at"] for s in ss if s["finished_at"]]
        notes = [s["reason"] for s in ss if s["status"] in ("FAILED", "HELD", "BLOCKED", "WAITING") and s["reason"]]
        if state == "current" and not notes and (open_ := [s["name"] for s in ss if s["status"] not in FINAL_STAGE and s.get("name")]):
            notes = [f"still to do: {', '.join(open_)}"]
        out[key] = _phase(key, state, started=min(starts) if starts else None,
                          finished=max(ends) if ends and state not in ("current", "not_started") else None,
                          note="; ".join(notes)[:400])
    # a request of a piece that is not finished is no open decision, also when the work on the piece stopped
    not_yet = f.approval == "PENDING" and (status in ORDER[:ORDER.index("awaiting_approval")] or (
        status in STOP_LABEL and any(i < 16 and s not in FINAL_STAGE for i, _, s, _ in f.stages)))
    if f.approval is not None and not not_yet:
        a = approval or {}
        pending = f.approval == "PENDING" and status != "scheduled"  # Mission 47: a routine piece went on; nobody approved it
        out["awaiting_approval"] = _phase("awaiting_approval", "current" if pending else "done",
                                          started=a.get("requested_at"), finished=None if pending else a.get("decided_at"),
                                          note=action if pending else None)
        if f.approval == "PENDING" and not pending:
            out["awaiting_approval"] = _phase("awaiting_approval", "done", started=a.get("requested_at"), note="checked by AI agents as routine; no person approved it")
        elif not pending:
            out["approved"] = _phase("approved", "done" if f.approval == "GO" else "rejected",
                                     started=a.get("decided_at"), finished=a.get("decided_at"), note=a.get("note"))
    s17 = by.get(17) or {}
    if f.approval == "GO" or status == "scheduled":
        i = intent or {}
        if f.schedule_state in ("CANCELLED", "SUPERSEDED"):
            out["scheduled"] = _phase("scheduled", "cancelled", started=i.get("created_at"),
                                      note=f"the schedule was {f.schedule_state.lower()}")
        elif f.schedule_state == "PREPARED":
            out["scheduled"] = _phase("scheduled", "done", started=i.get("created_at"), finished=i.get("created_at"),
                                      note=f"planned for {_day(i['scheduled_at'])}" if i.get("scheduled_at") else None)
        elif s17.get("status") in ("HELD", "BLOCKED", "FAILED"):
            out["scheduled"] = _phase("scheduled", "failed" if s17["status"] == "FAILED" else "held",
                                      started=s17.get("started_at"), note=s17.get("reason"))
    real = [(s, ok) for s, synthetic, ok in f.publications if not synthetic]
    published = any(s == "PUBLISHED" and ok for s, ok in real)
    if published:
        out["publishing"] = _phase("publishing", "done", finished=published_at)
        out["published"] = _phase("published", "done", started=published_at, finished=published_at, note=published_note)
    elif real:
        moving = any(s in ("PENDING", "DELIVERING", "RECONCILE_REQUIRED") for s, _ in real)
        out["publishing"] = _phase("publishing", "current" if moving else "failed", note=f"publication job {real[0][0]}")
    for key, idx, what in (("performance", 18, "observations"), ("learning", 19, "proposals")):
        s = by.get(idx) or {}
        if s.get("status") == "PASS" and published:
            out[key] = _phase(key, "done", started=s.get("started_at"), finished=s.get("finished_at"))
        elif s.get("status") == "PASS":
            out[key] = _phase(key, note=f"only synthetic {what} exist: the item is not published")
        elif published and s.get("status") in ("WAITING", "HELD"):
            out[key] = _phase(key, "current" if s["status"] == "WAITING" else "held", started=s.get("started_at"),
                              note=s.get("reason"))
    stop = stop_of(f, status)
    if stop is None:
        current = status
        if status == "published":
            current = next((k for k in ("learning", "performance") if out[k]["state"] != "not_started"), "published")
        if out[current]["state"] == "not_started":  # e.g. queued: the run has not recorded its first stage yet
            out[current] = _phase(current, "done" if current in ("approved", "scheduled", "published") else "current",
                                  note=None if current in ("approved", "scheduled", "published") else reason)
    elif stop in ("rejected", "revision_requested"):
        current = "awaiting_approval"
    else:
        # where it stopped: the phase that says so, else the open phase, else the first one that was not reached
        order = list(reversed(ORDER)) if f.approval == "GO" else ORDER
        reached = max(i for i, k in enumerate(ORDER) if out[k]["state"] != "not_started")
        current = (next((k for k in order if out[k]["state"] == stop and stop != "cancelled" and not ended_early(f)), None)
                   or next((k for k in ORDER if out[k]["state"] == "current"), None)
                   or (ORDER[min(reached + 1, len(ORDER) - 1)] if f.has_run else "planning"))
        if out[current]["state"] in ("not_started", "current"):
            out[current] = {**out[current], "state": stop, "note": out[current]["note"] or reason}
    _say_what_waits(out, current if stop else None)
    return {"status": status, "status_label": STATUS_LABELS[status], "reason": reason[:400], "required_action": action,
            "current": current, "current_label": LABEL[current], "stopped": stop,
            "stopped_label": STOP_LABEL[stop] if stop else None, "phases": [out[k] for k in ORDER]}


def of_request(row: dict[str, Any], requested_at: str | None, decided_at: str | None) -> dict[str, Any]:
    """The lifecycle of a content request that has no content item: it waits, or it ended without production."""
    out = {k: _phase(k) for k in ORDER}
    stop: Stop | None = {"DECLINED": "rejected", "CANCELLED": "cancelled"}.get(row["state"])  # type: ignore[assignment]
    note = {"SUBMITTED": "a publisher or brand editor accepts or declines the request",
            "DECLINED": row.get("decision_note"), "CANCELLED": "withdrawn by the person who asked"}.get(row["state"])
    state: State = "current" if stop is None else "rejected" if stop == "rejected" else "cancelled"
    out["requested"] = _phase("requested", state, started=requested_at, finished=decided_at, note=note)
    _say_what_waits(out, "requested" if stop else None)
    return {"status": None, "status_label": None, "reason": note or "", "required_action": note if stop is None else None,
            "current": "requested", "current_label": LABEL["requested"], "stopped": stop,
            "stopped_label": {"rejected": "Declined", "cancelled": "Withdrawn"}.get(stop or ""),
            "phases": [out[k] for k in ORDER]}


__all__ = ["LABEL", "ORDER", "PHASES", "STAGES_OF", "STOP_LABEL", "of_request", "phases", "stop_of"]
