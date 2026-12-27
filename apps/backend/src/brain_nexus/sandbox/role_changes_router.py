"""``/sandbox/v1/platform/role-changes`` (Mission 45, TR07-05): retire a role or give its work to another one. Platform administrators only.

A change is held while anything depends on the role, a second administrator confirms it, and it can be undone (``core.role_changes``)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.role_changes import RoleChanges
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call

ROLE = r"^A\d{2}$"


class StillNeeded(BaseModel):
    kind: Literal["steps", "abilities", "duties", "waited_for", "in_charge", "misfit", "took_over", "runs", "trials"]
    count: int
    text: str
    which: list[str] = Field(description="steps, abilities or roles by name; for runs and trials the clients")
    moved_by: Literal["release", "here"] = Field(description="release: only a new version of the program moves it; here: people do it in the application")


class RoleOfPlatform(BaseModel):
    role_id: str
    name: str
    retired: bool


class RoleChange(BaseModel):
    change_id: str
    role_id: str
    role: str
    successor_id: str | None
    successor: str | None = Field(description="the role that takes the work; null: the role is retired without one")
    state: Literal["held", "ready", "retired", "taken_back", "put_back"]
    still_needed: list[StillNeeded] = Field(description="what depends on the role now; empty is required for the confirmation")
    reason: str
    asked_by: str
    asked_by_me: bool
    asked_at: str
    confirmed_because: str | None
    confirmed_by: str | None
    confirmed_at: str | None
    ended_because: str | None
    ended_by: str | None
    ended_at: str | None


class RoleLook(BaseModel):
    role_id: str
    successor_id: str | None
    still_needed: list[StillNeeded]


class RoleChangeBoard(BaseModel):
    roles: list[RoleOfPlatform]
    changes: list[RoleChange]
    looked_at: RoleLook | None = Field(description="the role the question was about, before anybody asks for a change")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoleChangeIn(_In):
    role_id: str = Field(pattern=ROLE)
    successor_id: str | None = Field(default=None, pattern=ROLE)
    reason: str = Field(min_length=10, max_length=1000)


class RoleChangeEndIn(_In):
    event: Literal["confirmed", "taken_back", "put_back"]
    note: str = Field(min_length=10, max_length=1000)


def build_role_changes_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/role-changes", tags=["platform"], responses=STANDARD_ERRORS)
    store = RoleChanges(svc.db, svc.settings, svc.brain.registry)

    @r.get("", response_model=RoleChangeBoard)
    def board(role_id: str | None = None, successor_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.view, svc.principal(authorization), role_id or None, (successor_id or None) if role_id else None)

    @r.post("", response_model=RoleChangeBoard, status_code=201)
    def ask(body: RoleChangeIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.ask, svc.principal(authorization), body.role_id, body.successor_id, body.reason)

    @r.post("/{change_id}/events", response_model=RoleChangeBoard, status_code=201)
    def end(change_id: str, body: RoleChangeEndIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.end, svc.principal(authorization), change_id, body.event, body.note)

    return r


__all__ = ["build_role_changes_router"]
