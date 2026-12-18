"""Workflow I/O dataclasses (plain data; safe inside the Temporal workflow sandbox)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ContentTaskInput:
    task_id: str
    tenant_id: str  # server-derived from the authenticated principal that started the workflow
    brand_id: str
    property_id: str | None
    actor_id: str
    brief: str
    idempotency_key: str
    max_units: int = 50
    fail_draft_attempts: int = 0  # test hook: inject transient failures in generate_draft


@dataclass
class ReserveResult:
    decision: str
    reason: str
    reservation_id: str | None


@dataclass
class DraftResult:
    draft_sha256: str
    draft: str
    synthetic: bool
    steps: int
    attempt: int


@dataclass
class ApprovalRequestResult:
    approval_id: str
    status: str


@dataclass
class ContentTaskResult:
    status: str
    reason: str
    reservation_id: str | None = None
    draft_sha256: str | None = None
    approval_id: str | None = None
    draft: str | None = None
    synthetic: bool = True
    draft_attempt: int = 0
