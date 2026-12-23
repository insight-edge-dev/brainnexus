"""Final mission fm-1: runtime entry points of every implemented (role, capability, workflow) triple (sandbox).

"Executable" means reachable through a supported runtime path, not only callable from tests. This module computes,
deterministically and without a database, how each implemented triple is reached:

* ``plan_step``: the planner's router selects it for a workflow step on a platform that selects that workflow, with
  no request format (the default plan);
* ``format_variant``: the router selects it only for a declared request format;
* ``routing_proposal``: a PROPOSED routing proposal (``config/routing_proposals.py``) runs it (supporting annex, or
  the opt-in W08/W09 step-1 replacement);
* ``typed_endpoint``: a typed API endpoint runs it through the engine with its gates (``TYPED_ENDPOINTS``; a lane
  that connects a handler that way registers it here).

The sweep never executes a handler: it calls ``Planner.route`` (pure) and reads the proposal registry.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.config import routing_proposals as rp

# (role, capability, workflow) -> "METHOD /path (module)"; filled by lanes that run a capability from a typed endpoint.
TYPED_ENDPOINTS: dict[tuple[str, str, str], str] = {}

# Lane fm-4-media (merged on development/batch4-laptop, de67995): the six media handlers run as one-step ExecutionPlans
# through StepEngine (media/render/pipelines.invoke_capability -> media/render/capability_runtime) from these typed
# endpoints (prefix /sandbox/v1/creative). Registered only when that runtime module is present, so a branch without it
# reports the triples as unreached. A20 C025 W10 is fed by /render/thumbnail/concepts (fm-4 follow-up).
_C = "/sandbox/v1/creative"
FM4_MEDIA_ENDPOINTS: dict[tuple[str, str, str], str] = {
    **{("A19", "C028", w): f"POST {_C}/render/video (capability_runtime, StepEngine)" for w in ("W08", "W09")},
    **{("A20", "C025", w): f"POST {_C}/render/thumbnail (capability_runtime, StepEngine)" for w in ("W08", "W09")},
    **{("A21", "C029", w): f"POST {_C}/render/video | /voiceover/prepare | POST {_C}/qa/audio (StepEngine)"
       for w in ("W08", "W09")},
    **{("A21", "C032", w): f"POST {_C}/render/video (target_locales) | POST {_C}/localize (StepEngine)"
       for w in ("W08", "W09")},
    **{("A22", "C063", w): f"POST {_C}/render/video | POST {_C}/qa/encoding (StepEngine)" for w in ("W08", "W09")},
    ("A43", "C030", "W10"): f"POST {_C}/render/carousel (slideshow) | POST {_C}/audio/clearance (StepEngine)",
    ("A43", "C030", "W26"): f"POST {_C}/audio/clearance (StepEngine)",
    # fm-4 follow-up (915f0e2): W10 step 3 cover from stored brand-scoped imagery
    ("A20", "C025", "W10"): f"POST {_C}/render/thumbnail/concepts (stored_capabilities.cover_from_concepts, StepEngine)",
}


def fm4_media_runtime_present() -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec("brain_nexus.media.render.capability_runtime") is not None
    except ModuleNotFoundError:
        return False


if fm4_media_runtime_present():
    TYPED_ENDPOINTS.update(FM4_MEDIA_ENDPOINTS)

# Workflows that are reached from another workflow's selection rule (planner.select_workflow redirects).
_REDIRECTS: dict[str, set[str]] = {"W10": {"whatsapp", "youtube"}, "W08": {"youtube"}}


@dataclass(frozen=True)
class EntryPoint:
    kind: str  # plan_step | format_variant | routing_proposal | typed_endpoint
    detail: str


def workflow_platforms() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for (_intent, platform), wf in P.WORKFLOW_FOR.items():
        out.setdefault(wf, set()).add(platform)
    for wf, plats in _REDIRECTS.items():
        out.setdefault(wf, set()).update(plats)
    return out


def known_formats() -> set[str]:
    return {k[3] for k in P.PLATFORM_STEP_CAPABILITY if k[3] and not str(k[3]).startswith("b7d:")}


def entry_points(registry: CentralRegistry) -> dict[tuple[str, str, str], list[EntryPoint]]:
    """Every runtime entry point of every implemented triple (``registry.variants``); unreached triples map to []."""
    out: dict[tuple[str, str, str], list[EntryPoint]] = {t: [] for t in registry.variants}
    planner = P.Planner(registry)
    plats = workflow_platforms()
    fmts = sorted(known_formats())
    env_off = {"BN_ENV": "test"}  # every proposal OFF for the plan sweep
    import os

    saved = {k: os.environ.get(k) for k in ("BN_ENV", rp.ENV_VAR)}
    try:
        os.environ.update(env_off)
        os.environ.pop(rp.ENV_VAR, None)
        for wid, wf in registry.workflows.items():
            for st in wf.steps:
                for plat in sorted(plats.get(wid, ())):
                    default = planner.route(wid, st.index, st.owner_id, plat, None)
                    if default.capability_id and default.authorized:
                        t = (st.owner_id, default.capability_id, wid)
                        if t in out:
                            out[t].append(EntryPoint("plan_step", f"{wid} step {st.index} on {plat}"))
                    for f in fmts:
                        r = planner.route(wid, st.index, st.owner_id, plat, f)
                        if r.capability_id and r.authorized and r.capability_id != default.capability_id:
                            t = (st.owner_id, r.capability_id, wid)
                            if t in out:
                                out[t].append(EntryPoint("format_variant",
                                                         f"{wid} step {st.index} on {plat} format {f}"))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    for p in rp.PROPOSALS.values():
        for r_, c in p.supporting:
            for w in p.workflow_id.split("|"):
                if (r_, c, w) in out:
                    where = (f"replaces {w} step 1" if p.after_step == 0 else f"after {w} step {p.after_step}")
                    out[(r_, c, w)].append(EntryPoint("routing_proposal", f"{p.proposal_id} ({p.status}, {where})"))
    for t, path in TYPED_ENDPOINTS.items():
        if t in out:
            out[t].append(EntryPoint("typed_endpoint", path))
    for t in out:  # de-duplicate, keep order
        seen: set[EntryPoint] = set()
        out[t] = [e for e in out[t] if not (e in seen or seen.add(e))]
    return out


def primary(eps: list[EntryPoint]) -> EntryPoint | None:
    order = ("plan_step", "format_variant", "typed_endpoint", "routing_proposal")
    return min(eps, key=lambda e: order.index(e.kind)) if eps else None


__all__ = ["FM4_MEDIA_ENDPOINTS", "TYPED_ENDPOINTS", "fm4_media_runtime_present", "EntryPoint", "entry_points", "known_formats", "primary", "workflow_platforms"]

# Mission 40 recovery S6A: two media capabilities run after a render as one-step StepEngine plans
# (pipelines.invoke_capability -> capability_runtime) at the step their role owns: A22 C063 measures the YouTube
# carousel slideshow MP4 (media/render/production.py S6A block), A43 C030 clears the audio of the WhatsApp motion
# video (media/composer/produce.py S6A block). Both endpoints also run as media jobs (carousel / production_render).
S6A_MEDIA_ENDPOINTS: dict[tuple[str, str, str], str] = {
    ("A22", "C063", "W10"): f"POST {_C}/render/carousel (profile_key youtube:carousel, slideshow) | media job carousel "
                            "(capability_runtime, StepEngine)",
    ("A43", "C030", "W12"): f"POST {_C}/production/render (format whatsapp_motion) | media job production_render "
                            "(capability_runtime, StepEngine)",
}
if fm4_media_runtime_present():
    TYPED_ENDPOINTS.update(S6A_MEDIA_ENDPOINTS)
__all__ += ["S6A_MEDIA_ENDPOINTS"]
# end S6A
