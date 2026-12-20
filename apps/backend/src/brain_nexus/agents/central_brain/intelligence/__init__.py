"""Central Brain intelligence tasks (Batch 6 lane B, sandbox, pre-T00). See ``base`` and ``tasks``."""

from __future__ import annotations

from brain_nexus.agents.central_brain.intelligence.base import (
    BrainContext,
    BrainProvenance,
    BrainTaskReadiness,
    BrainTaskResult,
    BrainTaskSpec,
    readiness,
    run_brain_task,
)
from brain_nexus.agents.central_brain.intelligence.guard import guard_output
from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS, admit_delegation, candidates


def readiness_list() -> list[BrainTaskReadiness]:
    """Read-only readiness of every intelligence task. ``live_validated`` is always False (no real call made)."""
    return [readiness(s) for _, s in sorted(BRAIN_TASKS.items())]


__all__ = ["BRAIN_TASKS", "BrainContext", "BrainProvenance", "BrainTaskReadiness", "BrainTaskResult",
           "BrainTaskSpec", "admit_delegation", "candidates", "guard_output", "readiness", "readiness_list",
           "run_brain_task"]
