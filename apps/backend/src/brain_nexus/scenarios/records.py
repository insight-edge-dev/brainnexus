"""Stage and scenario records (Batch 7 lane H). Plain data; ``synthetic`` is always true."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class StageStatus(str, Enum):
    PASS = "PASS"          # the stage did what the spec allows, with evidence
    HELD = "HELD"          # legitimately held by a gate / pending dependency (reason given); the scenario continues
    BLOCKED = "BLOCKED"    # an earlier stage left nothing to work on (reason given)
    FAILED = "FAILED"      # unexpected API behaviour: a defect, never hidden


@dataclass
class StageRecord:
    index: int
    name: str
    status: StageStatus = StageStatus.FAILED
    reason: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)  # paths relative to the scenario directory

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass
class NegativeCheck:
    name: str
    passed: bool
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScenarioReport:
    scenario: str
    title: str
    workflow_id: str
    brand_id: str
    channel_id: str
    stages: list[StageRecord] = field(default_factory=list)
    negatives: list[NegativeCheck] = field(default_factory=list)
    observations: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""
    synthetic: bool = True

    def stage(self, index: int) -> StageRecord:
        return next(s for s in self.stages if s.index == index)

    @property
    def outcome(self) -> str:
        """FAILED if any stage failed or any negative check failed; HELD if a stage is held/blocked; else PASS."""
        if any(s.status is StageStatus.FAILED for s in self.stages) or not all(n.passed for n in self.negatives):
            return "FAILED"
        if any(s.status in (StageStatus.HELD, StageStatus.BLOCKED) for s in self.stages):
            return "COMPLETED_WITH_HOLDS"
        return "PASS"

    def as_dict(self) -> dict[str, Any]:
        return {"scenario": self.scenario, "title": self.title, "workflow_id": self.workflow_id,
                "brand_id": self.brand_id, "channel_id": self.channel_id, "outcome": self.outcome,
                "stages": [s.as_dict() for s in self.stages],
                "negative_checks": [asdict(n) for n in self.negatives], "observations": list(self.observations),
                "started_at": self.started_at, "finished_at": self.finished_at, "synthetic": True,
                "real_publication": False, "real_spend": False, "real_provider_calls": False}

    def markdown(self) -> str:
        out = [f"# Scenario `{self.scenario}`: {self.title}", "",
               f"Workflow **{self.workflow_id}** · brand `{self.brand_id}` · channel `{self.channel_id}` · "
               f"outcome **{self.outcome}** · synthetic sandbox run (no real publication, spend or provider call)",
               "", "| # | Stage | Status | Reason | Artifacts |", "|---|---|---|---|---|"]
        for s in self.stages:
            arts = ", ".join(f"`{a}`" for a in s.artifacts) or "-"
            reason = (s.reason or "").replace("|", "/").replace("\n", " ")
            out.append(f"| {s.index} | {s.name} | {s.status.value} | {reason} | {arts} |")
        out += ["", "## Negative checks", "", "| Check | Result |", "|---|---|"]
        out += [f"| {n.name} | {'PASS' if n.passed else 'FAIL'} |" for n in self.negatives]
        if self.observations:
            out += ["", "## Observations", ""] + [f"- {o}" for o in self.observations]
        out += ["", f"Started {self.started_at} · finished {self.finished_at}", ""]
        return "\n".join(out)
