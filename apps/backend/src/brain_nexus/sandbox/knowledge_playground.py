"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): ask what is known, without making a piece.

``POST /sandbox/v1/knowledge-playground/tries`` asks the same function every agent uses (``memory.find.find_knowledge``) and,
when wanted, writes the content brief with the same step production uses (``skills.editorial_brief``) on a runtime that has
no AI service at all: nothing is ordered and nothing costs anything. With a second instruction the brief is made twice, so
that a person sees what the instruction changes and which of its sentences are not followed, and why.

A try is stored with its question, its filters, and which entries in which version were found; never with their text, so a
deleted entry is gone here as well.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.agents.central_brain import brand_voice, skills
from brain_nexus.agents.central_brain.category_knowledge import MIN_RELEVANCE_TO_GROUND
from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, row
from brain_nexus.core.contracts import Scope
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_both, brand_principal
from brain_nexus.memory.find import find_knowledge
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE, ComposedItem, SearchStateOut
from brain_nexus.sandbox.intelligence_ops_router import guarded

HIT_REFS = ("item_ref", "entry_id", "version", "level", "title", "score", "usage", "trust", "why")
REMARKS = {"brief.tone_source_missing": "The brand has not said yet how it wants to sound."}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class PlaygroundAsk(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    tenant_id: str | None = Field(default=None, max_length=128)
    question: str = Field(min_length=2, max_length=2000)
    node_id: str | None = Field(default=None, pattern=UUID_RE)
    agent_role: str | None = Field(default=None, max_length=32)
    min_trust: Literal["low", "normal", "high"] | None = None
    max_age_days: int | None = Field(default=None, ge=1, le=36500)
    k: int = Field(default=8, ge=1, le=30)
    brief_for: Literal["whatsapp", "instagram", "youtube", "facebook", "linkedin", "x"] | None = None
    instruction: str | None = Field(default=None, max_length=4000)


class PlaygroundHit(ComposedItem):
    age_days: int | None = None
    valid_until: str | None = None
    retrieved_at: str | None = None
    why: str


class PlaygroundIdea(_Out):
    title: str
    angle: str
    score: float
    chosen: bool


class PlaygroundPoint(_Out):
    item_ref: str
    text: str


class PlaygroundLeft(_Out):
    source: str
    text: str
    why: str


class PlaygroundBrief(_Out):
    made_by: Literal["fixed_rules"] = "fixed_rules"
    enough: bool
    reason: str | None = None
    title: str
    brief: str
    ideas: list[PlaygroundIdea]
    points: list[PlaygroundPoint]
    remarks: list[str]
    manner: str
    audience: str | None = None
    avoid: list[str]
    instead: list[str]
    emphasis: list[str]
    followed: list[str]
    not_followed: list[PlaygroundLeft]


class PlaygroundAnswer(_Out):
    try_id: str
    brand_id: str
    question: str
    asked_at: str
    asked_by: str
    items: list[PlaygroundHit]
    left_out: dict[str, int]
    screened: int
    search: SearchStateOut
    uncertainty: Literal["nothing_found", "context_only", "supported"]
    brief: PlaygroundBrief | None = None
    with_instruction: PlaygroundBrief | None = None


class PlaygroundTryHit(_Out):
    entry_id: str | None = None
    version: int | None = None
    title: str | None = None
    usage: str


class PlaygroundTry(_Out):
    try_id: str
    question: str
    filters: dict[str, Any]
    hits: list[PlaygroundTryHit]
    search_mode: Literal["words", "meaning"]
    created_by: str
    created_at: str


class PlaygroundTries(_Out):
    tries: list[PlaygroundTry]


class _NoService:
    """The runtime of a step without any AI service: a tool of the step may be used, text is only the step's own."""

    def use_tool(self, name: str) -> None:
        return None

    def generate(self, prompt: str) -> Any:
        return type("Said", (), {"output": prompt})()


def how_sure(hits: list[dict[str, Any]]) -> str:
    """``supported``: approved knowledge meets the question about as well as the best entry does. One common word is no support: what
    answers the question may be the one entry nobody approved yet."""
    best = max((len(h.get("found_by") or []) for h in hits), default=0)
    if any(h["usage"] == "claim_support" and 2 * len(h.get("found_by") or []) >= best for h in hits):
        return "supported"
    return "context_only" if hits else "nothing_found"


def make_brief(question: str, platform: str, brand_id: str, hits: list[dict[str, Any]], said: dict[str, Any] | None,
               instruction: str | None) -> dict[str, Any]:
    """The brief production's first step writes from these hits, with the brand's own statements and one instruction more."""
    asked = question.strip().rstrip("?.! ") or question  # what was typed is the subject, as in the Content Studio
    n = normalize(ObjectiveRequest(objective=f"Topic: {asked}", brand_id=brand_id, platform=platform, channel_id="playground"))
    points = tuple(skills.KnowledgePoint(item_id=h["item_ref"], text=h["content"]) for h in hits if h["usage"] == "claim_support"
                   and h.get("distance") is not None and 1.0 - float(h["distance"]) >= MIN_RELEVANCE_TO_GROUND)
    settings = (said or {}).get("settings") or {}
    wishes, left = list((said or {}).get("wishes") or []), list((said or {}).get("not_followed") or [])
    if instruction:
        kept, no = brand_voice.screen("the instruction you typed", instruction)
        wishes, left = [*kept, *wishes][:brand_voice.MAX_WISHES], [*no, *left]
    voice = brand_voice.voice_of(settings, wishes) if settings or wishes else None
    res = skills.editorial_brief(_NoService(), skills.BriefInput(  # type: ignore[arg-type]
        topic=n.intent.topic or question[:200], keywords=tuple(n.keywords), financial=n.intent.domain.startswith("finance"),
        platform=platform, knowledge=points, history_titles=(), voice=voice,
        guidelines=tuple(x for x in (*(settings.get(k) for k in ("tone", "brand_voice")), *(w["text"] for w in wishes)) if x)))
    out: Any = res.output
    best = next(i for i in out.ideas if i.idea_id == out.selected_idea_id)
    return {"enough": bool(points), "reason": None if points else
            "No approved knowledge was found for this question. Production would stop here instead of inventing facts.",
            "title": best.title, "brief": out.brief,
            "ideas": [{"title": i.title, "angle": i.angle, "score": i.scores.total, "chosen": i is best} for i in out.ideas],
            "points": [{"item_ref": k.item_id, "text": k.text} for k in out.key_points],
            "remarks": [REMARKS.get(f["rule"], f["detail"][:1].upper() + f["detail"][1:]) for f in out.brief_findings
                        if f["rule"] != "brief.no_knowledge"],
            "manner": voice.manner if voice else "plain", "audience": voice.audience if voice else None,
            "avoid": list(voice.avoid) if voice else [], "instead": [f"{a} instead of {b}" for a, b in voice.prefer] if voice else [],
            "emphasis": list(voice.focus) if voice else [], "followed": [w["text"] for w in wishes], "not_followed": left}


def reader(db: Any, settings: Any, p: Principal, tenant_id: str | None, brand_id: str) -> tuple[Principal, str]:
    """The caller narrowed to this brand. A platform administrator asks as the client would, and that look is recorded."""
    tenant = tenant_id or p.scope.tenant_id
    if is_platform_admin(p) and tenant != p.scope.tenant_id:
        with db.scoped(tenant) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": brand_id, "t": tenant}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            audit_both(conn, settings, p, tenant, "client.knowledge.asked", brand_id, {"brand_id": brand_id})
        return dataclasses.replace(p, scope=Scope(tenant_id=tenant, brand_id=brand_id, property_id=None)), tenant
    return brand_principal(p, tenant, brand_id), tenant


def ask(db: Any, settings: Any, p: Principal, body: PlaygroundAsk, roles: set[str]) -> dict[str, Any]:
    if body.agent_role and body.agent_role not in roles:
        raise ClientError(422, "VALIDATION_FAILED", "this agent does not exist")
    for t in (body.question, body.instruction):
        if t and secret_kinds(t):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a password or key; nothing was stored")
    p, tenant = reader(db, settings, p, body.tenant_id, body.brand_id)
    levels = ("shared", "client") if is_client(p) else ("shared", "client", "brand")  # brand memory stays internal
    out = find_knowledge(db, settings, p, tenant, body.brand_id, body.question, node_id=body.node_id, agent_role=body.agent_role,
                         levels=levels, min_trust=body.min_trust, max_age_days=body.max_age_days, k=body.k)
    hits = out["items"]
    brief = second = None
    if body.brief_for:
        said = brand_voice.said(db, tenant, body.brand_id, platform=body.brief_for)
        brief = make_brief(body.question, body.brief_for, body.brand_id, hits, said, None)
        if (body.instruction or "").strip():
            second = make_brief(body.question, body.brief_for, body.brand_id, hits, said, body.instruction)
    filters = {**out["filters"], "brief_for": body.brief_for}
    kept = {k: v for k, v in filters.items() if v is not None}
    refs = [{k: h.get(k) for k in HIT_REFS} for h in hits]
    slim = lambda b: b and {k: b[k] for k in ("title", "enough", "manner", "followed")}  # noqa: E731 - no text of an entry
    with db.scoped(tenant, body.brand_id) as conn:
        r = conn.execute(text(
            "INSERT INTO knowledge_tries (tenant_id, brand_id, question, filters, hits, search_mode, brief, compared, created_by) VALUES"
            " (:t, :b, :q, CAST(:f AS jsonb), CAST(:h AS jsonb), :m, CAST(:br AS jsonb), CAST(:c AS jsonb), :a)"
            " RETURNING try_id, created_at"),
            {"t": tenant, "b": body.brand_id, "q": body.question, "f": json.dumps(kept), "h": json.dumps(refs), "m": out["search"]["mode"],
             "br": json.dumps(slim(brief)) if brief else None, "c": json.dumps(slim(second)) if second else None,
             "a": p.actor_id}).mappings().one()
    return {"try_id": str(r["try_id"]), "brand_id": body.brand_id, "question": body.question, "asked_at": row(r)["created_at"],
            "asked_by": p.actor_id, "items": hits, "left_out": out["left_out"], "screened": len(out["quarantined"]),
            "search": out["search"], "uncertainty": how_sure(hits),
            "brief": brief, "with_instruction": second}


def tries(db: Any, settings: Any, p: Principal, tenant_id: str | None, brand_id: str, limit: int) -> dict[str, Any]:
    _, tenant = reader(db, settings, p, tenant_id, brand_id)
    with db.scoped(tenant, brand_id) as conn:
        if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": brand_id, "t": tenant}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        return {"tries": [row(r) for r in conn.execute(text(
            "SELECT try_id, question, filters, hits, search_mode, created_by, created_at FROM knowledge_tries WHERE brand_id=:b"
            " ORDER BY created_at DESC, try_id LIMIT :n"), {"b": brand_id, "n": limit}).mappings()]}


def build_playground_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/knowledge-playground", tags=["knowledge-library"], responses=STANDARD_ERRORS)

    @r.post("/tries", response_model=PlaygroundAnswer, operation_id="playground_ask")
    def playground_ask(body: PlaygroundAsk, authorization: Annotated[str | None, Header()] = None):
        return guarded(ask, svc.db, svc.settings, svc.principal(authorization, client_ok=True), body, set(svc.brain.registry.agents))

    @r.get("/tries", response_model=PlaygroundTries, operation_id="playground_tries")
    def playground_tries(brand_id: Annotated[str, Query(min_length=1, max_length=128)],
                         tenant_id: Annotated[str | None, Query(max_length=128)] = None,
                         limit: Annotated[int, Query(ge=1, le=100)] = 20, authorization: Annotated[str | None, Header()] = None):
        return guarded(tries, svc.db, svc.settings, svc.principal(authorization, client_ok=True), tenant_id, brand_id, limit)

    return r


__all__ = ["ask", "build_playground_router", "make_brief", "tries"]
