"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): the pages where people feed and keep knowledge.

The same endpoints twice: ``/sandbox/v1/platform/library`` (knowledge of the platform and its categories; platform
administrators) and ``/sandbox/v1/clients/{tenant_id}/library`` (private knowledge of one client or one of its brands: the
client's members read, its administrator writes, an editor writes for the own brand). Rules live in ``memory.library``.
"""

from __future__ import annotations

import base64
import binascii
import inspect
from functools import partial, update_wrapper
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core import ai_use
from brain_nexus.memory import subject_guides
from brain_nexus.memory.library import FILES, MAX_FILE, Library
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE
from brain_nexus.sandbox.intelligence_ops_router import guarded, idem
from brain_nexus.sandbox.service import SandboxError

BASES = {"shared": "/sandbox/v1/platform/library", "client": "/sandbox/v1/clients/{tenant_id}/library"}
Trust = Literal["high", "normal", "low"]
Basis = Literal["own_property", "public_api_terms", "licensed", "client_supplied", "open_license"]
Kind = Literal["file", "text", "address", "image", "transcript"]
Auth = Annotated[str | None, Header()]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class LibraryDetails(_In):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    brand_id: str | None = Field(default=None, max_length=128)
    node_id: str | None = Field(default=None, pattern=UUID_RE)
    tags: list[str] | None = Field(default=None, max_length=20)
    agents: list[str] | None = Field(default=None, max_length=100)
    owner: str | None = Field(default=None, max_length=200)
    trust: Trust | None = None
    permission_basis: Basis | None = None
    valid_from: str | None = Field(default=None, max_length=40)
    valid_until: str | None = Field(default=None, max_length=40)


class LibraryContent(_In):
    filename: str | None = Field(default=None, max_length=300)
    content_base64: str | None = Field(default=None, max_length=MAX_FILE * 4 // 3 + 8)
    text: str | None = Field(default=None, max_length=2_100_000)
    text_kind: Literal["text", "transcript"] = "text"


class LibraryFeedIn(LibraryDetails, LibraryContent):
    """Exactly one of: a file (name and content), a text, an address."""
    url: str | None = Field(default=None, max_length=2048)
    purpose: Literal["facts", "competitors"] = "facts"  # what is said about competitors waits for a second person and never proves a statement
    ai_use: Literal["allowed", "refused"] | None = None  # may AI read it? None: nobody said it yet, so it does not (TR15-01)
    ai_use_note: str | None = Field(default=None, max_length=1000)
    batch_id: str | None = Field(default=None, pattern=UUID_RE)
    synthetic: bool = False


class LibraryVersionIn(LibraryContent):
    after_version: int | None = Field(default=None, ge=1, description="the newest version the person saw; refused when there is a newer one")
    description: str | None = Field(default=None, max_length=4000)
    note: str | None = Field(default=None, max_length=500)


class LibraryReasonIn(_In):
    reason: str = Field(min_length=3, max_length=500)


class LibraryDecisionIn(_In):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)


class LibraryEntryVersion(_Out):
    version: int
    filename: str | None = None
    media_type: str
    byte_size: int
    sha256: str
    has_original: bool
    extractor: str | None = None
    char_count: int
    section_count: int
    truncated: bool
    measured: dict[str, Any] = {}
    status: Literal["preparing", "review", "current", "old", "failed", "erased"]
    review_state: Literal["unreviewed", "approved", "rejected"]
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_note: str | None = None
    note: str | None = None
    created_by: str
    created_at: str | None = None


class LibraryStage(_Out):
    stage: str
    at: str


class LibraryJobState(_Out):
    job_id: str
    entry_id: str
    version: int
    batch_id: str
    action: Literal["add", "new_version", "again", "refresh"]
    stage: Literal["uploaded", "queued", "extracting", "checking", "indexing", "ready", "review", "failed", "stopped"]
    error_code: str | None = None
    error_text: str | None = None
    what_to_do: str | None = None
    attempts: int
    history: list[LibraryStage] = []
    created_by: str
    created_at: str | None = None
    updated_at: str | None = None
    finished_at: str | None = None


class LibraryJob(LibraryJobState):
    title: str
    kind: Kind
    brand_id: str | None = None
    filename: str | None = None
    byte_size: int
    can_retry: bool
    entry_deleted: bool = False  # the reading ended well, and the entry was deleted later


class LibraryEntry(_Out):
    entry_id: str
    purpose: Literal["facts", "guide", "competitors"] = "facts"
    level: Literal["shared", "client"]
    scope: Literal["platform", "category", "client", "brand"]
    brand_id: str | None = None
    node_id: str | None = None
    node_path: str | None = None
    kind: Kind
    title: str
    description: str | None = None
    tags: list[str]
    agents: list[str]
    owner: str
    trust: Trust
    permission_basis: Basis
    ai_use: Literal["unknown", "allowed", "refused"]
    ai_use_by: str | None = None
    ai_use_at: str | None = None
    ai_use_note: str | None = None
    source_url: str | None = None
    valid_from: str | None = None
    valid_until: str | None = None
    state: Literal["working", "waits_for_review", "failed", "stopped", "in_use", "not_yet_valid", "expired", "archived", "deleted"]
    current_version: int | None = None
    versions: int
    current: LibraryEntryVersion | None = None
    last_job: LibraryJobState | None = None
    synthetic: bool
    created_by: str
    created_at: str | None = None
    updated_at: str | None = None
    ended_by: str | None = None
    ended_at: str | None = None
    end_reason: str | None = None


class AiUseSource(_Out):
    """A source and what a person recorded about it: may AI read it? ``texts``: how many texts came from it."""
    kind: Literal["source", "entry", "note", "research_source", "research_item"]
    id: str
    name: str
    brand_id: str | None = None
    url: str | None = None
    permission_basis: str | None = None
    texts: int
    created_by: str | None = None
    created_at: str | None = None
    ai_use: Literal["unknown", "allowed", "refused"]
    ai_use_by: str | None = None
    ai_use_at: str | None = None
    ai_use_note: str | None = None
    sentence: str
    may_decide: bool


class AiUseOverview(_Out):
    level: Literal["shared", "client"]
    tenant_id: str
    state: Literal["unknown", "allowed", "refused"]
    sentence: str
    counts: dict[str, int]
    items: list[AiUseSource]
    not_shown: int


class AiUseRef(_In):
    kind: Literal["source", "entry", "note", "research_source", "research_item"]
    id: str = Field(pattern=UUID_RE)
    brand_id: str | None = Field(default=None, max_length=128)


class AiUseDecisionIn(_In):
    items: list[AiUseRef] = Field(min_length=1, max_length=100)
    answer: Literal["allowed", "refused"]
    note: str = Field(min_length=3, max_length=1000)  # what it rests on: the contract, the terms, the word of the owner


class AiUseDecision(_Out):
    decided: int
    ai_use: Literal["allowed", "refused"]
    sentence: str


class LibraryMayFeed(_Out):
    """``all``: every place of this level; ``brand_id``: only this brand."""
    all: bool
    brand_id: str | None = None


class LibraryBrandWithout(_Out):
    """A brand that does not use the knowledge of the whole client. ``partly``: it may use some subject areas."""
    brand_id: str
    name: str
    partly: bool


class LibraryEntries(_Out):
    brands_without_access: list[LibraryBrandWithout] = []
    may_feed: LibraryMayFeed
    entries: list[LibraryEntry]
    total: int
    counts: dict[str, int]


class LibraryTwin(_Out):
    """The same content, kept for another brand or category of the same client."""
    entry_id: str
    title: str
    brand_id: str | None = None
    category: str | None = None


class LibraryFed(_Out):
    entry: LibraryEntry
    job: LibraryJobState | None = None
    already_there: bool
    also_in: list[LibraryTwin] = []


class LibraryJobs(_Out):
    jobs: list[LibraryJob]
    waiting: int


class LibrarySection(_Out):
    item_id: str
    section: int
    title: str
    content: str
    status: str
    quarantine_reason: str | None = None
    topics: list[str] = []


class LibraryEntryUse(_Out):
    tenant_id: str
    brand_id: str
    execution_id: str | None = None
    title: str | None = None
    status: str
    used_at: str | None = None
    version: int | None = None
    cited: bool


class LibraryMay(_Out):
    edit: bool
    review: bool


class LibraryMayBelong(_Out):
    """A subject area this text seems to speak about, and the words that say so. A person decides."""
    node_id: str
    path: str
    words: list[str]


class LibraryEntryDetail(LibraryEntry):
    language: str | None = None
    may_belong_to: list[LibraryMayBelong] = []
    history: list[LibraryEntryVersion]
    shown_version: int
    sections: list[LibrarySection]
    jobs: list[LibraryJob]
    used_by: list[LibraryEntryUse]
    may: LibraryMay


class LibraryConsequence(_Out):
    entry_id: str
    title: str
    versions: int
    bytes: int
    pieces: int
    clients: int
    brands: int
    text: str


class LibraryDeleted(_Out):
    entry_id: str
    status: str
    held: int


class LibraryAgent(_Out):
    role_id: str
    name: str
    department: str


class LibraryOptions(_Out):
    file_types: list[str]
    largest_file: int
    largest_by_type: dict[str, int]
    reads_web_pages: bool = False
    agents: list[LibraryAgent]


def _content(body: LibraryContent) -> dict[str, Any]:
    d = body.model_dump()
    raw = d.pop("content_base64")
    if raw is not None:
        try:
            d["data"] = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise SandboxError(422, "VALIDATION_FAILED", "the file did not arrive complete; send it again") from None
        if not d["data"]:
            raise SandboxError(422, "FILE_EMPTY", "the file is empty")
    return d


class GuideTerm(_In):
    term: str = Field(min_length=1, max_length=120)
    meaning: str = Field(min_length=1, max_length=600)


class GuideParts(_In):
    """The parts of a guide of a subject area. What is left empty says nothing."""
    audience: str | None = Field(default=None, max_length=1500)
    terms: list[GuideTerm] = Field(default=[], max_length=80)
    restrictions: list[Annotated[str, Field(min_length=3, max_length=300)]] = Field(default=[], max_length=40)
    strategy: str | None = Field(default=None, max_length=3000)
    formats: list[Annotated[str, Field(min_length=2, max_length=300)]] = Field(default=[], max_length=30)
    visual: str | None = Field(default=None, max_length=3000)
    fresh_days: int | None = Field(default=None, ge=1, le=3650)


class GuideIn(GuideParts):
    node_id: str = Field(pattern=UUID_RE)
    brand_id: str | None = Field(default=None, max_length=128)
    newest: int | None = Field(default=None, ge=1)  # the newest version the person saw; empty when there was none
    note: str | None = Field(default=None, max_length=500)


class GuideVersion(_Out):
    version: int
    created_by: str
    created_at: str | None = None
    reviewed_by: str | None = None
    note: str | None = None
    parts: GuideParts


class SubjectGuide(_Out):
    entry: LibraryEntry
    newest: int
    in_force: GuideVersion | None = None
    waiting: GuideVersion | None = None


class GuideProposal(_Out):
    """What a text of the library would put into a guide, in its own words. Nothing is stored; a person reads and sends it."""
    entry_id: str
    version: int
    title: str
    node_id: str | None = None
    brand_id: str | None = None
    parts: GuideParts
    taken: int
    left_out: int


class SubjectGuides(_Out):
    guides: list[SubjectGuide]
    parts: dict[str, str]
    may_change: LibraryMayFeed


def build_library_router(svc: Any) -> APIRouter:
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.memory.feed_work import work_off

    r = APIRouter(tags=["knowledge-library"], responses=STANDARD_ERRORS)

    def lib() -> Library:
        return Library(svc.db, svc.settings, agents=lambda: svc.brain.registry.agents.keys())

    def begin(tasks: BackgroundTasks, level: str, out: dict[str, Any]) -> dict[str, Any]:
        """Without a separate worker the API does the job after its answer; otherwise the core worker takes it."""
        job = out.get("job")
        if job and not job.get("finished_at") and load_worker_config().dispatch != "queue":
            tasks.add_task(work_off, svc.db, svc.settings, level, out["entry"]["tenant_id"], job["job_id"],
                           egress=getattr(svc, "knowledge_egress", None))
        return out

    @r.get("/sandbox/v1/library/options", response_model=LibraryOptions)
    def library_options(authorization: Auth = None):
        from brain_nexus.sandbox.knowledge_collectors import egress_enabled

        svc.principal(authorization, client_ok=True)
        return {"reads_web_pages": egress_enabled(), "file_types": sorted(FILES), "largest_file": MAX_FILE, "largest_by_type": {k: v[2] for k, v in FILES.items()},
                "agents": [{"role_id": a.id, "name": a.name, "department": a.department} for a in svc.brain.registry.agents.values()]}

    def routes(level: str) -> None:
        base, side = BASES[level], "platform" if level == "shared" else "client"

        def add(path: str, fn: Any, method: str, model: Any, name: str, status: int = 200) -> None:
            call = fn
            if level == "shared":  # the same function without the client in its address
                call = update_wrapper(partial(fn, tenant_id=None), fn)  # what reads the routes finds this file
                sig = inspect.signature(fn, eval_str=True)
                call.__signature__ = sig.replace(parameters=[p for n, p in sig.parameters.items() if n != "tenant_id"])  # type: ignore[attr-defined]
            r.add_api_route(base + path, call, methods=[method], response_model=model, status_code=status, name=f"{side}_library_{name}",
                            operation_id=f"{side}_library_{name}")

        def list_entries(tenant_id: str, authorization: Auth = None, q: Annotated[str, Query(max_length=400)] = "",
                         state: Literal["in_use", "expired", "not_yet_valid", "archived", "deleted", "not_ready", "to_approve", "failed"] | None = None,
                         kind: Kind | None = None, node_id: Annotated[str | None, Query(pattern=UUID_RE)] = None,
                         brand_id: Annotated[str | None, Query(max_length=128)] = None, agent: Annotated[str | None, Query(max_length=32)] = None,
                         tag: Annotated[str | None, Query(max_length=60)] = None, trust: Trust | None = None,
                         review: Literal["unreviewed", "approved", "rejected"] | None = None,
                         purpose: Literal["facts", "guide", "competitors"] | None = None,
                         changed_from: Annotated[str | None, Query(max_length=40)] = None, changed_until: Annotated[str | None, Query(max_length=40)] = None,
                         limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0, le=100_000)] = 0):
            return guarded(lib().entries, svc.principal(authorization, client_ok=True), level, tenant_id, q=q, state=state, kind=kind,
                           node_id=node_id, brand_id=brand_id, agent=agent, tag=tag, trust=trust, review=review, purpose=purpose,
                           changed_from=changed_from, changed_until=changed_until, limit=limit, offset=offset)

        def ai_use_overview(tenant_id: str, authorization: Auth = None, state: Literal["unknown", "allowed", "refused"] = "unknown"):
            return guarded(ai_use.overview, svc.db, svc.principal(authorization, client_ok=True), level, tenant_id, state=state)

        def ai_use_decide(tenant_id: str, body: AiUseDecisionIn, authorization: Auth = None):
            return guarded(ai_use.decide, svc.db, svc.settings, svc.principal(authorization), level, tenant_id,
                           [i.model_dump() for i in body.items], body.answer, body.note)

        def list_guides(tenant_id: str, authorization: Auth = None):
            return guarded(subject_guides.guides, lib(), svc.principal(authorization, client_ok=True), level, tenant_id)

        def save_guide(tenant_id: str, body: GuideIn, tasks: BackgroundTasks, authorization: Auth = None, idempotency_key: Auth = None):
            return begin(tasks, level, guarded(subject_guides.save, lib(), svc.principal(authorization), level, tenant_id, body.model_dump(),
                                               request_key=idem(idempotency_key)))

        def guide_proposal(tenant_id: str, entry_id: str, authorization: Auth = None):
            return guarded(subject_guides.from_entry, lib(), svc.principal(authorization), level, tenant_id, entry_id)

        def feed(tenant_id: str, body: LibraryFeedIn, tasks: BackgroundTasks, authorization: Auth = None,
                 idempotency_key: Auth = None):
            return begin(tasks, level, guarded(lib().feed, svc.principal(authorization), level, tenant_id, _content(body),
                                               request_key=idem(idempotency_key)))

        def jobs(tenant_id: str, authorization: Auth = None, batch_id: Annotated[str | None, Query(pattern=UUID_RE)] = None,
                 open_only: bool = False, limit: Annotated[int, Query(ge=1, le=200)] = 50):
            return guarded(lib().jobs, svc.principal(authorization, client_ok=True), level, tenant_id, batch_id=batch_id, open_only=open_only,
                           limit=limit)

        def retry(tenant_id: str, job_id: str, tasks: BackgroundTasks, authorization: Auth = None):
            return begin(tasks, level, guarded(lib().retry, svc.principal(authorization), level, tenant_id, job_id))

        def stop(tenant_id: str, job_id: str, authorization: Auth = None):
            return guarded(lib().stop, svc.principal(authorization), level, tenant_id, job_id)

        def get_entry(tenant_id: str, entry_id: str, authorization: Auth = None, version: Annotated[int | None, Query(ge=1)] = None):
            return guarded(lib().entry, svc.principal(authorization, client_ok=True), level, tenant_id, entry_id, version=version)

        def edit(tenant_id: str, entry_id: str, body: LibraryDetails, tasks: BackgroundTasks, authorization: Auth = None):
            out = guarded(lib().edit, svc.principal(authorization), level, tenant_id, entry_id, body.model_dump(exclude_unset=True))
            begin(tasks, level, {"entry": out, "job": out.get("last_job")})
            return out

        def new_version(tenant_id: str, entry_id: str, body: LibraryVersionIn, tasks: BackgroundTasks, authorization: Auth = None,
                        idempotency_key: Auth = None):
            return begin(tasks, level, guarded(lib().new_version, svc.principal(authorization), level, tenant_id, entry_id, _content(body),
                                               request_key=idem(idempotency_key)))

        def use_version(tenant_id: str, entry_id: str, version: int, body: LibraryReasonIn, authorization: Auth = None):
            return guarded(lib().use_version, svc.principal(authorization), level, tenant_id, entry_id, version, body.reason)

        def review(tenant_id: str, entry_id: str, version: int, body: LibraryDecisionIn, authorization: Auth = None):
            return guarded(lib().review, svc.principal(authorization), level, tenant_id, entry_id, version, body.decision, body.note)

        def original(tenant_id: str, entry_id: str, version: int, authorization: Auth = None):
            data, media, name = guarded(lib().original, svc.principal(authorization, client_ok=True), level, tenant_id, entry_id, version)
            safe = "".join(c if c.isascii() and (c.isalnum() or c in "._- ") else "_" for c in name)
            return Response(data, media_type=media if media.startswith("image/") else "application/octet-stream", headers={
                "Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

        def again(tenant_id: str, entry_id: str, tasks: BackgroundTasks, authorization: Auth = None):
            return begin(tasks, level, guarded(lib().again, svc.principal(authorization), level, tenant_id, entry_id))

        def archive(tenant_id: str, entry_id: str, body: LibraryReasonIn, authorization: Auth = None):
            return guarded(lib().archive, svc.principal(authorization), level, tenant_id, entry_id, body.reason)

        def bring_back(tenant_id: str, entry_id: str, authorization: Auth = None):
            return guarded(lib().bring_back, svc.principal(authorization), level, tenant_id, entry_id)

        def consequence(tenant_id: str, entry_id: str, authorization: Auth = None):
            return guarded(lib().consequence, svc.principal(authorization), level, tenant_id, entry_id)

        def delete(tenant_id: str, entry_id: str, body: LibraryReasonIn, authorization: Auth = None):
            return guarded(lib().delete, svc.principal(authorization), level, tenant_id, entry_id, body.reason)

        add("", list_entries, "GET", LibraryEntries, "list")
        add("", feed, "POST", LibraryFed, "feed", 202)
        add("/ai-use", ai_use_overview, "GET", AiUseOverview, "ai_use")
        add("/ai-use", ai_use_decide, "POST", AiUseDecision, "ai_use_decide")
        add("/guides", list_guides, "GET", SubjectGuides, "guides")
        add("/guides", save_guide, "POST", LibraryFed, "save_guide", 202)
        add("/jobs", jobs, "GET", LibraryJobs, "jobs")
        add("/jobs/{job_id}/retry", retry, "POST", LibraryFed, "retry", 202)
        add("/jobs/{job_id}/stop", stop, "POST", LibraryJob, "stop")
        add("/{entry_id}", get_entry, "GET", LibraryEntryDetail, "entry")
        add("/{entry_id}/guide-proposal", guide_proposal, "GET", GuideProposal, "guide_proposal")
        add("/{entry_id}", edit, "PUT", LibraryEntryDetail, "edit")
        add("/{entry_id}/versions", new_version, "POST", LibraryFed, "new_version", 202)
        add("/{entry_id}/versions/{version}/use", use_version, "POST", LibraryEntryDetail, "use_version")
        add("/{entry_id}/versions/{version}/review", review, "POST", LibraryEntryDetail, "review")
        add("/{entry_id}/versions/{version}/original", original, "GET", None, "original")
        add("/{entry_id}/again", again, "POST", LibraryFed, "again", 202)
        add("/{entry_id}/archive", archive, "POST", LibraryEntryDetail, "archive")
        add("/{entry_id}/bring-back", bring_back, "POST", LibraryEntryDetail, "bring_back")
        add("/{entry_id}/consequence", consequence, "GET", LibraryConsequence, "consequence")
        add("/{entry_id}/delete", delete, "POST", LibraryDeleted, "delete")

    routes("shared")
    routes("client")
    return r


__all__ = ["build_library_router"]
