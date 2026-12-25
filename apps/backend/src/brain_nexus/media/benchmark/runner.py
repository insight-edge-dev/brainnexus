"""Benchmark runs through the product pipeline (Mission 41 Lane E, operator-approved beyond RC4).

A benchmark run is a Central Brain execution (``brain_executions``, objective kind ``benchmark_m41``; FORCE RLS,
append-only events, HMAC-chained audit) created idempotently (same ``Idempotency-Key`` + same body = the same run,
never executed twice). It chains EXISTING endpoints in-process with exactly the caller's credentials
(``production_b9c_dispatch.AsgiClient``), so every step passes the same authentication, scope, role checks,
idempotency and gates as a direct call:

0. a real run (``mode: live``) checks the whole stage and buys its orders once (``benchmark.real``); a mock run sends the
   synthetic samples (``live.prepare_samples`` / ``execute_samples``) and uses the product's SYNTHETIC stand-ins;
1. the videos of a real run, or the composed sample of a mock run (``POST /sandbox/v1/creative/production/render``) over
   the stored speech, clips and pictures;
2. (real run) a piece whose own media are missing is reported MEDIA_MISSING and never filled with a stand-in;
3. per deliverable: a Central Brain production run (``POST /sandbox/v1/production/runs``, ``ai_mode: mock``: the
   content identity in the Content Command Center), the creative-lab brief batch, the production (composition + QC)
   and, when the QC asks for it, ONE call of the creative lab's bounded component repair (its own limits: at most
   ``media.creative.repair.MAX_ATTEMPTS`` attempts and ``BUDGET_UNITS`` local render units per item)
   (``/sandbox/v1/creative/lab``), all on the configured media store.

Statuses: PLANNED -> RUNNING -> PREPARED (every step recorded; human acceptance PENDING) | HELD (a sample halted: a
refusal, a failure or an UNCERTAIN charge awaiting reconciliation) | FAILED (an unexpected error); a refused live
preflight is DENIED with every code and ``network_calls: 0``. Nothing is approved, published or uploaded to a
platform here.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from brain_nexus.media.benchmark import LABEL, NOT_REPORTED_MOCK
from brain_nexus.media.benchmark import costs as C
from brain_nexus.media.benchmark import live as L
from brain_nexus.media.benchmark import real as R
from brain_nexus.media.benchmark.definition import definition

KIND = "benchmark_m41"
PASSED = ("QC_PASSED_PENDING_HUMAN_REVIEW", "VALIDATED_PENDING_HUMAN_REVIEW")
_ID = r"^[A-Za-z0-9_-]{1,128}$"


class BenchmarkError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(f"{code}: {message}")
        self.status, self.code, self.message, self.details = status, code, message[:600], details


class BenchmarkRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: str = Field(min_length=1, max_length=128)
    property_id: str | None = Field(default=None, max_length=128)
    stage: Literal["smoke", "full"] = "smoke"
    mode: Literal["mock", "live"] = "mock"
    deliverables: list[str] | None = Field(default=None, max_length=12,
                                           description="optional subset of the stage's deliverables (D01..D12)")
    samples: bool = Field(default=True, description="run the stage's provider samples and the composed video")
    scale: int = Field(default=1, ge=1, le=4, description="1 = platform size; 2..4 = previews (QC holds a "
                                                         "preview as not deliverable)")
    repair: bool = Field(default=True, description="one call of the creative lab's bounded component repair "
                                                       "when the QC asks for it (at most 3 attempts per item)")
    planned_offset_days: int = Field(default=400, ge=30, le=3000)
    confirm_spend: bool = False
    max_microcredits: int | None = Field(default=None, ge=1, le=45_000_000, description="live: the most this run may "
                                         "cost; above the approved limits it is refused anyway")
    retakes: dict[str, int] = Field(default_factory=dict, max_length=11, description="live: order id -> number of "
                                    "the paid replacement a person asks for")
    avatar_id: str | None = Field(default=None, pattern=_ID)
    presenter_voice_id: str | None = Field(default=None, pattern=_ID)
    narration_voice_id: str | None = Field(default=None, pattern=_ID)
    hindi_voice_id: str | None = Field(default=None, pattern=_ID)
    economy_avatar_id: str | None = Field(default=None, pattern=_ID, description="avatar of the Avatar 3 comparison "
                                          "(default: the same avatar)")

    @field_validator("stage", mode="before")
    @classmethod
    def _old_name(cls, v: Any) -> Any:
        return "smoke" if v == "first" else v


def _canon(o: Any) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), default=str)


class _Caller:
    """The caller's own credentials against the application's ASGI stack (no privilege of its own, no network)."""

    def __init__(self, app: Any, forward: dict[str, str], correlation_id: str):
        from brain_nexus.agents.central_brain.production_b9c_dispatch import AsgiClient

        self.http, self.fwd, self.cid = AsgiClient(app), dict(forward), correlation_id

    def call(self, method: str, path: str, *, body: Any = None, params: dict[str, Any] | None = None,
             idem: str | None = None) -> tuple[int, Any]:
        h = {**self.fwd, "X-Correlation-ID": f"{self.cid}-{uuid.uuid4().hex[:8]}"[:120]}
        if idem:
            h["Idempotency-Key"] = idem[:200]
        r = self.http.request(method, path, headers=h, json=body, params=params)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None


def store_write_codes(st: Any, tenant_id: str) -> list[str]:
    """The Cloudinary store's own write decision for this tenant, now (a database read, no request): every code it
    would refuse an upload with. Empty for another backend (a live run refuses it with CLOUDINARY_NOT_SELECTED)."""
    from brain_nexus.media.cloudinary_store import CloudinaryError

    if st is None or getattr(st, "backend", None) != "cloudinary":
        return []
    if tenant_id not in tuple(st.settings.allowed_tenants):
        return ["TENANT_NOT_ALLOWLISTED"]
    try:
        st.gov.require(tenant_id, "write")
    except CloudinaryError as e:
        return sorted(e.codes or (e.code,))
    return []


def _err(status: int, data: Any) -> dict[str, Any]:
    d = data if isinstance(data, dict) else {}
    return {"http_status": status, "error_code": str(d.get("error_code") or "HTTP_ERROR")[:80],
            "message": str(d.get("message") or "")[:300]}


class BenchmarkRunner:
    def __init__(self, svc: Any, app: Any, forward: dict[str, str], *, gateway_factory: Any,
                 inputs_factory: Any = None):
        from brain_nexus.agents.central_brain.store import BrainStore

        self.svc, self.app, self.forward = svc, app, forward
        self.store = BrainStore(svc.db, svc.settings)
        self.gateway_factory = gateway_factory
        self.inputs_factory = inputs_factory

    # ---- reads ---------------------------------------------------------------------------------------------------
    def _row(self, p: Any, run_id: str) -> dict[str, Any]:
        row = self.store.get(p.scope.tenant_id, p.scope.brand_id, run_id)
        if row is None or (row.get("objective") or {}).get("kind") != KIND:
            raise BenchmarkError(404, "NOT_FOUND", "benchmark run not found in this scope")
        return row

    def list(self, p: Any, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.store.list(p.scope.tenant_id, p.scope.brand_id, limit=500)
        return [self.summary(r) for r in rows if (r.get("objective") or {}).get("kind") == KIND][:limit]

    def get(self, p: Any, run_id: str) -> dict[str, Any]:
        return self.view(self._row(p, run_id))

    @staticmethod
    def summary(row: dict[str, Any]) -> dict[str, Any]:
        o = row.get("objective") or {}
        res = row.get("result") or {}
        return {"run_id": str(row["execution_id"]), "brand_id": row["brand_id"], "stage": o.get("stage"),
                "mode": o.get("mode"), "status": row["status"], "deliverables": len(o.get("deliverables") or []),
                "completed": len([s for s in row.get("steps") or [] if s.get("kind") == "deliverable"]),
                "synthetic": o.get("mode") != "live" or not res.get("real_outputs"),
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def view(self, row: dict[str, Any]) -> dict[str, Any]:
        o = row.get("objective") or {}
        steps = list(row.get("steps") or [])
        failure = row.get("failure") or None
        return {"label": LABEL, "run_id": str(row["execution_id"]), "tenant_id": row["tenant_id"],
                "brand_id": row["brand_id"], "property_id": row.get("property_id"), "stage": o.get("stage"),
                "mode": o.get("mode"), "status": row["status"], "definition_sha256": o.get("definition_sha256"),
                "definition_version": o.get("definition_version"), "requested_by": row["actor_id"],
                "plan": row.get("plan") or {}, "samples": [s for s in steps if s.get("kind") == "sample"],
                "deliverables": [s for s in steps if s.get("kind") == "deliverable"],
                "result": row.get("result") or {}, "failure": failure,
                "human_acceptance": "PENDING", "publish": "BLOCKED", "approval_effect": "NONE",
                "synthetic": o.get("mode") != "live", "created_at": row["created_at"],
                "updated_at": row["updated_at"]}

    # ---- start ---------------------------------------------------------------------------------------------------
    def start(self, p: Any, body: BenchmarkRunCreate, idem: str, correlation_id: str) -> tuple[bool, dict[str, Any]]:
        from brain_nexus.agents.central_brain.contracts import ExecutionStatus
        from brain_nexus.agents.central_brain.store import IdempotencyConflict

        if p.scope.brand_id is not None and p.scope.brand_id != body.brand_id:
            raise BenchmarkError(403, "SCOPE_DENIED", "brand outside the caller's scope")
        if p.scope.property_id is not None and body.property_id not in (None, p.scope.property_id):
            raise BenchmarkError(403, "SCOPE_DENIED", "property outside the caller's scope")
        d = definition()
        sd = d.stage(body.stage)
        chosen = list(sd.deliverables)
        if body.deliverables:
            bad = [x for x in body.deliverables if x not in sd.deliverables]
            if bad:
                raise BenchmarkError(422, "DELIVERABLE_NOT_IN_STAGE", f"{bad} are not in the {body.stage} stage")
            chosen = [x for x in sd.deliverables if x in set(body.deliverables)]
        if body.mode == "live" and body.deliverables:
            raise BenchmarkError(422, "LIVE_STAGE_IS_WHOLE", "a live run runs the whole stage (no subset)")
        req = body.model_dump(mode="json")
        objective = {"kind": KIND, "label": LABEL, "definition_sha256": d.definition_sha256,
                     "definition_version": d.version, "stage": body.stage, "mode": body.mode,
                     "deliverables": chosen, "samples": list(sd.samples) if body.samples else [],
                     "request": {k: v for k, v in req.items() if k not in ("brand_id", "property_id")}}
        sha = hashlib.sha256(_canon({"actor": p.actor_id, "brand": body.brand_id, **objective}).encode()).hexdigest()
        try:
            row, created = self.store.create(
                tenant_id=p.scope.tenant_id, brand_id=body.brand_id, property_id=body.property_id,
                actor_id=p.actor_id, correlation_id=correlation_id, idempotency_key=f"benchmark-m41:{idem}",
                request_sha256=sha, objective=objective)
        except IdempotencyConflict as e:
            raise BenchmarkError(409, "IDEMPOTENCY_CONFLICT", str(e)) from e
        except Exception as e:  # noqa: BLE001 - RLS/scope refusal surfaces as a scope error
            raise BenchmarkError(403, "SCOPE_DENIED", f"brand not writable in this scope ({type(e).__name__})") from e
        eid = str(row["execution_id"])
        if not created:  # replay: the same run, nothing is executed (and nothing is submitted) again
            return False, self.view(self.store.get(p.scope.tenant_id, body.brand_id, eid) or row)
        t, b = p.scope.tenant_id, body.brand_id
        try:
            return True, self._run(p, t, b, eid, body, objective, correlation_id)
        except BenchmarkError:
            raise
        except Exception as e:  # noqa: BLE001 - an unexpected error ends the run FAILED (recorded, never hidden)
            cur = self.store.get(t, b, eid) or {}
            if cur.get("status") in ("RECEIVED", "PLANNED", "RUNNING"):
                self.store.transition(t, b, eid, ExecutionStatus.FAILED, reason="benchmark run failed",
                                      fields={"failure": {"code": "UNEXPECTED_ERROR", "type": type(e).__name__,
                                                          "message": str(e)[:300]}})
            return True, self.view(self.store.get(t, b, eid) or row)

    def _media_store(self) -> tuple[Any | None, str, str | None]:
        from brain_nexus.media import artifacts as art_access
        from brain_nexus.media import media_jobs as mj
        from brain_nexus.media.store import MediaStoreError

        def owner_check(t: str, b: str, sha: str) -> None:
            art_access.access_state(self.svc.db, t, b, sha)

        try:  # the same store selection as the creative / production routes (Cloudinary needs the live records)
            st = mj.job_store(db=self.svc.db, owner_check=owner_check)
        except (MediaStoreError, ValueError) as e:
            code = getattr(e, "code", None)
            return None, "unavailable", "CLOUDINARY_NOT_AUTHORIZED" if code == "CLOUDINARY_NOT_AUTHORIZED" else \
                "MEDIA_STORE_NOT_CONFIGURED"
        if st is None:
            return None, "unavailable", "MEDIA_STORE_NOT_CONFIGURED"
        return st, str(getattr(st, "backend", None) or "local"), None

    def _run(self, p: Any, t: str, b: str, eid: str, body: BenchmarkRunCreate, objective: dict[str, Any],
             correlation_id: str) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.contracts import ExecutionStatus
        from brain_nexus.media import provider_pipeline as pp

        if body.mode == "live":
            from brain_nexus.connectors.development_mode import started_by

            with started_by(p.actor_id, bool(p.human)):
                return self._run_live(p, t, b, eid, body, objective, correlation_id)
        pipeline, pipe_problem = pp.resolve_safe(b, tenant_id=t, db=self.svc.db)
        providers = L.providers_for(pipeline, body.mode)
        st, backend, store_problem = self._media_store()
        plan = {"providers": providers, "pipeline_source": list(pipeline.source), "pipeline_problem": pipe_problem,
                "media_store": backend, "media_store_problem": store_problem,
                "costs": C.stage_plan(body.stage, {k: v for k, v in providers.items() if k != "presenter_audio"},
                                      backend=backend if backend != "unavailable" else "local"),
                "gateway_run_id": L.run_key(eid)}
        inputs = self.inputs_factory() if self.inputs_factory is not None else L.SampleInputs()
        prepared = L.prepare_samples(tenant_id=t, brand_id=b, correlation_id=correlation_id,
                                     gateway_run_id=L.run_key(eid), providers=providers, inputs=inputs,
                                     sample_ids=tuple(x for x in objective["samples"] if x in L.LIVE_SAMPLES))
        if st is None:
            self.store.transition(t, b, eid, ExecutionStatus.FAILED, reason="media store unavailable",
                                  fields={"plan": plan, "failure": {"code": store_problem, "network_calls": 0}})
            return self.view(self.store.get(t, b, eid) or {})
        self._begin(t, b, eid, body, objective, plan, None)
        api = _Caller(self.app, self.forward, correlation_id)
        sample_view: dict[str, Any] = {}
        if objective["samples"]:
            sample_view = self._samples(p, t, b, eid, body, self.gateway_factory(t, b), st, prepared)
            if sample_view.get("halted"):
                return self._finish(t, b, eid, sample_view, ExecutionStatus.HELD,
                                    f"provider sample halted: {sample_view['halted']['code']}")
            self._compose(api, t, b, eid, body, sample_view, providers)
        self._deliverables(api, t, b, eid, body, objective["deliverables"], None)
        sample_view["managed_store"] = self._store_finals(p, t, b, eid, st)
        return self._finish(t, b, eid, sample_view, ExecutionStatus.PREPARED,
                            "benchmark outputs prepared; human acceptance PENDING (never recorded by code)")

    def _begin(self, t: str, b: str, eid: str, body: BenchmarkRunCreate, objective: dict[str, Any],
               plan: dict[str, Any], pre: dict[str, Any] | None) -> None:
        from brain_nexus.agents.central_brain.contracts import ExecutionStatus

        self.store.transition(t, b, eid, ExecutionStatus.PLANNED, fields={"plan": plan},
                              reason=f"benchmark {body.stage} planned ({body.mode}): {len(objective['deliverables'])}"
                                     " deliverables")
        self.store.transition(t, b, eid, ExecutionStatus.RUNNING, reason="benchmark run started",
                              detail={"reservation_microcredits": (pre or {}).get("reservation_microcredits")})

    # ---- a real run ----------------------------------------------------------------------------------------------
    def _run_live(self, p: Any, t: str, b: str, eid: str, body: BenchmarkRunCreate, objective: dict[str, Any],
                  correlation_id: str) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.contracts import ExecutionStatus
        from brain_nexus.connectors import development_mode as dev
        from brain_nexus.core.authz import Principal
        from brain_nexus.core.contracts import Scope
        from brain_nexus.media import generation as gen

        op = Principal(actor_id=p.actor_id, roles=p.roles, human=p.human,
                       scope=Scope(tenant_id=t, brand_id=b, property_id=body.property_id))
        st, backend, store_problem = self._media_store()
        gw = self.gateway_factory(t, b)
        prices, step = R.confirmed_prices(gw)
        plan: dict[str, Any] = {"media_store": backend, "media_store_problem": store_problem,
                                "costs": C.stage_plan(body.stage, R.WANTED, backend="cloudinary", live_scope=True,
                                                      prices=prices, increment_s=step),
                                "gateway_run_id": gen.run_id_for(R.O.BRIEF_ID)}
        base = self.inputs_factory() if self.inputs_factory is not None else gen.Choices()
        voices = {**base.voices, **{k: v for k, v in (("en", body.narration_voice_id), ("hi", body.hindi_voice_id)) if v}}
        ch = gen.Choices(**{**base.__dict__, "avatar_id": body.avatar_id or base.avatar_id, "voices": voices,
                            "presenter_voice_id": body.presenter_voice_id or base.presenter_voice_id})
        extra: list[dict[str, Any]] = []
        prepared: dict[str, L.PreparedSample] = {}
        stage: R.Stage | None = None
        pre: dict[str, Any] = {"ok": False, "problems": [], "codes": [], "network_calls": 0, "reserved": 0}
        if (why := R.retake_problem(body.retakes)) is not None:
            extra.append({"code": "RETAKE_NOT_ALLOWED", "detail": why, "provider_id": None, "sample_id": None})
        else:
            try:
                stage = R.open_stage(self.svc.db, t, b, body.stage, choices=ch, retakes=body.retakes,
                                     economy_avatar_id=body.economy_avatar_id)
                pre, prepared = R.check(gw, op, stage, stage=body.stage, correlation_id=correlation_id,
                                        confirm_spend=body.confirm_spend, max_microcredits=body.max_microcredits,
                                        media_backend=backend if store_problem is None else "unavailable",
                                        store_uploads=(C.store_uploads(body.stage, "cloudinary") or {})["planned_uploads"])
                plan["providers"] = {k: getattr(stage.selection, k) for k in R.WANTED}
                plan["selection_source"] = list(stage.selection.source)
            except gen.GenerationRefused as e:
                extra.append({"code": e.code, "detail": e.message, "provider_id": None, "sample_id": None})
        if store_problem is not None:
            extra.append({"code": store_problem, "detail": "the media store is not available",
                          "provider_id": "cloudinary" if "CLOUDINARY" in store_problem else None, "sample_id": None})
        extra += [{"code": c, "detail": "the Cloudinary media store refuses uploads for this tenant now (its own "
                   "decision, cloudinary_ops.DbGovernor): an output could not be stored after the spend",
                   "provider_id": "cloudinary", "sample_id": None} for c in store_write_codes(st, t)]
        seen = {(x["code"], x["provider_id"]) for x in pre["problems"]}
        pre["problems"] += [x for x in extra if (x["code"], x["provider_id"]) not in seen]
        pre["codes"] = sorted({x["code"] for x in pre["problems"]})
        if pre["problems"]:
            pre |= {"ok": False, "reserved": 0, "reservation_microcredits": {}, "handle_ceilings_microcredits": {}}
        plan["preflight"] = pre
        if not pre["ok"] or stage is None:
            self.store.transition(t, b, eid, ExecutionStatus.DENIED, reason="live preflight refused",
                                  fields={"plan": plan, "failure": {
                                      "code": "LIVE_PREFLIGHT_REFUSED", "codes": pre["codes"],
                                      "problems": pre["problems"][:60], "network_calls": 0, "reserved": 0}})
            return self.view(self.store.get(t, b, eid) or {})
        self._begin(t, b, eid, body, objective, plan, pre)

        def record(o: Any, v: dict[str, Any]) -> None:
            sid = f"s{100 + R.O.ORDERS.index(o)}"  # after the deliverables' own steps (s5..s16)
            self.store.record(t, b, eid, "step", {"sample_id": o.order_id, "status": v["status"]}, step_id=sid,
                              step_view={"step_id": sid, "kind": "sample", "sample_id": o.order_id,
                                         "deliverable_id": o.deliverable_id, "op": o.engine, "title": o.title,
                                         "mode": "live", "synthetic": False, "provider_id": o.provider_id,
                                         **{k: x for k, x in v.items() if x is not None}})

        res = R.buy(gw, op, st, stage, execution_id=eid, correlation_id=correlation_id,
                    max_microcredits=int(body.max_microcredits or 0), record=record)
        res["left_out"] = stage.left_out
        res["spent_microcredits"] = {x["provider_id"]: x["cost_microcredits"] for x in gen.usage(
            self.svc.db, t, b, [R.O.BRIEF_ID])["by_provider"]}
        if res["halted"]:
            return self._finish(t, b, eid, res, ExecutionStatus.HELD, f"stopped: {res['halted']['code']}")
        api = _Caller(self.app, self.forward, correlation_id)
        self._deliverables(api, t, b, eid, body, objective["deliverables"], {"got": res["orders"], "prepared": prepared})
        res["managed_store"] = self._store_finals(p, t, b, eid, st)
        # a development test ends with the last stage the owner authorized (ADR-0072). After the small stage of an
        # authorization for both, it stays open; the full stage starts only when the named operator starts it.
        if body.stage == "smoke" and dev.covers(self.svc.db, self.svc.settings, op, C.whole_test(), environ=gw.environ):
            res |= {"test_mode": dev.LABEL, "next_stage": "full"}
        elif dev.finish(self.svc.db, self.svc.settings, op, environ=gw.environ, detail=f"{body.stage} stage, run {eid}"):
            res["test_mode"] = dev.LABEL
        return self._finish(t, b, eid, res, ExecutionStatus.PREPARED,
                            "benchmark outputs prepared; human acceptance PENDING (never recorded by code)")

    def _live_video(self, api: _Caller, t: str, b: str, eid: str, body: BenchmarkRunCreate, did: str,
                    live: dict[str, Any]) -> dict[str, Any]:
        req = R.video_request(did, live["got"], script_id=f"bm44-{did.lower()}", scale=body.scale,
                              brand_name=self._brand_name(t, b), prepared=live["prepared"])
        status, data = api.call("POST", "/sandbox/v1/creative/production/render", body={"brand_id": b, "request": req},
                                idem=f"bm44-{eid}-{did}-render")
        if status != 200 or not isinstance(data, dict):
            return {"status": "FAILED", "stage": "composition", **_err(status, data)}
        return _composed(data, {"verdict": "VALIDATED_PENDING_HUMAN_REVIEW" if str(data.get("status")).startswith(
            "PRODUCED") else "VALIDATION_FAILED", "human_acceptance": "PENDING", "inputs": {
                k: [x["asset_sha256"] for x in req[k]] for k in ("narration", "presenter_clips", "scene_media")}})

    def _store_finals(self, p: Any, t: str, b: str, eid: str, st: Any) -> dict[str, Any] | None:
        """Mission 43 (D5): when the stage is done, the finished files of the outputs that passed go to the managed
        store. Samples, layers, keyframes, manifests, replaced repair attempts and held outputs stay on local storage.
        A failed upload is reported with the run and stays queued in the media library; it fails no output."""
        from brain_nexus.media import asset_roles, deliverables

        if not deliverables.managed(st):
            return None
        done = [s for s in (self.store.get(t, b, eid) or {}).get("steps") or []
                if (s.get("kind") == "deliverable" and s.get("verdict") in PASSED)
                or (s.get("sample_id") == "L4" and str(s.get("status") or "").startswith("PRODUCED"))]
        finals = asset_roles.finals_of(a for s in done for a in s.get("assets") or [])
        try:
            return deliverables.store_finals(self.svc.db, st, t, b, finals, source_ref=f"benchmark_run:{eid}",
                                             actor_id=p.actor_id, actor_human=p.human)
        except deliverables.DeliverableError as e:
            return {"stored": 0, "failed": [{"code": e.code}], "open_tasks": None, "stopped_by": e.code}

    def _finish(self, t: str, b: str, eid: str, sample_view: dict[str, Any], status: Any, reason: str
                ) -> dict[str, Any]:
        row = self.store.get(t, b, eid) or {}
        steps = row.get("steps") or []
        dl = [s for s in steps if s.get("kind") == "deliverable"]
        real = [a for s in steps for a in (s.get("assets") or []) if a.get("synthetic") is False]
        # a list (the console's wire rule: every object key is snake_case, so ids are values, never keys)
        result = {"deliverables": len(dl), "verdicts": [{"deliverable_id": s["deliverable_id"], "verdict": s.get(
                      "verdict"), "status": s.get("status")} for s in dl],
                  "network_calls": sample_view.get("network_calls", 0),
                  "calls_by_provider": sample_view.get("calls_by_provider", {}),
                  "spent_microcredits": sample_view.get("spent_microcredits", {}),
                  "halted": sample_view.get("halted"), "managed_store": sample_view.get("managed_store"),
                  "left_out": sample_view.get("left_out", []),
                  "test_mode": sample_view.get("test_mode"), "next_stage": sample_view.get("next_stage"), "real_outputs": len(real), "human_acceptance": "PENDING",
                  "publish": "BLOCKED"}
        fields: dict[str, Any] = {"result": result}
        if sample_view.get("halted"):
            fields["failure"] = {"code": sample_view["halted"]["code"], "sample_id": sample_view["halted"].get(
                "sample_id"), "network_calls": sample_view.get("network_calls", 0)}
        self.store.transition(t, b, eid, status, reason=reason, fields=fields)
        return self.view(self.store.get(t, b, eid) or row)

    # ---- samples -------------------------------------------------------------------------------------------------
    def _ctx_factory(self, p: Any, t: str, b: str, st: Any, correlation: str) -> Any:
        from brain_nexus.core.contracts import format_utc, utc_now_ms
        from brain_nexus.media.render.pipelines import RenderContext

        return lambda: RenderContext(store=st, tenant_id=t, brand_id=b, as_of=format_utc(utc_now_ms()),
                                     recorded_by=p.actor_id[:120], correlation_id=correlation)

    def _register(self, p: Any, t: str, b: str, st: Any) -> Any:
        from brain_nexus.media import media_jobs as mj

        return lambda shas: mj.register_outputs(self.svc.db, st, t, b, list(shas), actor_id=p.actor_id,
                                                actor_human=p.human) if shas else 0

    def _samples(self, p: Any, t: str, b: str, eid: str, body: BenchmarkRunCreate, gw: Any, st: Any,
                 prepared: dict[str, L.PreparedSample]) -> dict[str, Any]:
        from brain_nexus.core.authz import Principal
        from brain_nexus.core.contracts import Scope

        op = Principal(actor_id=p.actor_id, roles=p.roles, human=p.human,
                       scope=Scope(tenant_id=t, brand_id=b, property_id=body.property_id))
        res = L.execute_samples(gw, op, prepared, gateway_run_id=L.run_key(eid), ceilings={}, store=st,
                                ctx_factory=self._ctx_factory(p, t, b, st, f"bm41-{eid[:8]}"),
                                register=self._register(p, t, b, st))
        d = definition()
        for i, sid in enumerate(L.LIVE_SAMPLES, start=1):
            rec = res["samples"].get(sid)
            if rec is None:
                continue
            s = d.sample(sid)
            view = {"step_id": f"s{i}", "kind": "sample", "sample_id": sid, "deliverable_id": s.deliverable_id,
                    "op": s.op, "mode": body.mode, **rec,
                    "synthetic": rec.get("synthetic", True) if rec.get("status") == "SUCCEEDED" else True}
            if rec.get("status") == "SUCCEEDED":
                view["provider_request_ref"] = NOT_REPORTED_MOCK
            self.store.record(t, b, eid, "step", {"sample_id": sid, "status": rec.get("status")}, step_view=view,
                              step_id=view["step_id"])
        return res

    def _compose(self, api: _Caller, t: str, b: str, eid: str, body: BenchmarkRunCreate, sv: dict[str, Any],
                 providers: dict[str, str]) -> None:
        d = definition()
        recs = sv.get("samples") or {}

        def first(sid: str, roles: tuple[str, ...]) -> dict[str, Any] | None:
            return next((a for a in (recs.get(sid) or {}).get("assets") or [] if a.get("role") in roles), None)

        narr = first("L2", ("provider_narration", "narration_placeholder"))
        pres = first("L3", ("provider_presenter_video", "presenter_placeholder"))
        view: dict[str, Any] = {"step_id": "s4", "kind": "sample", "sample_id": "L4", "deliverable_id": "D10",
                                "op": "composed_video", "mode": body.mode, "provider_id": "local"}
        if pres is None:
            view.update(status="NOT_SENT", reason="PRESENTER_CLIP_MISSING: the presenter sample produced no clip")
            self.store.record(t, b, eid, "step", {"sample_id": "L4", "status": view["status"]}, step_view=view,
                              step_id="s4")
            return
        script = dict(d.composed_script)
        script["script_id"] = f"bm41-{eid[:8]}-d10"
        script["brand_name"] = self._brand_name(t, b)
        req: dict[str, Any] = {"format": "presenter_short", "script": script, "scale": body.scale, "burn_in": True,
                               "presenter_route": providers.get("presenter_audio") or "provider_tts",
                               "presenter_clips": [{"section_index": 1, "asset_sha256": pres["sha256"]}]}
        if narr is not None:
            req["narration"] = [{"section_index": 0, "asset_sha256": narr["sha256"]}]
        status, data = api.call("POST", "/sandbox/v1/creative/production/render",
                                body={"brand_id": b, "request": req}, idem=f"bm41-{eid}-l4")
        if status != 200 or not isinstance(data, dict):
            view.update(status="FAILED", **_err(status, data))
        else:
            view |= _composed(data, {"inputs": {"narration": narr and narr["sha256"], "presenter_clip": pres["sha256"]}})
        self.store.record(t, b, eid, "step", {"sample_id": "L4", "status": view.get("status")}, step_view=view,
                          step_id="s4")

    def _brand_name(self, t: str, b: str) -> str:
        """The brand's display name (the composer renders it on screen); never the brand id."""
        from sqlalchemy import text

        with self.svc.db.scoped(t, b) as conn:
            name = conn.execute(text("SELECT name FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                {"b": b, "t": t}).scalar_one_or_none()
        return str(name or "").strip()[:60]

    # ---- deliverables --------------------------------------------------------------------------------------------
    def _deliverables(self, api: _Caller, t: str, b: str, eid: str, body: BenchmarkRunCreate,
                      chosen: list[str], live: dict[str, Any] | None) -> None:
        d = definition()
        items = [d.deliverable(x) for x in chosen]
        runs: dict[str, dict[str, Any]] = {}
        # content identity: one production run per deliverable; a thumbnail shares its video's run when present
        order = [x for x in items if x.content_of is None] + [x for x in items if x.content_of is not None]
        for i, dl in enumerate(order):
            if dl.content_of and dl.content_of in runs:
                runs[dl.deliverable_id] = {**runs[dl.content_of], "shared_with": dl.content_of}
                continue
            pd = date.today() + timedelta(days=body.planned_offset_days + int(dl.deliverable_id[1:]))
            pbody = {"brand_id": b, "pipeline": dl.production_pipeline, "topic": dl.production_topic,
                     "planned_date": pd.isoformat(), "ai_mode": "mock"}
            if body.property_id:
                pbody["property_id"] = body.property_id
            status, data = api.call("POST", "/sandbox/v1/production/runs", body=pbody,
                                    idem=f"bm41-{eid}-{dl.deliverable_id}-run")
            if status in (200, 202) and isinstance(data, dict):
                held = [{"index": s.get("index"), "status": s.get("status"), "reason": str(s.get("reason"))[:200]}
                        for s in data.get("stages") or [] if s.get("status") in ("HELD", "BLOCKED", "FAILED")]
                runs[dl.deliverable_id] = {"production_run_id": data.get("run_id"),
                                           "content_id": f"pr-{data.get('run_id')}", "status": data.get("status"),
                                           "run_status": data.get("run_status"), "workflow_id": data.get("workflow_id"),
                                           "held_stages": held[:6]}
            else:
                runs[dl.deliverable_id] = {"production_run_id": None, "content_id": None, "status": "FAILED",
                                           **_err(status, data)}
        lab_items = [dl.brief.item() for dl in items]
        status, batch = api.call("POST", "/sandbox/v1/creative/lab/briefs",
                                 body={"brand_id": b, "seed": f"bm41-{eid[:12]}", "items": lab_items,
                                       "use_research": True, "use_dna": True})
        briefs: dict[str, dict[str, Any]] = {}
        batch_err = None
        if status == 200 and isinstance(batch, dict):
            for dl, br in zip(items, batch.get("briefs") or [], strict=False):
                briefs[dl.deliverable_id] = br
        else:
            batch_err = _err(status, batch)
        for n, dl in enumerate(items):
            view: dict[str, Any] = {"step_id": f"s{4 + int(dl.deliverable_id[1:])}", "kind": "deliverable",
                                    "deliverable_id": dl.deliverable_id, "format_key": dl.format_key,
                                    "category": dl.category, "platform": dl.platform, "aspect": dl.aspect,
                                    "mode": body.mode, "content": runs.get(dl.deliverable_id) or {}}
            br = briefs.get(dl.deliverable_id)
            if br is None:
                view.update(status="FAILED", stage="brief", **(batch_err or {"error_code": "BRIEF_MISSING"}))
                self._record_deliverable(t, b, eid, view)
                continue
            view["brief"] = {"brief_id": br.get("brief_id"), "batch_id": br.get("batch_id"),
                             "brief_sha256": br.get("brief_sha256"),
                             "layout_family": ((br.get("visual") or {}).get("design") or {}).get("layout_family"),
                             "copy_status": (br.get("messaging") or {}).get("copy_status"),
                             "copy_ref": (br.get("messaging") or {}).get("copy_ref"),
                             "research": br.get("research"), "dna": br.get("dna")}
            if live is not None:
                video = dl.kind == "video"
                if (gone := R.missing(dl.deliverable_id, live["got"], video=video)):
                    view.update(status="MEDIA_MISSING", stage="media", error_code="MEDIA_MISSING",
                                message=("not made: " + ", ".join(gone) + "; there is no stand-in in a real run")[:300])
                    self._record_deliverable(t, b, eid, view)
                    continue
                if video:
                    view.update(self._live_video(api, t, b, eid, body, dl.deliverable_id, live))
                    self._record_deliverable(t, b, eid, view)
                    continue
            # the artwork request follows the deliverable's steps (D10, the presenter Short, has no artwork step)
            wants_art = any(s.step == "artwork" for s in dl.steps)
            pbody = {"brand_id": b, "brief_id": br.get("brief_id"), "aspects": [dl.aspect], "scale": body.scale,
                     "burn_in": True, "request_artwork": wants_art,
                     "ai_advisory": live is None}  # a real run buys nothing outside its plan, also no second opinion
            picture = R.picture(dl.deliverable_id, live["got"]) if live is not None else None
            if picture:  # the stored provider picture of this deliverable: no second image request
                pbody["provider_media"] = {"artwork_sha256": picture}
                view["provider_artwork_sha256"] = picture
            status, prod = api.call("POST", "/sandbox/v1/creative/lab/productions",
                                    body=pbody, idem=f"bm41-{eid}-{dl.deliverable_id}-prod")
            if status != 200 or not isinstance(prod, dict):
                view.update(status="FAILED", stage="production", **_err(status, prod))
                self._record_deliverable(t, b, eid, view)
                continue
            view.update(self._qc_view(prod), status="PRODUCED", reports=[(prod.get("summary") or {}).get(
                "report_id")])
            if body.repair and view.get("verdict") == "REPAIR_REQUIRED":
                rid = (prod.get("summary") or {}).get("report_id")
                status, rep = api.call("POST", f"/sandbox/v1/creative/lab/qc/{rid}/repair",
                                       body={"brand_id": b, "ai_advisory": live is None})
                if status == 200 and isinstance(rep, dict):
                    final = rep.get("final") or {}
                    view.update(self._qc_view(final), repair={
                        "attempts_used": rep.get("attempts_used"), "max_attempts": rep.get("max_attempts"),
                        "reserved_units": rep.get("reserved_units"), "budget_units": rep.get("budget_units"),
                        "final_report_id": (final.get("summary") or {}).get("report_id")})
                    view["reports"] = view["reports"] + [x.get("report_id") for x in rep.get("attempts") or []]
                else:
                    view["repair"] = {"status": "FAILED", **_err(status, rep)}
            self._record_deliverable(t, b, eid, view)

    @staticmethod
    def _qc_view(out: dict[str, Any]) -> dict[str, Any]:
        s = out.get("summary") or {}
        qc = out.get("qc") or {}
        prod = out.get("production") or {}
        assets = [{"role": a.get("role"), "sha256": a.get("asset_sha256"), "synthetic": a.get("synthetic"),
                   "mime_type": a.get("mime_type"), "byte_size": a.get("bytes"), "aspect": a.get("aspect"),
                   "duration_ms": a.get("duration_ms")}
                  for a in prod.get("assets") or [] if a.get("asset_sha256")]
        failed = [{k: c.get(k) for k in ("check_id", "criterion", "severity", "component", "detail")}
                  for c in qc.get("checks") or [] if not c.get("passed")]
        art = prod.get("artwork") or {}
        gwa = art.get("gateway") if isinstance(art.get("gateway"), dict) else {}
        return {"report_id": s.get("report_id"), "verdict": s.get("verdict"), "score": s.get("score"),
                "pass_score": qc.get("pass_score"), "attempts": s.get("attempts"),
                "primary_sha256": qc.get("primary_sha256") or prod.get("primary_sha256"),
                "manifest_sha256": prod.get("manifest_sha256"),
                "criteria": [{k: c.get(k) for k in ("key", "label", "weight", "score", "failed")}
                             for c in qc.get("criteria") or []],
                "failed_checks": failed[:12], "mandatory_holds": list(qc.get("mandatory_holds") or [])[:10],
                "qc_reasons": list(qc.get("reasons") or [])[:6], "advisory": {
                    k: (qc.get("advisory") or {}).get(k) for k in ("kind", "provider_id", "synthetic")},
                "artwork": {"provider_id": gwa.get("provider_id"), "decision": gwa.get("decision"),
                            "reason": str(gwa.get("reason") or "")[:160] or None, "synthetic": gwa.get("synthetic"),
                            "used_in_render": art.get("used_in_render")} if art else None,
                "assets": assets[:80], "registered_assets": out.get("registered_assets"),
                "synthetic": bool(s.get("synthetic", True)), "human_acceptance": "PENDING"}

    def _record_deliverable(self, t: str, b: str, eid: str, view: dict[str, Any]) -> None:
        self.store.record(t, b, eid, "step", {"deliverable_id": view["deliverable_id"], "status": view.get("status"),
                                              "verdict": view.get("verdict")}, step_view=view,
                          step_id=view["step_id"])


def _composed(data: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    """The composer's answer in the shape of a run step."""
    val = data.get("validation") or {}
    return {"status": str(data.get("status")), "primary_sha256": data.get("primary_sha256"),
            "duration_ms": data.get("duration_ms"), "registered_assets": data.get("registered_assets"),
            "assets": [{"role": a.get("role"), "sha256": a.get("asset_sha256"), "mime_type": a.get("mime_type"),
                        "synthetic": a.get("synthetic"), "byte_size": a.get("bytes"),
                        "duration_ms": a.get("duration_ms")} for a in data.get("assets") or []],
            "synthetic": bool(data.get("synthetic", True)), "presenter": data.get("presenter"),
            "validation": {"verdict": (val.get("video") or {}).get("verdict") or val.get("verdict"),
                           "decoded": (val.get("video") or {}).get("decoded")}, **more}


__all__ = ["BenchmarkError", "BenchmarkRunCreate", "BenchmarkRunner", "KIND"]
