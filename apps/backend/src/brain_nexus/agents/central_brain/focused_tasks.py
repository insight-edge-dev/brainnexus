"""Mission 43: the focused tasks a person can start, one per format variant of the router (sandbox, pre-T00; pure).

A workflow runs its default capability at every step; a *format variant* runs another registered capability at one of
them (a carousel storyboard, a sitemap review, a weekly trend synthesis). They were implemented and routed, but the
console offered none of them. This list is derived from the router itself, so a new variant appears here by itself:

* ``start = "objective"``: ``POST /sandbox/v1/brain/executions`` with ``format`` (W08, W09, W10, W12);
* ``start = "evidence_run"``: ``POST /sandbox/v1/<prefix>/runs`` with ``variant`` (W13, W15);
* ``start = "page"``: its workflow needs more input than a topic; ``page`` is the page with that form.

Only an authorized, executable variant is listed. Starting one plans and prepares; nothing here publishes.
"""

from __future__ import annotations

from typing import Any, get_args

from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain.contracts import (
    AnalyticsParams,
    ArticleParams,
    ManualEvidenceParams,
    ResearchParams,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry

INTERNAL_FORMAT_PREFIX = "b7d:"  # planner pin keys that are never honoured as a request format
EVIDENCE_RUNS = {"W13": "seo-diagnostics", "W15": "journeys"}
PAGES = {"W02": "/research", "W03": "/research", "W04": "/evidence", "W06": "/calendar", "W11": "/articles",
         "W16": "/analytics", "W17": "/analytics", "W18": "/analytics"}


def _literals(model: Any, name: str) -> frozenset[str]:
    """The values an optional ``Literal`` field of a request model accepts."""
    out: set[str] = set()
    for a in get_args(model.model_fields[name].annotation):
        out |= {str(x) for x in get_args(a)} if get_args(a) else {a} if isinstance(a, str) else set()
    return frozenset(out)


def accepted_variants() -> dict[str, frozenset[str]]:
    """Per workflow, the format variants its request accepts: read from the request models, never repeated here."""
    from brain_nexus.agents.central_brain.b6f_params import W13Input, W15Input

    research, analytics = _literals(ResearchParams, "variant"), _literals(AnalyticsParams, "variant")
    return {"W02": research, "W03": research, "W04": _literals(ManualEvidenceParams, "variant"),
            "W11": _literals(ArticleParams, "variant"), "W13": _literals(W13Input, "variant"),
            "W15": _literals(W15Input, "variant"), "W16": analytics, "W17": analytics, "W18": analytics,
            "W06": frozenset({"short_video", "long_video"})}  # the format of the calendar entry


def _objective_workflow(platform: str, fmt: str) -> str | None:
    """What ``Planner.select_workflow`` chooses for an educational objective of this format."""
    if platform not in ("whatsapp", "youtube"):
        return None
    if fmt in P.CREATIVE_FORMATS:
        return "W10"
    return "W12" if platform == "whatsapp" else "W08" if fmt in P.LONGFORM_FORMATS else "W09"


def focused_tasks(reg: CentralRegistry) -> tuple[list[dict[str, Any]], list[str]]:
    """(tasks, variants that no request can name). The second list must stay empty: such a variant is a dead end."""
    planner, accepted = P.Planner(reg), accepted_variants()
    tasks: dict[tuple[str, str], dict[str, Any]] = {}
    dead: list[str] = []
    for (wid, index, platform, fmt), cid in sorted(P.PLATFORM_STEP_CAPABILITY.items(), key=lambda kv: tuple(map(str, kv[0]))):
        if not fmt or str(fmt).startswith(INTERNAL_FORMAT_PREFIX):
            continue
        step = next(s for s in reg.workflows[wid].steps if s.index == index)
        route = planner.route(wid, index, step.owner_id, platform, fmt)
        if not (route.authorized and route.capability_id == cid):
            continue
        if wid in EVIDENCE_RUNS and fmt in accepted[wid]:
            start = "evidence_run"
        elif wid in PAGES and fmt in accepted[wid]:
            start = "page"
        elif _objective_workflow(platform, fmt) == wid:
            start = "objective"
        else:
            dead.append(f"{wid} step {index} on {platform} format {fmt}")
            continue
        t = tasks.setdefault((wid, fmt), {
            "format": fmt, "workflow_id": wid, "workflow_name": reg.workflows[wid].name, "step": index,
            "role_id": step.owner_id, "role_name": reg.agents[step.owner_id].name, "capability_id": cid,
            "capability_name": reg.capabilities[cid].name, "start": start, "platforms": [],
            "prefix": EVIDENCE_RUNS.get(wid), "page": PAGES.get(wid) if start == "page" else None})
        t["platforms"].append(platform)
    return sorted(tasks.values(), key=lambda t: (t["workflow_id"], t["step"], t["format"])), dead


__all__ = ["accepted_variants", "focused_tasks"]
