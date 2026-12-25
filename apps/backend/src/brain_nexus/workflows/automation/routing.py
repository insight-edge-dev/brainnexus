"""Mission 43 (OP-12; PROPOSED beyond RC4; sandbox, pre-T00): conditional routing and failure policy of an automation.

Closed vocabulary, first match wins, evaluated once when a run is created and recorded with it. A rule may choose a
format of the same automation, where the topic comes from, or hold the run for a person. A rule cannot touch a control,
a budget, a provider authorization, an approval or an account: those stay in the definition and its validation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

EVENTS = ("research_opportunity", "content_request")
MAX_AUTO_ATTEMPTS = 3


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RouteWhen(_M):
    """Every condition that is set must hold."""
    trigger: Literal["schedule", "manual", "test", "event"] | None = None
    event: Literal["research_opportunity", "content_request"] | None = None
    weekdays: list[int] | None = Field(default=None, min_length=1, max_length=7)  # 0 = Monday, in ``timezone``
    timezone: str = Field(default="UTC", max_length=64)
    every_nth_run: int | None = Field(default=None, ge=2, le=100)
    requested_format: str | None = Field(default=None, max_length=40)


class RouteThen(_M):
    content_format: str | None = Field(default=None, max_length=40)
    topic_source: Literal["requested", "knowledge"] | None = None
    hold: bool = False


class RoutingRule(_M):
    name: str = Field(min_length=2, max_length=80)
    when: RouteWhen
    then: RouteThen


class FailurePolicy(_M):
    """What happens after a failed run started by a schedule or an event. A held run is never retried by itself."""
    max_attempts: int = Field(default=1, ge=1, le=MAX_AUTO_ATTEMPTS)
    backoff_seconds: int = Field(default=300, ge=5, le=1800)
    on_exhausted: Literal["count", "pause_schedule"] = "count"


def rule_issues(rules: list[RoutingRule], own_format: str, pipelines: dict[str, str], present: set[str]
                ) -> list[tuple[str, str]]:
    out = []
    if len({r.name.lower() for r in rules}) != len(rules):
        out.append(("ROUTING_RULE_INVALID", "routing rule names must be unique"))
    for r in rules:
        w, t = r.when, r.then
        if not any(v is not None for v in (w.trigger, w.event, w.weekdays, w.every_nth_run, w.requested_format)):
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r} has no condition"))
        if not (t.hold or t.content_format or t.topic_source):
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r} has no outcome"))
        if w.weekdays and any(not 0 <= d <= 6 for d in w.weekdays):
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r}: weekdays are 0 (Monday) to 6"))
        try:
            ZoneInfo(w.timezone)
        except Exception:  # noqa: BLE001 - any unusable zone name
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r}: unknown timezone"))
        for f in (w.requested_format, t.content_format):
            if f is not None and f not in pipelines:
                out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r}: format {f!r} has no execution path"))
        if t.content_format == "presenter_video" and "presenter_generation" not in present:
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r}: presenter_video needs a presenter_generation node"))
        if t.content_format in pipelines and pipelines[t.content_format] in ("static", "carousel") \
                and "image_generation" not in present and t.content_format != own_format:
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r}: {t.content_format} needs an image_generation node"))
        if t.content_format in pipelines and pipelines[t.content_format] in ("shorts", "longform") \
                and "media_rendering" not in present and t.content_format != own_format:
            out.append(("ROUTING_RULE_INVALID", f"rule {r.name!r}: {t.content_format} needs a media_rendering node"))
    return out


def decide(rules: list[dict[str, Any]], *, trigger: str, event: str | None, at: datetime, run_number: int,
           requested_format: str | None) -> dict[str, Any] | None:
    """The first rule whose conditions all hold: ``{"rule", "then", "why"}``, or None (the definition's own values)."""
    for raw in rules:
        r = RoutingRule.model_validate(raw)
        w, why = r.when, []
        checks = (
            (w.trigger, w.trigger == trigger, f"trigger is {trigger}"),
            (w.event, w.event == event, f"event is {event}"),
            (w.weekdays, bool(w.weekdays) and at.astimezone(ZoneInfo(w.timezone)).weekday() in (w.weekdays or []),
             f"weekday in {w.timezone}"),
            (w.every_nth_run, bool(w.every_nth_run) and run_number % (w.every_nth_run or 1) == 0,
             f"run number {run_number}"),
            (w.requested_format, w.requested_format == requested_format, f"requested format {requested_format}"))
        ok = True
        for wanted, holds, text in checks:
            if wanted is None:
                continue
            ok = ok and holds
            why.append(text)
        if ok:
            return {"rule": r.name, "then": r.then.model_dump(exclude_none=True), "why": why}
    return None


def route(plan: dict[str, Any], *, trigger: str, event: str | None = None, at: datetime | None = None, run_number: int = 1,
          requested_format: str | None = None) -> dict[str, Any]:
    """Apply the plan's routing rules to the plan (Mission 43: decided once and recorded with the run). Returns what the
    rule says, so the caller refuses a run that is held for a person."""
    from brain_nexus.workflows.automation.definition import FORMAT_PIPELINE

    if not plan.get("routing_rules"):
        return {}
    found = decide(plan["routing_rules"], trigger=trigger, event=event, at=at or datetime.now(timezone.utc),
                   run_number=run_number, requested_format=requested_format)
    plan["routing"] = found or {"rule": None, "why": ["no rule matched: the definition's own values"]}
    then = (found or {}).get("then") or {}
    if then.get("content_format"):
        plan["pipeline"] = plan["pipeline_inputs"]["pipeline"] = FORMAT_PIPELINE[then["content_format"]]
    if then.get("topic_source") == "knowledge":
        plan.setdefault("topic_selection", {"source": "knowledge", "on_no_topic": "hold", "min_score": 0.0})
    elif then.get("topic_source") == "requested":
        plan.pop("topic_selection", None)
    return then


__all__ = ["EVENTS", "FailurePolicy", "MAX_AUTO_ATTEMPTS", "RoutingRule", "decide", "route", "rule_issues"]
