"""Primitives shared by every sandbox skill module (W12 text skills, W09 short-video skills)."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from brain_nexus.agents.central_brain.contracts import ResultStatus


class StepRuntime(Protocol):
    def generate(self, prompt: str) -> Any: ...  # ProviderResult via the budgeted gateway handle

    def use_tool(self, name: str) -> None: ...  # deterministic allowlist check; raises on denial


class SkillModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HandlerResult:
    def __init__(self, status: ResultStatus, output: BaseModel, warnings: tuple[str, ...] = (),
                 confidence: float | None = None):
        self.status, self.output, self.warnings, self.confidence = status, output, warnings, confidence


class KnowledgePoint(SkillModel):
    item_id: str
    text: str


class DraftSentence(SkillModel):
    text: str
    support: tuple[str, ...]


__all__ = ["StepRuntime", "SkillModel", "HandlerResult", "KnowledgePoint", "DraftSentence"]
