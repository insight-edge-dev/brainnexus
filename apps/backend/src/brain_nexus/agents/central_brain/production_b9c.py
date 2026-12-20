"""Central Brain content-production runs (Batch 9 lane 3; sandbox, pre-T00).

A production run is the Central Brain coordinating one complete piece of content, end to end, as a first-class
backend capability. It chains EXISTING workflows, services and contracts (nothing here re-implements a gate):

  1 research (W02/W03)            2 opportunity discovery       3 topic selection          4 content strategy
  5 agent delegation (registry plan + generation run)           6 script / copy generation 7 brand memory retrieval
  8 claim extraction              9 evidence matching (claims_b8b)                     10 compliance assistance
 11 creative direction           12 image generation (gateway image task)             13 voiceover (gateway speech)
 14 video composition / rendering (existing local renderers)                            15 content evaluation
 16 independent approval (never decided here)                17 scheduling preparation (W14, NOT_PUBLISHED)
 18 performance analysis (W16, recorded evidence only)       19 optimization proposal (W18; HELD on synthetic)

Pipelines: ``whatsapp`` (W06), ``shorts`` (W09), ``longform`` (W08), ``static`` (W10), ``carousel`` (W10 carousel).

Each stage records ``status`` (PASS / HELD / BLOCKED / FAILED / WAITING / NOT_APPLICABLE / PENDING), a reason,
evidence, artifacts, rendered media references and its **provenance**: ``deterministic`` | ``mock`` (synthetic, never
AI output) | ``real`` (provider + model + provider request ref; only when every real gate passed).

Waiting points: stage 16 waits for an INDEPENDENT approver to decide the generated asset through the existing
``/sandbox/v1/approvals`` endpoint (the coordinator never approves; self-approval stays refused there); stage 18 waits
for recorded first-party observations (``advance`` with ``observations``) and then for the W16 report's independent
decision. ``advance`` resumes from the first unfinished stage. The run's durable record is a row of the Central Brain
execution projection (``brain_executions``: forced RLS, append-only events, HMAC-chained audit); every downstream
workflow keeps its own Temporal-backed execution. Nothing here publishes, spends real money or approves anything.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ExecutionStatus
from brain_nexus.agents.central_brain.production_b9c_ai import StageAI
from brain_nexus.agents.central_brain.production_b9c_dispatch import AsgiClient, CallerApi
from brain_nexus.scenarios.api import ApiError, Identity
from brain_nexus.scenarios.records import StageRecord, StageStatus
from brain_nexus.scenarios.runner import SCENARIOS, ScenarioRunner, ScenarioSpec, _Held

KIND = "production_run_b9c"
VERSION = "b9c-1"
STAGES: tuple[tuple[int, str, str], ...] = (
    (1, "research", "Research (W02/W03)"),
    (2, "opportunity_discovery", "Opportunity discovery"),
    (3, "topic_selection", "Topic selection"),
    (4, "content_strategy", "Content strategy"),
    (5, "agent_delegation", "Agent delegation (registry plan)"),
    (6, "script_generation", "Script / copy generation"),
    (7, "brand_memory", "Brand memory retrieval"),
    (8, "claim_extraction", "Claim extraction"),
    (9, "evidence_matching", "Evidence matching"),
    (10, "compliance", "Compliance assistance"),
    (11, "creative_direction", "Creative direction"),
    (12, "image_generation", "Image generation"),
    (13, "voiceover", "Voiceover generation"),
    (14, "video_composition", "Video composition / media rendering"),
    (15, "evaluation", "Content evaluation"),
    (16, "approval", "Independent approval"),
    (17, "scheduling", "Scheduling preparation (W14)"),
    (18, "performance", "Performance analysis (W16)"),
    (19, "optimization", "Optimization proposal (W18)"),
)
StageState = Literal["PENDING", "PASS", "HELD", "BLOCKED", "FAILED", "WAITING", "NOT_APPLICABLE"]
FINAL = frozenset({"PASS", "HELD", "BLOCKED", "FAILED", "NOT_APPLICABLE"})
Pipeline = Literal["whatsapp", "shorts", "longform", "static", "carousel"]
RunStatus = Literal["RUNNING", "AWAITING_APPROVAL", "AWAITING_EVIDENCE", "AWAITING_REVIEW", "COMPLETED",
                    "COMPLETED_WITH_HOLDS", "REJECTED", "FAILED"]
DETERMINISTIC = {"kind": "deterministic", "synthetic": True, "ai_generated": False}


def runs_dir() -> Path:
    """Artifacts of production runs: ``BN_PRODUCTION_RUNS_DIR`` (never the repository)."""
    return Path(os.environ.get("BN_PRODUCTION_RUNS_DIR") or Path(tempfile.gettempdir()) / "brain_nexus_production")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---- API models ------------------------------------------------------------------------------------------------
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Observation(_In):
    """A recorded first-party observation (W16 contract fields). ``synthetic`` must be stated honestly."""

    observation_id: str = Field(min_length=1, max_length=128)
    platform: str = Field(min_length=1, max_length=32)
    metric: str = Field(min_length=1, max_length=64)
    value: float
    unit: str = Field(default="count", max_length=32)
    measure_class: str = Field(default="native", max_length=32)
    window_start_at: str
    window_end_at: str
    observed_at: str
    source: str = Field(min_length=1, max_length=64)
    evidence_ref: str = Field(min_length=1, max_length=300)
    synthetic: bool
    missing_reason: str | None = None


class ProductionRunCreate(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    property_id: str | None = Field(default=None, max_length=128)
    pipeline: Pipeline
    topic: str = Field(default="Risk management basics for forex beginners", min_length=3, max_length=200)
    planned_date: date | None = None
    slot_local: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    ai_mode: Literal["deterministic", "mock", "real"] = "mock"
    max_microcredits: int | None = Field(default=None, ge=1)


class ProductionAdvance(_In):
    observations: list[Observation] = Field(default_factory=list, max_length=50)


class StageOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    key: str
    name: str
    status: StageState
    reason: str
    provenance: dict[str, Any]
    evidence: dict[str, Any]
    artifacts: list[str]
    media: list[dict[str, Any]]
    started_at: str | None
    finished_at: str | None


class ProductionRunOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    status: str                     # the execution-projection status (RUNNING / PREPARED / HELD / FAILED)
    run_status: RunStatus
    pipeline: Pipeline
    workflow_id: str
    brand_id: str
    property_id: str | None
    topic: str
    channel_id: str
    requested_by: str
    waiting_for: dict[str, Any] | None
    ai: dict[str, Any]
    stages: list[StageOut]
    invariants: dict[str, Any]
    version: str
    created_at: str
    updated_at: str
    published: Literal[False] = False
    real_spend_authorized: Literal[False] = False
    synthetic: Literal[True] = True


class ProductionRunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    run_status: RunStatus
    pipeline: Pipeline
    brand_id: str
    topic: str
    counts: dict[str, int]
    created_at: str
    synthetic: Literal[True] = True


class ProductionRunList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ProductionRunSummary]
    synthetic: Literal[True] = True


class StageDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    key: str
    name: str


class ProductionStageModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stages: list[StageDef]
    pipelines: dict[str, dict[str, Any]]
    statuses: list[str]
    provenance_kinds: list[str]
    synthetic: Literal[True] = True


def stage_model() -> dict[str, Any]:
    return {"stages": [{"index": i, "key": k, "name": n} for i, k, n in STAGES],
            "pipelines": {k: {"title": s.title, "workflow_id": s.workflow_id, "platform": s.platform,
                              "channel_no": s.channel_no, "format": s.fmt} for k, s in SCENARIOS.items()},
            "statuses": ["PENDING", "PASS", "HELD", "BLOCKED", "FAILED", "WAITING", "NOT_APPLICABLE"],
            "provenance_kinds": ["deterministic", "mock", "real"], "synthetic": True}


class ProductionError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---- stage plumbing --------------------------------------------------------------------------------------------
@dataclass
class _Stage:
    index: int
    key: str
    name: str
    status: str = "PENDING"
    reason: str = ""
    provenance: dict[str, Any] = field(default_factory=lambda: dict(DETERMINISTIC))
    evidence: dict[str, Any] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)
    media: list[dict[str, Any]] = field(default_factory=list)
    started_at: str | None = None
    finished_at: str | None = None


class _Waiting(Exception):
    def __init__(self, reason: str, waiting_for: dict[str, Any]):
        super().__init__(reason)
        self.reason, self.waiting_for = reason, waiting_for


class _NotApplicable(Exception):
    pass


def _trim(v: Any, depth: int = 0) -> Any:
    """Bounded evidence for the run record (full artifacts are files)."""
    if depth > 6:
        return "…"
    if isinstance(v, dict):
        return {k: _trim(x, depth + 1) for k, x in list(v.items())[:60]}
    if isinstance(v, (list, tuple)):
        return [_trim(x, depth + 1) for x in list(v)[:40]]
    if isinstance(v, str) and len(v) > 2000:
        return v[:2000] + "…"
    return v


# Persisted cross-stage state (ids only; everything else is re-read through the API).
_STATE_KEYS = ("channel", "tenant_id", "entry", "run", "approval_id", "payload_sha256", "w16", "schedule",
               "knowledge", "spend_baseline", "title", "storyboard_ready")


class ProductionCoordinator:
    """One coordinator per request. ``app`` is the ASGI application; ``forward`` the caller's credential headers."""

    def __init__(self, svc: Any, app: Any, forward: dict[str, str], *,
                 ai_factory: Callable[..., StageAI] | None = None):
        self.svc, self.app, self.forward = svc, app, forward
        self.ai_factory = ai_factory or StageAI

    # ---- persistence ----------------------------------------------------------------------------------------------
    @property
    def store(self) -> Any:
        return self.svc.brain.store

    def _row(self, p: Any, run_id: str) -> dict[str, Any]:
        row = self.store.get(p.scope.tenant_id, p.scope.brand_id, run_id)
        if row is None or (row.get("objective") or {}).get("kind") != KIND:
            raise ProductionError(404, "NOT_FOUND", "production run not found in this scope")
        return row

    def _save(self, row: dict[str, Any], result: dict[str, Any]) -> None:
        with self.svc.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
            conn.execute(text("UPDATE brain_executions SET result=CAST(:r AS jsonb), updated_at=now()"
                              " WHERE execution_id=:e AND status='RUNNING'"),
                         {"r": json.dumps(result, default=str), "e": row["execution_id"]})

    def _event(self, row: dict[str, Any], s: _Stage) -> None:
        self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "step",
                          {"production_stage": s.key, "status": s.status, "reason": s.reason[:300],
                           "provenance": s.provenance.get("kind")}, step_id=f"S{s.index}",
                          audit_type="brain.production.stage")

    # ---- views ----------------------------------------------------------------------------------------------------
    @staticmethod
    def view(row: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.core.contracts import format_utc

        obj, res = row["objective"], row.get("result") or {}
        stages = res.get("stages") or [dataclasses.asdict(_Stage(i, k, n)) for i, k, n in STAGES]
        return {"run_id": str(row["execution_id"]), "status": row["status"],
                "run_status": res.get("run_status", "RUNNING"), "pipeline": obj["pipeline"],
                "workflow_id": SCENARIOS[obj["pipeline"]].workflow_id, "brand_id": row["brand_id"],
                "property_id": row["property_id"], "topic": obj["topic"],
                "channel_id": (res.get("state") or {}).get("channel") or "",
                "requested_by": row["actor_id"], "waiting_for": res.get("waiting_for"), "ai": res.get("ai") or {},
                "stages": stages, "invariants": res.get("invariants") or {}, "version": VERSION,
                "created_at": format_utc(row["created_at"]), "updated_at": format_utc(row["updated_at"]),
                "published": False, "real_spend_authorized": False, "synthetic": True}

    @staticmethod
    def summary(row: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.core.contracts import format_utc

        res = row.get("result") or {}
        counts: dict[str, int] = {}
        for s in res.get("stages") or []:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        return {"run_id": str(row["execution_id"]), "run_status": res.get("run_status", "RUNNING"),
                "pipeline": row["objective"]["pipeline"], "brand_id": row["brand_id"],
                "topic": row["objective"]["topic"], "counts": counts, "created_at": format_utc(row["created_at"]),
                "synthetic": True}

    def list(self, p: Any, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.store.list(p.scope.tenant_id, p.scope.brand_id, limit=500)
        return [self.summary(r) for r in rows if (r.get("objective") or {}).get("kind") == KIND][:limit]

    def get(self, p: Any, run_id: str) -> dict[str, Any]:
        return self.view(self._row(p, run_id))

    # ---- start / advance -------------------------------------------------------------------------------------------
    def start(self, p: Any, body: ProductionRunCreate, idem: str, correlation_id: str) -> tuple[bool, dict[str, Any]]:
        from brain_nexus.agents.central_brain.store import IdempotencyConflict

        if p.scope.brand_id is not None and p.scope.brand_id != body.brand_id:
            raise ProductionError(403, "SCOPE_DENIED", "brand outside the caller's scope")
        if p.scope.property_id is not None and body.property_id not in (None, p.scope.property_id):
            raise ProductionError(403, "SCOPE_DENIED", "property outside the caller's scope")
        objective = {"kind": KIND, "version": VERSION, **body.model_dump(mode="json")}
        sha = hashlib.sha256(json.dumps({"actor": p.actor_id, **objective}, sort_keys=True).encode()).hexdigest()
        try:
            row, created = self.store.create(
                tenant_id=p.scope.tenant_id, brand_id=body.brand_id, property_id=body.property_id,
                actor_id=p.actor_id, correlation_id=correlation_id, idempotency_key=f"production-b9c:{idem}",
                request_sha256=sha, objective=objective)
        except IdempotencyConflict as e:
            raise ProductionError(409, "IDEMPOTENCY_CONFLICT", str(e)) from e
        except Exception as e:  # noqa: BLE001 - RLS/scope refusal surfaces as a scope error
            raise ProductionError(403, "SCOPE_DENIED", f"brand not writable in this scope ({type(e).__name__})") from e
        if not created:
            return False, self.view(self.store.get(p.scope.tenant_id, body.brand_id, str(row["execution_id"])) or row)
        eid = str(row["execution_id"])
        self.store.transition(p.scope.tenant_id, body.brand_id, eid, ExecutionStatus.PLANNED,
                              reason=f"production run planned: {len(STAGES)} stages, pipeline {body.pipeline}")
        row = self.store.transition(p.scope.tenant_id, body.brand_id, eid, ExecutionStatus.RUNNING,
                                    reason="production run started")
        row = self._execute(p, row, body.model_dump(mode="json"), None)
        return True, self.view(row)

    def advance(self, p: Any, run_id: str, body: ProductionAdvance) -> dict[str, Any]:
        row = self._row(p, run_id)
        if row["actor_id"] != p.actor_id:
            raise ProductionError(403, "NOT_RUN_REQUESTER", "only the requester of a production run can advance it")
        if row["status"] != "RUNNING":
            raise ProductionError(409, "RUN_FINISHED", f"the run is {row['status']}; nothing to advance")
        row = self._execute(p, row, row["objective"], body)
        return self.view(row)

    # ---- the stage loop --------------------------------------------------------------------------------------------
    def _execute(self, p: Any, row: dict[str, Any], req: dict[str, Any], adv: ProductionAdvance | None
                 ) -> dict[str, Any]:
        lock = self.svc.state.key_lock(row["tenant_id"], "production_run", str(row["execution_id"]))
        if not lock.acquire(blocking=False):
            raise ProductionError(409, "RUN_BUSY", "this production run is being advanced by another request")
        try:
            return self._execute_locked(p, row, req, adv)
        finally:
            lock.release()

    def _execute_locked(self, p: Any, row: dict[str, Any], req: dict[str, Any],
                        adv: ProductionAdvance | None) -> dict[str, Any]:
        res = dict(row.get("result") or {})
        stages = [_Stage(**s) for s in res.get("stages") or []] or [_Stage(i, k, n) for i, k, n in STAGES]
        spec = SCENARIOS[req["pipeline"]]
        if req.get("slot_local"):
            spec = dataclasses.replace(spec, slot=req["slot_local"])
        rid = str(row["execution_id"])
        out_dir = runs_dir() / rid
        api = CallerApi(AsgiClient(self.app), self.forward, run_id=rid)
        who = Identity("caller", "<forwarded>")
        planned = date.fromisoformat(req["planned_date"]) if req.get("planned_date") else None
        runner = ScenarioRunner(api, author=who, approver=who, brand_id=row["brand_id"],
                                property_id=row["property_id"], out_dir=out_dir, planned_date=planned,
                                topic=req["topic"], run_tag=rid[:8])
        runner._actors = {"author": row["actor_id"], "approver": "(independent approver: not this run)"}
        st: dict[str, Any] = {"spec": spec, "dir": out_dir / spec.key, **(res.get("state") or {})}
        (st["dir"] / "artifacts").mkdir(parents=True, exist_ok=True)
        st.setdefault("channel", f"{row['brand_id']}-{spec.platform}-{spec.channel_no}")
        if "spend_baseline" not in st:
            st["spend_baseline"] = runner._real_spend_totals()
        if st.get("run") and "full" not in st:
            code, full = api.get(f"/sandbox/v1/brain/executions/{st['run']['execution_id']}", who)
            if code == 200:
                st["full"] = full
        ai = self.ai_factory(self.svc.brain.gateway, p, _scope(p, row), run_id=rid, mode=req.get("ai_mode", "mock"),
                             max_microcredits=req.get("max_microcredits"),
                             registry=getattr(self.svc.brain, "registry", None))
        ctx = _Ctx(self, p, api, who, runner, spec, st, ai, adv, req)
        waiting: dict[str, Any] | None = None
        for s in stages:
            if s.status in FINAL:
                continue
            s.started_at = s.started_at or _now()
            fn = getattr(ctx, f"s_{s.key}")
            missing = [n for n in getattr(fn, "needs", ()) if not st.get(n)]
            if missing:
                s.status, s.reason = "BLOCKED", f"needs {', '.join(missing)} from an earlier stage"
                s.provenance = dict(DETERMINISTIC)
            else:
                rec = StageRecord(index=s.index, name=s.name)
                prov: dict[str, Any] = {}
                try:
                    prov = fn(rec) or {}
                    s.status, s.reason = "PASS", rec.reason
                except _Waiting as w:
                    s.status, s.reason, waiting = "WAITING", w.reason, {"stage": s.key, **w.waiting_for}
                except _NotApplicable as n:
                    s.status, s.reason = "NOT_APPLICABLE", str(n)
                except _Held as h:
                    s.status, s.reason = "HELD", h.reason
                    rec.evidence.update(h.evidence)
                except ApiError as e:
                    s.status, s.reason = "FAILED", str(e)
                except Exception as e:  # noqa: BLE001 - a defect in one stage is recorded, never hidden
                    s.status, s.reason = "FAILED", f"STAGE_ERROR {type(e).__name__}: {str(e)[:300]}"
                prov = prov or rec.evidence.pop("_provenance", None) or {}
                s.provenance = {**DETERMINISTIC, **prov}
                s.evidence = _trim({k: v for k, v in rec.evidence.items() if k != "_provenance"})
                s.artifacts = list(dict.fromkeys(rec.artifacts))
                s.media = st.pop("_media", [])
            if s.status != "WAITING":
                s.finished_at = _now()
            self._event(row, s)
            res.update(self._result(stages, st, ai, waiting, ctx))
            self._save(row, res)
            if s.status == "WAITING":
                break
        final = waiting is None
        res.update(self._result(stages, st, ai, waiting, ctx, final=final))
        if not final:
            self._save(row, res)
            return self.store.get(row["tenant_id"], row["brand_id"], str(row["execution_id"])) or row
        sts = {s.status for s in stages}
        target = ExecutionStatus.FAILED if "FAILED" in sts else (
            ExecutionStatus.PREPARED if stages[16].status == "PASS" else ExecutionStatus.HELD)
        self.store.transition(row["tenant_id"], row["brand_id"], str(row["execution_id"]), target,
                              reason=f"production run {res['run_status']}", fields={"result": res})
        return self.store.get(row["tenant_id"], row["brand_id"], str(row["execution_id"])) or row

    def _result(self, stages: list[_Stage], st: dict[str, Any], ai: StageAI, waiting: dict[str, Any] | None,
                ctx: "_Ctx", *, final: bool = False) -> dict[str, Any]:
        sts = [s.status for s in stages]
        if waiting is not None:
            run_status = {"approval": "AWAITING_APPROVAL", "performance": waiting.get("run_status",
                                                                                     "AWAITING_EVIDENCE")}.get(
                waiting["stage"], "RUNNING")
        elif not final:
            run_status = "RUNNING"
        elif "FAILED" in sts:
            run_status = "FAILED"
        elif stages[15].status == "HELD" and stages[15].evidence.get("decision") not in (None, "PENDING", "GO"):
            run_status = "REJECTED"
        elif all(x in ("PASS", "NOT_APPLICABLE") for x in sts):
            run_status = "COMPLETED"
        else:
            run_status = "COMPLETED_WITH_HOLDS"
        state = {k: st[k] for k in _STATE_KEYS if k in st}
        out = {"kind": KIND, "version": VERSION, "run_status": run_status, "waiting_for": waiting,
               "stages": [dataclasses.asdict(s) for s in stages], "state": state, "ai": ai.summary(),
               "synthetic": True}
        if final:
            out["invariants"] = ctx.invariants()
        return out


def _scope(p: Any, row: dict[str, Any]) -> Any:
    from brain_nexus.core.contracts import Scope

    return Scope(tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"])


def _knowledge(svc: Any, p: Any, brand: str) -> list[dict[str, str]]:
    """Approved brand knowledge (trusted, code-supplied) for the intelligence tasks."""
    try:
        rows = svc.brain.memory.knowledge(p, brand, ("knowledge",))
    except Exception:  # noqa: BLE001 - no knowledge => tasks report insufficient evidence
        return []
    out = []
    for r in rows[:8]:
        content = str(r.get("content") or "").strip()
        if content:
            out.append({"item_id": str(r.get("item_id")), "text": content[:600],
                        "source_ref": str(r.get("source_ref") or "")[:500]})
    return out


def _hold_on_unavailable(code: int, body: Any) -> None:
    """A media service that is not configured (e.g. no local media store) is an honest hold, not a defect."""
    if code == 503 and isinstance(body, dict):
        raise _Held(f"{body.get('error_code') or 'UNAVAILABLE'}: {body.get('message') or 'service unavailable'}")


def _needs(*names: str) -> Callable[[Callable], Callable]:
    def deco(fn: Callable) -> Callable:
        fn.needs = names  # type: ignore[attr-defined]
        return fn
    return deco


class _Ctx:
    """The nineteen stages. Each returns its provenance (or None for deterministic) and fills ``rec``."""

    def __init__(self, co: ProductionCoordinator, p: Any, api: CallerApi, who: Identity, runner: ScenarioRunner,
                 spec: ScenarioSpec, st: dict[str, Any], ai: StageAI, adv: ProductionAdvance | None,
                 req: dict[str, Any]):
        self.co, self.p, self.api, self.who, self.runner, self.spec, self.st = co, p, api, who, runner, spec, st
        self.ai, self.adv, self.req = ai, adv, req

    # helpers
    def _payload(self) -> str:
        return str(((self.st.get("full") or {}).get("result") or {}).get("payload") or "")

    def _kn_full(self) -> list[dict[str, str]]:
        if "knowledge" not in self.st:
            self.st["knowledge"] = _knowledge(self.co.svc, self.p, self.runner.brand_id)
        return self.st["knowledge"]

    def _kn(self) -> list[dict[str, str]]:
        """Knowledge points for the intelligence tasks (id + text only)."""
        return [{"item_id": k["item_id"], "text": k["text"]} for k in self._kn_full()]

    def _task(self, rec: StageRecord, key: str, inp: dict[str, Any], name: str) -> tuple[dict[str, Any], dict]:
        out, prov = self.ai.run(key, inp)
        self.runner._art(self.st, rec, f"{name}.json", {"output": out, "provenance": prov})
        rec.evidence["output"] = out
        return out, prov

    def _steps(self) -> dict[str, dict[str, Any]]:
        return {s["capability_id"]: s for s in (self.st.get("full") or {}).get("steps", [])}

    # 1 ------------------------------------------------------------------------------------------------------------
    def s_research(self, rec: StageRecord) -> dict[str, Any]:
        sel = StageRecord(index=0, name="selection")
        self.runner._s1_select(self.spec, self.st, sel)
        try:
            self.runner._s2_research(self.spec, self.st, rec)
        except _Held as h:
            if not h.reason.startswith("NO_RETRIEVAL_HITS"):
                raise
            rec.reason = "W02/W03 ran; brand memory search returned no hit (see stage 7)"
        self.st["memory_search"] = rec.evidence.pop("memory_search", None)
        rec.evidence["selection"] = sel.evidence
        rec.reason = rec.reason.split("; memory search")[0] + " (synthetic fixture research records, labelled)"
        return {**DETERMINISTIC, "inputs": "synthetic_fixture (W02/W03 through the source connector gateway)"}

    # 2 ------------------------------------------------------------------------------------------------------------
    def s_opportunity_discovery(self, rec: StageRecord) -> dict[str, Any]:
        sig = [{"item_id": "w03", "text": f"interest in '{self.req['topic']}' rose (synthetic W03 fixture signal)"}]
        out, prov = self._task(rec, "opportunity_discovery", {"focus": self.req["topic"], "signals": sig,
                                                              "knowledge": self._kn(), "max_items": 5},
                               "opportunities")
        rec.reason = f"{len(out['opportunities'])} opportunity(ies), {prov['kind']} output (advisory)"
        return prov

    # 3 ------------------------------------------------------------------------------------------------------------
    def s_topic_selection(self, rec: StageRecord) -> dict[str, Any]:
        out, prov = self._task(rec, "topic_selection", {"theme": self.req["topic"], "platform": self.spec.platform,
                                                        "max_items": 3, "knowledge": self._kn()}, "topics")
        rec.evidence["selected_topic"] = self.req["topic"]
        rec.evidence["selection_rule"] = ("deterministic: the requested calendar topic is used; model ideas are "
                                          "advisory alternatives (topic policy is enforced by the calendar)")
        rec.reason = f"selected '{self.req['topic']}' (deterministic); {len(out['ideas'])} advisory idea(s)"
        return prov

    # 4 ------------------------------------------------------------------------------------------------------------
    def s_content_strategy(self, rec: StageRecord) -> dict[str, Any]:
        out, prov = self._task(rec, "content_strategy", {"objective": f"educate beginners: {self.req['topic']}",
                                                         "knowledge": self._kn()}, "strategy")
        rec.reason = f"{len(out['pillars'])} pillar(s); human decision required (advisory)"
        return prov

    def _free_calendar_slot(self, rec: StageRecord) -> None:
        """Batch 9 integration: a long-lived sandbox already holds earlier runs' entries. A topic may be active only
        once per channel (calendar policy), so a planned topic holds the run with guidance (topics go into the copy
        verbatim and are never altered here; nothing is cancelled). Without a requested date, the first free date
        for the slot is used (the runner's negative check also probes date + 1, refused before insert)."""
        from brain_nexus.publishing.calendar import topic_key

        rows = self.api.all_items("/sandbox/v1/calendar/entries", self.who,
                                  {"channel_id": self.st["channel"], "brand_id": self.runner.brand_id,
                                   "include_inactive": "false"})
        topic = self.runner._topic(self.spec)
        if topic_key(topic) in {r.get("topic_key") for r in rows}:
            raise _Held(f"TOPIC_ALREADY_PLANNED: '{topic}' already has an active entry on {self.st['channel']}; "
                        "start a run with another topic (nothing was cancelled or changed)",
                        {"channel_id": self.st["channel"], "topic": topic})
        if not self.req.get("planned_date"):
            slots = {(r.get("planned_date"), r.get("slot_local")) for r in rows}
            d = self.runner.planned_date
            while (d.isoformat(), self.spec.slot) in slots:
                d += timedelta(days=2)
            self.runner.planned_date = d

    # 5 ------------------------------------------------------------------------------------------------------------
    def s_agent_delegation(self, rec: StageRecord) -> dict[str, Any]:
        self._free_calendar_slot(rec)
        self.runner._s3_plan(self.spec, self.st, rec)
        rec.evidence["planned_date"] = self.runner.planned_date.isoformat()
        full = self.st["full"]
        self.st["entry"] = {"entry_id": self.st["entry"]["entry_id"]}
        self.st["run"] = {"execution_id": full["execution_id"]}
        self.st["approval_id"] = full.get("approval_id")
        self.st["payload_sha256"] = (full.get("result") or {}).get("payload_sha256")
        spend = (full.get("plan") or {}).get("spend") or {}
        return {**DETERMINISTIC, "planner": "deterministic registry plan (pinned registry)",
                "execution_id": full["execution_id"], "generation_provider": spend.get("provider")}

    # 6 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_script_generation(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s4_content(self.spec, self.st, rec)
        res = self.st["full"]["result"]
        self.st["title"] = res.get("title")
        prov = (self.st["full"]["plan"].get("spend") or {}).get("provider")
        kind = "mock" if prov == "mock" else ("deterministic" if not prov else "real")
        return {"kind": kind, "provider_id": prov or "none", "model_id": "mock" if kind == "mock" else None,
                "synthetic": kind != "real", "ai_generated": False if kind != "real" else None,
                "note": "the Central Brain run's draft steps (mock provider: synthetic, not AI output)"
                if kind == "mock" else "see the run's step records"}

    # 7 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_brand_memory(self, rec: StageRecord) -> dict[str, Any]:
        from brain_nexus.scenarios import retrieval_adapter

        mem = self.st.get("memory_search") or {}
        rec.evidence = {"memory_search": mem, "plan_retrieval": retrieval_adapter.plan_evidence(self.st["full"]),
                        "approved_knowledge_items": len(self._kn())}
        self.runner._art(self.st, rec, "memory.json", rec.evidence)
        if not mem.get("hits"):
            raise _Held("NO_RETRIEVAL_HITS: brand memory search returned nothing for the topic", rec.evidence)
        rec.reason = (f"memory search {mem['hits']} hit(s) (synthetic local embeddings); "
                      f"{len(self._kn())} approved knowledge item(s) used as trusted context")
        return {**DETERMINISTIC, "embedder": mem.get("embedder_id"), "real_embeddings": mem.get("real_embeddings")}

    # 8 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_claim_extraction(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s5_claims(self.spec, self.st, rec)
        out, prov = self._task(rec, "claim_extraction", {"text": self._payload()[:20_000]}, "claims_model")
        if not out.get("all_unverified") or any(c.get("verification_status") != "UNVERIFIED"
                                                for c in out.get("claims", [])):
            raise ApiError("expectation failed: every extracted claim UNVERIFIED")
        rec.reason += f"; stage task: {len(out['claims'])} claim(s) ({prov['kind']}), all UNVERIFIED"
        return prov

    # 9 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_evidence_matching(self, rec: StageRecord) -> dict[str, Any]:
        reports = [(s["capability_id"], (s.get("output") or {}).get("claims_pipeline"))
                   for s in self.st["full"].get("steps", []) if (s.get("output") or {}).get("claims_pipeline")]
        origin = "run step"
        if reports:
            cap, rep = reports[-1]
        else:  # e.g. W10: no claims step is wired; run the same deterministic pipeline on the generated copy
            from brain_nexus.agents.central_brain.claims_b8b import run_claims_pipeline

            ev = [{"item_id": k["item_id"], "text": k["text"], "source_ref": k.get("source_ref", ""),
                   "origin": "human", "approval": "APPROVED", "store": "memory_items"} for k in self._kn_full()]
            cap, origin = "production-stage-9", "production stage (no claims step in this workflow)"
            rep = run_claims_pipeline(SimpleNamespace(binding=None, handle=None, step=None),
                                      {"text": self._payload()[:20_000] or "(empty)", "evidence": ev},
                                      role_id="A16", capability_id="C038").model_dump(mode="json")
        verdicts: dict[str, int] = {}
        for c in rep.get("claims", []):
            verdicts[c["verdict"]] = verdicts.get(c["verdict"], 0) + 1
        if any(c.get("independently_verified") for c in rep.get("claims", [])):
            raise ApiError("expectation failed: no claim independently verified by the pipeline")
        rec.evidence = {"capability_id": cap, "report_origin": origin, "mode": rep.get("mode"), "verdicts": verdicts,
                        "sources": len(rep.get("sources", [])), "summary": rep.get("summary"),
                        "requires_human_approval": rep.get("requires_human_approval"),
                        "model_can_verify": rep.get("model_can_verify"), "report_sha256": rep.get("report_sha256")}
        self.runner._art(self.st, rec, "evidence_matching.json", rep)
        rec.reason = (f"{sum(verdicts.values())} claim(s) mapped {verdicts} by deterministic code; SUPPORTED means "
                      "approved evidence found, never independently verified; human approval still required")
        kind = {"deterministic": "deterministic", "mock_assisted": "mock", "model_assisted": "real"}.get(
            rep.get("mode"), "deterministic")
        return {"kind": kind, "synthetic": bool(rep.get("synthetic", True)),
                "ai_generated": bool(rep.get("ai_generated")), "verdict_source": "deterministic",
                "report": f"{cap}.claims_pipeline"}

    # 10 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_compliance(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s6_compliance(self.spec, self.st, rec)
        out, prov = self._task(rec, "compliance", {"text": self._payload()[:20_000], "financial": True},
                               "compliance_assist")
        rec.evidence["advisory_flags"] = len(out.get("flags") or [])
        rec.evidence["decision_by"] = "deterministic content policy + the run's review step (advisory model output)"
        rec.reason += f"; advisory assist {prov['kind']} ({rec.evidence['advisory_flags']} flag(s))"
        return prov

    # 11 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_creative_direction(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s7_creative(self.spec, self.st, rec)
        medium = {"short_video": "video", "long_video": "video"}.get(self.spec.render_kind, "image")
        if self.spec.key == "carousel":
            medium = "carousel"
        out, prov = self._task(rec, "creative_direction", {"brief": f"{self.st.get('title') or self.req['topic']}",
                                                           "medium": medium, "knowledge": self._kn()}, "direction")
        self.st["direction"] = out
        self.st["storyboard_ready"] = bool(self._steps().get("C022", {}).get("output"))
        rec.reason += f"; creative direction {prov['kind']} ({medium})"
        return prov

    # 12 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_image_generation(self, rec: StageRecord) -> dict[str, Any]:
        video = self.spec.render_kind in ("short_video", "long_video")
        w, h = ((1280, 720) if self.spec.key == "longform" else (720, 1280)) if video else (1080, 1080)
        real = self.ai.requested_mode == "real"
        provider = "openai" if real else "mock"
        tone = ", ".join((self.st.get("direction") or {}).get("tone") or ["clear", "neutral"])
        brief = f"{(self.st.get('title') or self.req['topic'])[:160]}. Tone: {tone}. No text, no logos, no people."
        body = {"brand_id": self.runner.brand_id, "provider_id": provider, "submit": True,
                "image": {"task_id": f"prod-{self.runner.run_tag}-img", "brief": brief[:900], "width": w, "height": h,
                          "purpose": "thumbnail" if video else "feed_visual"}}
        code, r = self.api.post("/sandbox/v1/creative/image/generate", self.who, body)
        _hold_on_unavailable(code, r)
        r = self.api.ok(code, r, 200)
        rec.evidence = {k: r.get(k) for k in ("task_id", "decision", "reason", "error_kind", "asset_is_mock",
                                              "presented_as", "provider_generated_pixels", "spec_sha256")}
        self.runner._art(self.st, rec, "image_task.json", r)
        asset = r.get("asset") or {}
        if r.get("decision") != "ALLOW":
            raise _Held(f"IMAGE_GENERATION_REFUSED: {r.get('reason') or r.get('decision')} (real image generation "
                        "needs every real gate; the local SANDBOX render of stage 14 is used instead)",
                        {**rec.evidence, "_provenance": {**DETERMINISTIC, "provider_id": provider,
                                                         "fallback": "local SANDBOX layout render (stage 14)"}})
        mock = bool(r.get("asset_is_mock"))
        rec.reason = (f"image task {r.get('decision')} via the gateway; "
                      + ("mock reference only (synthetic, not AI output); local SANDBOX render used" if mock
                         else "provider asset reference recorded"))
        return {"kind": "mock" if mock else "real", "provider_id": asset.get("provider_id") or provider,
                "model_id": asset.get("model_id") or ("mock" if mock else None), "synthetic": mock,
                "ai_generated": not mock, "request_ref": asset.get("provider_request_ref") or asset.get("storage_ref")}

    # 13 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_voiceover(self, rec: StageRecord) -> dict[str, Any]:
        if self.spec.render_kind not in ("short_video", "long_video"):
            raise _NotApplicable(f"{self.spec.key}: no voiceover in this format")
        sb = self._steps().get("C022", {}).get("output")
        if not sb:
            raise _Held("NO_STORYBOARD: the run produced no storyboard (C022) for the voiceover script")
        real = self.ai.requested_mode == "real"
        body = {"brand_id": self.runner.brand_id, "task_id": f"prod-{self.runner.run_tag}-vo", "storyboard": sb,
                "workflow_id": self.spec.workflow_id, "provider_id": "openai" if real else "mock", "submit": True}
        code, r = self.api.post("/sandbox/v1/creative/voiceover/prepare", self.who, body)
        _hold_on_unavailable(code, r)
        r = self.api.ok(code, r, 200)
        tasks = list(r.get("provider_tasks") or [])
        rec.evidence = {"status": r.get("status"), "reason": r.get("reason"), "provider_tasks": tasks,
                        "assets": [{"role": a.get("role"), "mime_type": a.get("mime_type"),
                                    "asset_sha256": a.get("asset_sha256")} for a in r.get("assets") or []]}
        self.st["_media"] = [{"asset_sha256": a.get("asset_sha256"), "mime_type": a.get("mime_type"),
                              "role": a.get("role"), "synthetic": True, "publish": "BLOCKED"}
                             for a in r.get("assets") or [] if a.get("asset_sha256")]
        self.runner._art(self.st, rec, "voiceover.json", r)
        if r.get("status") not in ("RENDERED", "RENDERED_WITH_ISSUES"):
            raise _Held(f"VOICEOVER_{r.get('status')}: {r.get('reason')}", rec.evidence)
        decisions = {str(t.get("decision")) for t in tasks}
        real_ok = real and "ALLOW" in decisions and not any(t.get("synthetic", True) for t in tasks)
        rec.reason = (f"voiceover prepared ({r.get('status')}); speech task {', '.join(sorted(decisions)) or 'n/a'}; "
                      "local synthetic tone bed + timed script (not AI speech)" if not real_ok else
                      "voiceover prepared with a provider speech task")
        return {"kind": "real" if real_ok else ("mock" if "ALLOW" in decisions else "deterministic"),
                "provider_id": "openai" if real else "mock", "synthetic": not real_ok, "ai_generated": real_ok,
                "speech_tasks": tasks[:4]}

    # 14 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_video_composition(self, rec: StageRecord) -> dict[str, Any]:
        try:
            self.runner._s8_render(self.spec, self.st, rec)
        finally:
            self.st["_media"] = [{"asset_sha256": f.get("sha256") or f.get("asset_sha256"),
                                  "mime_type": f.get("mime_type"), "file": f.get("file"), "synthetic": True,
                                  "publish": b.get("publish")}
                                 for b in rec.evidence.get("bundles") or [] for f in b.get("files") or []]
        return {**DETERMINISTIC, "renderer": rec.evidence.get("renderer"),
                "note": "local Pillow/FFmpeg renders of synthetic SANDBOX layouts (not brand approved)"}

    # 15 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_evaluation(self, rec: StageRecord) -> dict[str, Any]:
        out, prov = self._task(rec, "evaluation", {"candidate": self._payload()[:20_000] or "(empty)",
                                                   "knowledge": self._kn()}, "evaluation")
        scores = {s["criterion"]: s["score"] for s in out.get("scores", [])}
        rec.evidence["scores"] = scores
        rec.reason = f"advisory scores {scores} ({prov['kind']}); never a gate or an approval"
        return prov

    def _all_items(self, path: str) -> list[dict[str, Any]]:
        return self.api.all_items(path, self.who)  # every page (Batch 9 integration)

    # 16 -----------------------------------------------------------------------------------------------------------
    @_needs("approval_id")
    def s_approval(self, rec: StageRecord) -> dict[str, Any]:
        aid = self.st["approval_id"]
        item = next((i for i in self._all_items("/sandbox/v1/approvals") if i["approval_id"] == aid), None)
        if item is None:
            raise ApiError("expectation failed: the run's approval is visible in scope")
        rec.evidence = {"approval_id": aid, "decision": item.get("decision"), "asset_hash": item.get("asset_hash"),
                        "approver_id": item.get("approver_id"), "approver_kind": item.get("approver_kind"),
                        "separation_of_duties": item.get("separation_of_duties"),
                        "decided_by_this_run": False}
        if item["asset_hash"] != self.st.get("payload_sha256"):
            raise ApiError("expectation failed: the approval is bound to the generated asset hash")
        if item["decision"] == "PENDING":
            raise _Waiting("AWAITING_INDEPENDENT_APPROVAL: an independent approver decides via "
                           f"POST /sandbox/v1/approvals/{aid}/decision (the requester is refused SELF_APPROVAL)",
                           {"approval_id": aid, "asset_hash": item["asset_hash"]})
        if item["approver_id"] == self.co_actor():
            raise ApiError("expectation failed: the approver differs from the requester")
        if item["decision"] != "GO":
            raise _Held(f"APPROVAL_{item['decision']}: the independent approver did not approve", rec.evidence)
        self.st["approval"] = True
        rec.reason = (f"{item['decision']} by {item.get('approver_id')} ({item.get('approver_kind')}); "
                      "SANDBOX_SYNTHETIC approvals never satisfy the release_human gate")
        return {**DETERMINISTIC, "decided_by": "independent approver (existing approval service)"}

    def co_actor(self) -> str:
        return self.runner._actors["author"]

    # 17 -----------------------------------------------------------------------------------------------------------
    @_needs("approval", "entry", "run")
    def s_scheduling(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s10_schedule(self.spec, self.st, rec)
        got = [i for i in self._all_items("/sandbox/v1/receipts") if i.get("asset_sha256") == self.st["payload_sha256"]]
        rec.evidence["receipts"] = [{"receipt_id": g["receipt_id"], "delivery": g["delivery"],
                                     "synthetic": g["synthetic"]} for g in got]
        if any(g["delivery"] != "SANDBOX_NO_EXTERNAL_CALL" or not g["synthetic"] for g in got):
            raise ApiError("expectation failed: only synthetic SANDBOX_NO_EXTERNAL_CALL receipts")
        rec.reason += f"; {len(got)} synthetic receipt(s), NOT_PUBLISHED"
        return {**DETERMINISTIC, "publish": "BLOCKED_BY_POLICY (A29)"}

    # 18 -----------------------------------------------------------------------------------------------------------
    @_needs("schedule")
    def s_performance(self, rec: StageRecord) -> dict[str, Any]:
        w16 = self.st.get("w16")
        if not w16:
            obs = [o.model_dump(mode="json") for o in (self.adv.observations if self.adv else [])]
            if not obs:
                raise _Waiting("AWAITING_RECORDED_EVIDENCE: W16 runs only on recorded first-party observations "
                               "(none exist while publishing is OFF); advance with recorded observations",
                               {"run_status": "AWAITING_EVIDENCE"})
            for o in obs:
                o.setdefault("channel_id", self.st["channel"])
            starts = sorted(o["window_start_at"] for o in obs)
            ends = sorted(o["window_end_at"] for o in obs)
            code, w = self.api.post("/sandbox/v1/analytics/metrics", self.who,
                                    {"brand_id": self.runner.brand_id, "window_start_at": starts[0],
                                     "window_end_at": ends[-1], "observations": obs})
            w = self.api.ok(code, w, 202)
            w16 = {"execution_id": w["execution_id"], "approval_id": w.get("approval_id"), "status": w["status"],
                   "verdict": w.get("verdict"), "evidence_synthetic_only": w.get("evidence_synthetic_only"),
                   "failure": f"{w.get('failure_code')}: {w.get('failure_message')}",
                   "synthetic_observations": sum(1 for o in obs if o["synthetic"])}
            self.st["w16"] = w16
            self.runner._art(self.st, rec, "performance.json", w)
        rec.evidence = dict(w16)
        if w16["status"] == "HELD":
            raise _Held(f"W16 HELD: {w16['failure']}", rec.evidence)
        if w16.get("approval_id"):
            item = next((i for i in self._all_items("/sandbox/v1/approvals")
                         if i["approval_id"] == w16["approval_id"]), None)
            dec = (item or {}).get("decision")
            rec.evidence["report_decision"] = dec
            if dec == "PENDING":
                raise _Waiting("AWAITING_INDEPENDENT_REVIEW: the W16 report is decided by an independent approver",
                               {"approval_id": w16["approval_id"], "run_status": "AWAITING_REVIEW"})
            if dec != "GO":
                raise _Held(f"W16 report {dec}", rec.evidence)
        rec.reason = (f"W16 {w16['status']}, verdict {w16.get('verdict')}; "
                      f"{w16['synthetic_observations']} synthetic (labelled) observation(s); recorded evidence only")
        return {**DETERMINISTIC, "inputs": "caller-recorded observations (synthetic flag preserved)"}

    # 19 -----------------------------------------------------------------------------------------------------------
    @_needs("w16")
    def s_optimization(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s13_optimization(self.spec, self.st, rec)
        return {**DETERMINISTIC, "applied": False}

    # invariants -----------------------------------------------------------------------------------------------------
    def invariants(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, fn in (("publishing", self.runner._neg_publishing), ("spending", self.runner._neg_spend)):
            chk = fn(self.spec, self.st)
            out[name] = {"passed": chk.passed, "detail": _trim(chk.detail)}
        return out


# Stage method names are derived from the stage keys.
for _i, _k, _n in STAGES:
    assert hasattr(_Ctx, f"s_{_k}"), _k

__all__ = ["KIND", "STAGES", "ProductionAdvance", "ProductionCoordinator", "ProductionError", "ProductionRunCreate",
           "ProductionRunList", "ProductionRunOut", "ProductionStageModel", "runs_dir", "stage_model"]
