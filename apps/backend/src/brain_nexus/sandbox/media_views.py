"""Response parts that the execution, content, library and approval pages share (Mission 44; sandbox, pre-T00)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Output = Literal["real_ai", "development_test", "own_file", "sandbox"]


class PassedOver(BaseModel):
    engine: str
    reason: str


class StepRequest(BaseModel):
    """One order to a provider, with the recorded reason for the engine and the metered cost."""
    need_id: str
    role: str
    provider: str
    model: str | None
    engine: str | None
    state: Literal["queued", "running", "completed", "held", "failed", "skipped"]
    reasons: list[str]
    passed_over: list[PassedOver]
    note: str | None
    reserved_microcredits: int | None
    cost_microcredits: int | None
    cost_status: str | None
    units: int | None
    real: bool
    asset_sha256: str | None
    started_at: str | None
    finished_at: str | None
