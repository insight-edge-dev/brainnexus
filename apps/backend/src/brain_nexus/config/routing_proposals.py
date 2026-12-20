"""Batch 7 lane D: config-driven routing PROPOSALS for supporting roles (sandbox, pre-T00).

RC4 names some roles only as *supporting* a workflow (``agents[].supportingWorkflows`` in
``reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json``)
and gives them no step (``workflows[].steps[].owner`` never names them). The spec therefore permits several
placements; none is authoritative. Each placement implemented here is a reversible PROPOSAL:

* status ``PROPOSED`` (an owner/L00 decision is required to accept it; see docs/sandbox/B7_D_routing.md);
* **default OFF**: a proposal runs only when its id is listed in ``BN_ROUTING_PROPOSALS`` (comma separated);
  with the variable unset every plan, step and output is exactly as before this module existed;
* advisory: a supporting run is recorded next to the owner step (event kind ``routing``); it never changes the
  plan, the step's output, the approval, or the workflow's final status, and it never approves anything.

Rollback: unset ``BN_ROUTING_PROPOSALS`` (runtime) or delete this module and the lane D blocks (code).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_VAR = "BN_ROUTING_PROPOSALS"


@dataclass(frozen=True)
class RoutingProposal:
    proposal_id: str
    workflow_id: str
    after_step: int  # the owner step whose output the supporting roles review
    supporting: tuple[tuple[str, str], ...]  # (role, capability) pairs; each must be mapped to workflow_id
    selection: str  # how the supporting roles for one run are chosen (deterministic)
    rc4_sources: tuple[str, ...]
    status: str = "PROPOSED"


PROPOSALS: dict[str, RoutingProposal] = {
    # A49 + A56..A60 support W21 (agents[A49|A56..A60].supportingWorkflows contains "W21"; roleMappings
    # (A49,O49,W21) ... (A60,O60,W21)). W21 step 2 output is the "Challenger candidate" (workflows[W21].steps[1]);
    # A56..A60 responsibilities are domain prompt modules, A49's "review architecture changes and compatibility".
    # Proposed placement: review the step-2 challenger before the independent comparison (step 3). The domain
    # specialist is the one whose agents[].dependencies contain the target role (RC4 dependency list = its domain).
    "RP-W21-DOMAIN-PROMPT-REVIEW": RoutingProposal(
        proposal_id="RP-W21-DOMAIN-PROMPT-REVIEW", workflow_id="W21", after_step=2,
        supporting=(("A49", "O49"), ("A56", "O56"), ("A57", "O57"), ("A58", "O58"), ("A59", "O59"),
                    ("A60", "O60")),
        selection="A49 always (architecture review); A56..A60 only when the W21 target role is in the specialist's "
                  "RC4 agents[].dependencies",
        rc4_sources=("TEAM_REQUIREMENTS_TREE_RC3.json agents[A49,A56..A60].supportingWorkflows",
                     "TEAM_REQUIREMENTS_TREE_RC3.json agents[A49,A56..A60].responsibilities/acceptance/dependencies",
                     "TEAM_REQUIREMENTS_TREE_RC3.json roleMappings (A49,O49,W21) (A56,O56,W21) (A57,O57,W21) "
                     "(A58,O58,W21) (A59,O59,W21) (A60,O60,W21)",
                     "TEAM_REQUIREMENTS_TREE_RC3.json workflows[W21].steps[1] 'Challenger candidate' (A51)")),
}


def enabled_proposals(env: dict[str, str] | None = None) -> frozenset[str]:
    """Proposal ids switched on for this process (default: none). Unknown ids are ignored, never guessed."""
    raw = (env if env is not None else os.environ).get(ENV_VAR, "")
    return frozenset(x.strip() for x in raw.split(",") if x.strip() in PROPOSALS)


def proposals_after(workflow_id: str, step_index: int, env: dict[str, str] | None = None) -> list[RoutingProposal]:
    on = enabled_proposals(env)
    return [p for p in PROPOSALS.values() if p.proposal_id in on and p.workflow_id == workflow_id
            and p.after_step == step_index]


__all__ = ["ENV_VAR", "PROPOSALS", "RoutingProposal", "enabled_proposals", "proposals_after"]

# Batch 7 lane D: A15 owns W08/W09 step 1 (workflows[W08|W09].steps[0]) and two mapped YouTube capabilities produce a
# step-1 script there: C058 (W08) / C021 (W09) today, and C057 "Description and references" (roleMappings (A15, C057,
# W08|W09)). RC4 does not say which one step 1 runs, so C057 is an opt-in replacement that returns a superset of the
# same script contract (skills_b7d_description). The planner reads this at plan time; plans are unchanged when OFF.
PROPOSALS["RP-W08-W09-DESCRIPTION-REFERENCES"] = RoutingProposal(
    proposal_id="RP-W08-W09-DESCRIPTION-REFERENCES", workflow_id="W08|W09", after_step=0,
    supporting=(("A15", "C057"),),
    selection="when enabled, W08/W09 step 1 on YouTube runs C057 (C058/C021 script + description and references) "
              "instead of C058/C021",
    rc4_sources=("TEAM_REQUIREMENTS_TREE_RC3.json capabilities[C057] (owner A15, YouTube)",
                 "TEAM_REQUIREMENTS_TREE_RC3.json roleMappings (A15,C057,W08) (A15,C057,W09)",
                 "TEAM_REQUIREMENTS_TREE_RC3.json workflows[W08|W09].steps[0] 'Script with timing and claims' (A15)"))

# Batch 8 lane E: profile-aware defaults. RC4 teamDecisions[Q01] (LOCKED): "Draft, research, propose, classify, test,
# and run no-side-effect sandbox tasks autonomously within caps"; both proposals are no-side-effect (advisory review
# recorded as a routing event / a description proposal with applied=false; no plan, approval or status change), so
# the local sandbox profile (BN_ENV=dev|development, what ./dev.sh exports) runs them by default. Staging and
# production never run them until their ADR is accepted (the variable is ignored there: fail closed). The test
# profile and an unset BN_ENV keep the explicit opt-in. An explicit BN_ROUTING_PROPOSALS (even empty) always wins in
# the sandbox profile, so BN_ROUTING_PROPOSALS= turns both off.
# RP-W08-W09-DESCRIPTION-REFERENCES is equally permitted but stays opt-in in the sandbox for now: it replaces the
# W08/W09 step-1 capability (C058/C021 -> C057, a superset contract) and the demonstration scenario runner
# (scenarios/runner.py, another lane) still reads the step-1 script under C058/C021. Add it here once that reader
# also accepts C057.
SANDBOX_DEFAULT_ON: frozenset[str] = frozenset({"RP-W21-DOMAIN-PROMPT-REVIEW"})
SANDBOX_PROFILES = frozenset({"dev", "development"})
DEPLOYED_PROFILES = frozenset({"staging", "production"})


def enabled_proposals(env: dict[str, str] | None = None) -> frozenset[str]:  # noqa: F811
    """Proposal ids switched on for this process. Unknown ids are ignored, never guessed."""
    e = env if env is not None else os.environ
    profile = (e.get("BN_ENV") or "").strip().lower()
    if profile in DEPLOYED_PROFILES:
        return frozenset()
    raw = e.get(ENV_VAR)
    if raw is None:
        return SANDBOX_DEFAULT_ON if profile in SANDBOX_PROFILES else frozenset()
    return frozenset(x.strip() for x in raw.split(",") if x.strip() in PROPOSALS)

# Final mission fm-1-capabilities: supporting-role placements for A07, A30 and A31 (agents[].supportingWorkflows;
# roleMappings). Same mechanism and rules as RP-W21-DOMAIN-PROMPT-REVIEW: PROPOSED, advisory (a ``routing`` event next
# to the owner step; never a plan, output, approval or status change), opt-in through BN_ROUTING_PROPOSALS (not in
# SANDBOX_DEFAULT_ON), ignored in staging/production. Handlers: agents/central_brain/skills_fm1_supporting.py.
_FM1_SRC = "TEAM_REQUIREMENTS_TREE_RC3.json"
for _p in (
    RoutingProposal(
        proposal_id="RP-W05-COMPETITOR-REFERENCES", workflow_id="W05", after_step=1, supporting=(("A07", "C010"),),
        selection="after the W05 step-1 scored opportunities: A07 C010 maps the opportunities' topics against a "
                  "permitted reference sample (none authorized: UNAVAILABLE + W04 manual-observation request)",
        rc4_sources=(f"{_FM1_SRC} agents[A07].supportingWorkflows (W02, W05)", f"{_FM1_SRC} roleMappings (A07,C010,W05)",
                     f"{_FM1_SRC} capabilities[C010]", f"{_FM1_SRC} workflows[W05].steps[0] 'Scored opportunity' (A10)")),
    RoutingProposal(
        proposal_id="RP-W02-COMPETITOR-REFERENCES", workflow_id="W02", after_step=6, supporting=(("A07", "C010"),),
        selection="after the W02 step-6 research brief: A07 C010 on the run's topic (same rules as W05)",
        rc4_sources=(f"{_FM1_SRC} agents[A07].supportingWorkflows (W02, W05)", f"{_FM1_SRC} roleMappings (A07,C010,W02)",
                     f"{_FM1_SRC} workflows[W02].steps[5] 'Demand baseline and research brief' (A05)")),
    RoutingProposal(
        proposal_id="RP-W14-TITLE-PACKAGING", workflow_id="W14", after_step=1, supporting=(("A30", "C055"),),
        selection="after the W14 step-1 validated calendar on a YouTube channel only: A30 C055 title proposals",
        rc4_sources=(f"{_FM1_SRC} agents[A30].supportingWorkflows (W14, W18)", f"{_FM1_SRC} roleMappings (A30,C055,W14)",
                     f"{_FM1_SRC} capabilities[C055] (YouTube)", f"{_FM1_SRC} workflows[W14].steps[0] (A27)")),
    RoutingProposal(
        proposal_id="RP-W12-CHANNEL-PROMISE", workflow_id="W12", after_step=2, supporting=(("A31", "C095"),),
        selection="after the W12 step-2 native copy (WhatsApp): A31 C095 channel identity and utility promise",
        rc4_sources=(f"{_FM1_SRC} agents[A31].supportingWorkflows (W12, W15)", f"{_FM1_SRC} roleMappings (A31,C095,W12)",
                     f"{_FM1_SRC} capabilities[C095] (WhatsApp Channels)", f"{_FM1_SRC} workflows[W12].steps[1] (A15)")),
    RoutingProposal(
        proposal_id="RP-W15-CHANNEL-PROFILE", workflow_id="W15", after_step=1, supporting=(("A31", "C061"),
                                                                                          ("A31", "C095")),
        selection="after the W15 step-1 journey map: A31 C061 for a YouTube channel in scope, A31 C095 for a "
                  "WhatsApp channel in scope",
        rc4_sources=(f"{_FM1_SRC} agents[A31].supportingWorkflows (W12, W15)",
                     f"{_FM1_SRC} roleMappings (A31,C061,W15) (A31,C095,W15)", f"{_FM1_SRC} capabilities[C061|C095]",
                     f"{_FM1_SRC} workflows[W15].steps[0] 'Journey map' (A33)")),
):
    PROPOSALS[_p.proposal_id] = _p
# end Final mission fm-1-capabilities
