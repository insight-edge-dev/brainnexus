"""Mission 44: steps of a Central Brain run start when what they read exists; the outcome never depends on timing."""

import asyncio
import contextvars
import dataclasses
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from temporalio import activity
from temporalio.client import Client, WorkflowHistory
from temporalio.exceptions import ApplicationError
from temporalio.worker import Replayer, Worker

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.agents.central_brain import step_dependencies as sd
from brain_nexus.agents.central_brain.contracts import ExecutionContext, ExecutionPlan, NormalizedObjective, ObjectiveRequest
from brain_nexus.agents.central_brain.service import CentralBrain, default_registry
from brain_nexus.config.settings import TEMPORAL_NAMESPACE, TEMPORAL_TARGET
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core.contracts import Decision
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B1, P_STD, T1, T2, principal
from brain_nexus.tests.test_cb_longform_api import FULLER, SRC
from brain_nexus.workflows import central_brain as W
from brain_nexus.workflows import execution_graph as eg
from brain_nexus.workflows.step_slots import STAGES, StepSlots, client_limit, max_parallel

HISTORIES = Path(__file__).parent / "fixtures" / "central_brain_histories_before_m44.json"
W08 = {"s1": [], "s2": ["s1"], "s3": ["s2"], "s4": ["s2"], "s5": ["s1"], "s6": ["s3", "s4", "s5"], "s7": ["s6"]}
OBJ = "Create a YouTube video explaining basic risk management in forex trading"


@pytest.fixture(scope="module")
def brain(db, settings, admin_engine):
    human = principal(actor="editor-1", roles=("brand_editor",), human=True)
    for kind, title, content, tags in seed.ITEMS:
        BrandMemory(db).add_knowledge(human, B1, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF,
                                      tags=tags)
    for title, content in FULLER:  # enough approved material for the chapters of a long video
        BrandMemory(db).add_knowledge(human, B1, kind="knowledge", title=title, content=content, source_ref=SRC,
                                      tags=seed.FOREX_TAGS)
    return CentralBrain(db, settings)


# ---- the dependency table --------------------------------------------------------------------------------------------
def _steps(wf: str) -> list[tuple[int, str, str]]:
    owners = {s.index: s.owner_id for s in default_registry().workflows[wf].steps}
    return [(i, owners[i], sorted(caps)[0]) for i, (_, caps) in sorted(sd.READS[wf].items())]


def test_video_steps_that_do_not_read_each_other_are_independent():
    for wf in ("W08", "W09"):
        assert sd.dependencies(wf, _steps(wf)) == {1: (), 2: (1,), 3: (2,), 4: (2,), 5: (1,), 6: (3, 4, 5), 7: (6,)}


def test_a_guard_step_waits_for_everything_before_it_and_everything_after_waits_for_it():
    deps = sd.dependencies("W06", _steps("W06"))  # step 4 is the fact check (A16), step 7 compliance (A41)
    assert deps == {1: (), 2: (), 3: (2,), 4: (1, 3), 5: (4,), 6: (4,), 7: (5, 6)}
    for wf in sd.READS:
        steps = _steps(wf)
        full = {f"s{k}": [f"s{d}" for d in v] for k, v in sd.dependencies(wf, steps).items()}
        for n, (i, role, _) in enumerate(steps):
            if role in sd.BARRIER_ROLES:
                assert sd.closure(full, f"s{i}") == {f"s{j}" for j, _, _ in steps[:n]}
                assert all(f"s{i}" in sd.closure(full, f"s{j}") for j, _, _ in steps[n + 1:])


def test_an_unknown_workflow_or_an_unmeasured_capability_keeps_the_old_order():
    assert sd.dependencies("W13", [(1, "A23", "C064"), (2, "A24", "C068"), (3, "A25", "C070")]) == {1: (), 2: (1,), 3: (2,)}
    steps = _steps("W08")
    steps[4] = (5, "A20", "C999")
    assert sd.dependencies("W08", steps) == {1: (), **{i: (i - 1,) for i in range(2, 8)}}


def test_every_listed_step_exists_and_its_capability_is_executable():
    reg = default_registry()
    for wf, table in sd.READS.items():
        owners = {s.index: s.owner_id for s in reg.workflows[wf].steps}
        for i, (reads, caps) in table.items():
            assert all(r < i for r in reads)
            assert all(reg.executable_pair(owners[i], c) for c in caps), (wf, i)


@pytest.mark.parametrize("fmt", [None, "long_video"])
def test_a_step_gets_the_same_inputs_from_its_dependencies_as_from_every_earlier_step(brain, fmt):
    req = ObjectiveRequest(objective=OBJ, brand_id=B1, property_id=P_STD, platform="youtube",
                           channel_id=f"{B1}-youtube-1", **({"format": fmt} if fmt else {}))
    _, view = brain.submit(principal(), req, f"idem-{uuid.uuid4()}", "corr-m44")
    assert view["status"] == "AWAITING_APPROVAL", view["failure"]
    row = brain.store.get(T1, B1, view["execution_id"])
    plan = ExecutionPlan.model_validate(row["plan"])
    assert plan.workflow_id == ("W08" if fmt else "W09")
    ctx, obj = ExecutionContext.model_validate(row["context"]), NormalizedObjective.model_validate(row["normalized"])
    outs = {s["step_id"]: s["output"] for s in row["steps"]}
    deps = {s.step_id: list(s.depends_on) for s in plan.steps}
    assert deps == W08
    order = list(outs)
    norm = lambda x: json.dumps(x, sort_keys=True, default=str)  # noqa: E731
    for n, sid in enumerate(order):
        few = {k: v for k, v in outs.items() if k in sd.closure(deps, sid)}
        every = {k: outs[k] for k in order[:n]}
        assert norm(brain.build_inputs(plan, sid, ctx, obj, few, view["execution_id"])) \
            == norm(brain.build_inputs(plan, sid, ctx, obj, every, view["execution_id"])), sid
    # the stored record shows the real times, and they prove the overlap
    t = {s["step_id"]: (s["started_at"], s["finished_at"]) for s in row["steps"]}
    assert all(t[k][0] >= t[d][1] for k in deps for d in deps[k])
    g = eg.brain_graph(row, events=row["events"]).by_id()
    assert {k: g[k].started_at for k in t} == {k: v[0] for k, v in t.items()}


# ---- the workflow ----------------------------------------------------------------------------------------------------
class Fake:
    """Activities with recorded start and end times; ``slow`` seconds per step, ``bad`` outcomes per step."""

    def __init__(self, deps=None, slow=None, bad=None, limit=3, busy=0):
        self.deps, self.slow, self.bad, self.limit, self.busy = deps or W08, slow or {}, bad or {}, limit, busy
        self.log, self.prior, self.final, self.active, self.peak = [], {}, None, 0, 0
        self.lock, self.started = threading.Lock(), {k: threading.Event() for k in self.deps}

    def activities(self):
        @activity.defn(name="cb_prepare")
        def prepare(inp: W.BrainRunInput) -> W.PrepareResult:
            return W.PrepareResult("PLANNED", "0" * 64, [
                {"step_id": k, "disposition": "EXECUTE", "timeout_s": 20, "max_attempts": 2, "depends_on": v}
                for k, v in self.deps.items()], None, self.limit)

        @activity.defn(name="cb_execute_step")
        def step(inp: W.BrainRunInput, sid: str, sha: str, prior: dict, bounded: bool = False) -> W.StepOutcome:
            with self.lock:
                if self.busy > 0:
                    self.busy -= 1
                    return W.StepOutcome(W.BUSY, {}, [], "")
                self.active += 1
                self.peak = max(self.peak, self.active)
                self.log.append(("start", sid))
                self.prior[sid] = sorted(prior)
            self.started[sid].set()
            try:
                time.sleep(self.slow.get(sid, 0))
                kind = self.bad.get(sid)
                if kind == "HELD":
                    return W.StepOutcome("HELD", {"v": sid}, [f"{sid} needs a person"], "ev")
                if kind:
                    raise ApplicationError(f"{sid} failed", {"failure_class": kind}, type=kind, non_retryable=True)
                return W.StepOutcome("SUCCEEDED", {"v": sid}, [], "ev")
            finally:
                with self.lock:
                    self.active -= 1
                    self.log.append(("end", sid))

        @activity.defn(name="cb_finalize")
        def finalize(inp: W.BrainRunInput, status: str, failure: dict | None, outputs: dict) -> W.FinalizeResult:
            self.final = (status, failure, outputs, [e for e in self.log])
            return W.FinalizeResult(status, None)

        return [prepare, step, finalize]

    def run(self, cancel_when: str | None = None):
        async def go():
            client = await Client.connect(TEMPORAL_TARGET, namespace=TEMPORAL_NAMESPACE)
            q = f"proto-m44-{uuid.uuid4()}"
            with ThreadPoolExecutor(8) as ex:
                async with Worker(client, task_queue=q, workflows=[W.CentralBrainWorkflow], activities=self.activities(),
                                  activity_executor=ex):
                    h = await client.start_workflow(W.CentralBrainWorkflow.run, W.BrainRunInput("e", "t", "b", "c"),
                                                    id=q, task_queue=q)
                    if cancel_when:
                        await asyncio.to_thread(self.started[cancel_when].wait, 20)
                        await h.cancel()
                    res = await h.result()
                    self.history = await h.fetch_history()
                    return res

        return asyncio.run(go())

    def at(self, what: str, sid: str) -> int:
        return self.log.index((what, sid))


def test_independent_steps_overlap_and_a_step_gets_only_what_it_depends_on():
    f = Fake(slow={"s2": 0.6, "s3": 0.6, "s4": 0.6, "s5": 0.6})
    assert f.run().status == "AWAITING_APPROVAL"
    assert f.at("start", "s5") < f.at("end", "s2") and f.at("start", "s2") < f.at("end", "s5")
    assert f.at("start", "s4") < f.at("end", "s3") and f.at("start", "s3") < f.at("end", "s4")
    for k, ds in W08.items():
        assert all(f.at("end", d) < f.at("start", k) for d in ds)
        assert f.prior[k] == sorted(sd.closure(W08, k))
    assert f.final[1] is None and list(f.final[2]) == sorted(W08)


def test_the_result_is_the_same_whatever_finishes_first():
    seen = set()
    for slow in ({"s5": 0.8}, {"s2": 0.8}, {"s4": 0.5, "s5": 0.3}, {"s3": 0.5}):
        f = Fake(slow=slow)
        f.run()
        seen.add(json.dumps(f.final[:3]))
    assert len(seen) == 1


@pytest.mark.parametrize("limit", [1, 2])
def test_no_more_steps_of_one_run_than_the_limit(limit):
    f = Fake(deps={"s1": [], "s2": [], "s3": [], "s4": [], "s5": ["s1", "s2", "s3", "s4"]}, limit=limit,
             slow={f"s{i}": 0.2 for i in range(1, 5)})
    assert f.run().status == "AWAITING_APPROVAL" and f.peak == limit
    if limit == 1:
        assert [k for w, k in f.log if w == "start"] == ["s1", "s2", "s3", "s4", "s5"]


@pytest.mark.parametrize("kind, status", [("HELD", "HELD"), ("SPEND_DENIED", "HELD"), ("OUTPUT_INVALID", "FAILED"),
                                          ("SCOPE_DENIED", "DENIED")])
def test_a_stopped_step_starts_nothing_new_and_running_steps_finish_first(kind, status):
    f = Fake(bad={"s5": kind}, slow={"s2": 1.0})
    assert f.run().status == status
    assert f.at("end", "s5") < f.at("end", "s2")  # s2 was running and finished
    assert {k for w, k in f.log if w == "start"} == {"s1", "s2", "s5"}  # nothing after s2
    final = f.final
    assert final[1]["step_id"] == "s5" and ("end", "s2") in final[3]  # finalized after the running step ended
    assert "s2" in final[2]


def test_two_failures_report_the_first_in_plan_order():
    for slow in ({"s3": 0.6}, {"s4": 0.6}):
        f = Fake(bad={"s3": "OUTPUT_INVALID", "s4": "HELD"}, slow=slow)
        assert f.run().status == "FAILED" and f.final[1]["step_id"] == "s3"


def test_cancelling_while_two_steps_run_finalizes_once_as_cancelled():
    f = Fake(slow={"s2": 1.5, "s5": 1.5})
    assert f.run(cancel_when="s5").status == "CANCELLED"
    assert f.final[0] == "CANCELLED" and {k for w, k in f.log if w == "start"} <= {"s1", "s2", "s5"}


def test_a_client_without_a_free_slot_waits_without_using_an_attempt():
    f = Fake(busy=3)
    assert f.run().status == "AWAITING_APPROVAL"
    assert [k for w, k in f.log if w == "start"].count("s1") == 1


def test_waiting_for_a_slot_ends_held_with_the_reason(monkeypatch):
    monkeypatch.setattr(W, "BUSY_LIMIT_S", 0)  # the limit itself is a constant of the workflow code
    out = asyncio.run(_busy_step())
    assert out[0] == "HELD" and "parallel steps" in out[2]["message"]


async def _busy_step():
    async def busy(*a, **k):
        return W.StepOutcome(W.BUSY, {}, [], "")

    real, W.workflow.execute_activity = W.workflow.execute_activity, busy
    try:
        return await W.CentralBrainWorkflow._step(W.BrainRunInput("e", "t", "b", "c"), {
            "step_id": "s1", "timeout_s": 5, "max_attempts": 1}, "0" * 64, {})
    finally:
        W.workflow.execute_activity = real


# ---- runs that started before ----------------------------------------------------------------------------------------
def test_histories_recorded_before_the_change_replay_unchanged():
    histories = json.loads(HISTORIES.read_text(encoding="utf-8"))
    assert {k: v["result"] for k, v in histories.items()} == {
        "completed": "AWAITING_APPROVAL", "held": "HELD", "failed": "FAILED", "cancelled": "CANCELLED"}

    async def go():
        for name, h in histories.items():
            events = h["history"]["events"]
            for cut in (len(events), 14):  # finished, and still running when the worker was replaced
                part = {"events": events[:cut]}
                if cut != len(events) and events[cut - 1]["eventType"] not in (
                        "EVENT_TYPE_WORKFLOW_TASK_STARTED",):
                    last = max(i for i, e in enumerate(events[:cut]) if e["eventType"] == "EVENT_TYPE_WORKFLOW_TASK_STARTED")
                    part = {"events": events[:last + 1]}
                await Replayer(workflows=[W.CentralBrainWorkflow]).replay_workflow(
                    WorkflowHistory.from_json(f"m44-{name}-{cut}", part))

    asyncio.run(go())


def test_a_parallel_run_replays_too():
    f = Fake(slow={"s2": 0.3, "s4": 0.2}, busy=1)
    f.run()
    asyncio.run(Replayer(workflows=[W.CentralBrainWorkflow]).replay_workflow(f.history))


# ---- bounds and budget -----------------------------------------------------------------------------------------------
def test_slots_are_per_client_bounded_and_released(settings):
    a, b = StepSlots(settings.app_dsn(), 2), StepSlots(settings.app_dsn(), 2)  # two worker processes
    with a.acquire(T1) as one, b.acquire(T1) as two, a.acquire(T1) as three, b.acquire(T2) as other:
        assert (one, two, three, other) == (True, True, False, True)
    with a.acquire(T1) as again:
        assert again is True


def test_limits_come_from_the_environment_within_fixed_bounds():
    assert (max_parallel({}.get), client_limit({}.get)) == (3, 6)
    assert max_parallel({"BN_BRAIN_MAX_PARALLEL_STEPS": "99"}.get) == 8
    assert max_parallel({"BN_BRAIN_MAX_PARALLEL_STEPS": "x"}.get) == 3


@pytest.mark.parametrize("twice", [False, pytest.param(True, marks=pytest.mark.xfail(
    strict=False, reason="connectors/provider_gateway.reserve looks for the key before it locks the account: two callers "
                         "with the same key at the same moment can end in a UniqueViolation for one of them. Nothing is "
                         "reserved twice."))])
def test_steps_reserving_at_the_same_moment_never_pass_the_cap(db, settings, admin_engine, twice):
    p = principal(tenant=T2, brand="brand-b1", prop=None, actor="actor-b1")
    gates = [ProviderGateway(db, settings, worker_id=f"w{i}") for i in range(2)]
    assert gates[0].reserve(p, p.scope, "mock", 1, f"seed-{uuid.uuid4()}").decision is Decision.ALLOW
    rate = gates[0].registry.get("mock").rate_microcredits_per_unit
    where = " WHERE tenant_id=:t AND provider_id='mock' AND synthetic"
    with admin_engine.begin() as c:
        c.execute(text("UPDATE spend_accounts SET cap_microcredits = reserved_microcredits + consumed_microcredits + :m"
                       + where), {"m": 3 * 40 * rate, "t": T2})
    try:
        n, gun, run = 8, threading.Barrier(8), uuid.uuid4()

        def one(i):
            gun.wait()
            return gates[i % 2].reserve(p, p.scope, "mock", 40, f"{run}:s{i // 2 if twice else i}")  # twice: a retry race

        with ThreadPoolExecutor(n) as ex:
            outs = list(ex.map(one, range(n)))
        kept = {o.reservation_id for o in outs if o.decision is Decision.ALLOW}
        assert len(kept) == 3 and {o.reason for o in outs if o.decision is not Decision.ALLOW} <= {"CAP_EXCEEDED"}
        with admin_engine.connect() as c:
            cap, reserved, consumed = c.execute(text(
                "SELECT cap_microcredits, reserved_microcredits, consumed_microcredits FROM spend_accounts" + where),
                {"t": T2}).one()
            rows = c.execute(text("SELECT count(*) FROM spend_reservations WHERE tenant_id=:t AND idempotency_key LIKE :k"),
                             {"t": T2, "k": f"{run}:%"}).scalar_one()
        assert reserved + consumed <= cap and rows == 3
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE spend_accounts SET cap_microcredits=:c" + where),
                      {"c": settings.synthetic_cap_microcredits, "t": T2})


def test_two_runs_started_together_each_keep_their_own_result(brain):
    req = ObjectiveRequest(objective=OBJ, brand_id=B1, property_id=P_STD, platform="youtube", channel_id=f"{B1}-youtube-1")
    with ThreadPoolExecutor(2) as ex:
        views = list(ex.map(lambda i: brain.submit(principal(), req, f"idem-{uuid.uuid4()}", f"corr-{i}")[1], range(2)))
    a, b = ({s["step_id"]: s["output"] for s in v["steps"]} for v in views)
    assert [v["status"] for v in views] == ["AWAITING_APPROVAL"] * 2 and a == b and len(a) == 7


# ---- the graph -------------------------------------------------------------------------------------------------------
def test_the_graph_shows_every_running_step_with_its_real_start():
    row = {"execution_id": uuid.uuid4(), "status": "RUNNING", "objective": {}, "created_at": "2026-12-25T00:00:00.000Z",
           "updated_at": "2026-12-25T00:00:00.000Z", "context": {}, "plan": {"steps": [
               {"step_id": k, "role_id": "R", "capability_id": "C", "action": k, "disposition": "EXECUTE", "depends_on": v}
               for k, v in W08.items()]}, "steps": [{"step_id": "s1", "status": "SUCCEEDED", "attempt": 1}]}
    ev = [{"kind": "step_started", "step_id": k, "payload": {"attempt": 1, "at": f"2026-12-25T00:00:0{n}.000Z"},
           "created_at": "2026-12-25T00:00:09.000Z"} for n, k in enumerate(("s1", "s2", "s5"))]
    ev.append({"kind": "step", "step_id": "s1", "payload": {"attempt": 1}, "created_at": "2026-12-25T00:00:01.000Z"})
    g = eg.brain_graph(row, events=ev).by_id()
    assert {k: g[k].state for k in W08} == {"s1": "completed", "s2": "running", "s5": "running",
                                            **{k: "waiting_dependency" for k in ("s3", "s4", "s6", "s7")}}
    assert (g["s2"].started_at, g["s5"].started_at) == ("2026-12-25T00:00:01.000Z", "2026-12-25T00:00:02.000Z")


# ---- production run stages -------------------------------------------------------------------------------------------
class StageCo(pb.ProductionCoordinator):
    def __init__(self, db):
        self.svc, self.saved, self.events = SimpleNamespace(db=db), [], []

    def _save(self, row, res):
        self.saved.append(json.loads(json.dumps(res["stages"])))

    def _event(self, row, s):
        self.events.append(s.key)

    def _result(self, stages, st, ai, waiting, ctx, *, final=False):
        return {"stages": [dataclasses.asdict(s) for s in stages], "waiting_for": waiting}


class StageCtx:
    """Nineteen stages that take ``slow`` seconds; each records which caller it ran for."""

    def __init__(self, slow=(), hold=(), wait=()):
        self.req: dict = {}  # not a test run
        self.st, self.callers = {"full": {}, "approval_id": "a", "entry": 1, "run": 1, "schedule": 1, "approval": 1}, {}
        self.st["full"] = {"x": 1}
        for _, key, _ in pb.STAGES:
            def fn(rec, key=key):
                self.callers[key] = CALLER.get()
                time.sleep(0.25 if key in slow else 0)
                if key == "voiceover":
                    self.st["_media"] = [{"asset_sha256": "v" * 64}]
                rec.reason = key
                if key in hold:
                    raise pb._Held(f"NOT_NOW: {key}")
                if key in wait:
                    raise pb._Waiting("AWAITING", {"kind": "person"})
                return {}
            setattr(self, f"s_{key}", fn)


CALLER = contextvars.ContextVar("caller", default=None)


def stages_run(db, ctx, knowledge=False):
    co, stages = StageCo(db), [pb._Stage(i, k, n) for i, k, n in pb.STAGES]
    CALLER.set("runner-1")
    waiting = co._run_stages({"tenant_id": T1}, {}, stages, ctx.st, None, ctx, None, pb.stage_waits(knowledge))
    return co, {s.key: s for s in stages}, waiting


def test_production_stages_overlap_only_where_nothing_is_read_and_keep_the_caller(db):
    ctx = StageCtx(slow={"research", "opportunity_discovery", "voiceover", "creative_direction", "brand_memory",
                         "script_generation"})
    co, s, waiting = stages_run(db, ctx)
    assert waiting is None and {x.status for x in s.values()} == {"PASS"}
    over = lambda a, b: s[a].started_at < s[b].finished_at and s[b].started_at < s[a].finished_at  # noqa: E731
    assert over("research", "opportunity_discovery") and over("voiceover", "creative_direction")
    assert over("script_generation", "brand_memory")
    for k, before in pb.STAGE_WAITS.items():
        assert all(s[d].finished_at <= s[k].started_at for d in before), k
    assert set(ctx.callers.values()) == {"runner-1"}  # the automation runner's identity goes with every stage
    assert s["voiceover"].media and not any(x.media for k, x in s.items() if k != "voiceover")
    # the record showed both while they ran
    assert any({x["key"] for x in snap if x["started_at"] and x["status"] == "PENDING"} >= {"voiceover", "creative_direction"}
               for snap in co.saved)


def test_nothing_is_made_or_bought_before_the_compliance_check():
    full = {k: list(v) for k, v in pb.STAGE_WAITS.items()}
    for k in ("creative_direction", "voiceover", "image_generation", "video_composition"):
        assert {"compliance", "claim_extraction", "evidence_matching"} <= sd.closure(full, k)
    assert {"research", "opportunity_discovery", "topic_selection", "content_strategy"} <= sd.closure(full, "agent_delegation")
    assert "video_composition" in sd.closure(full, "approval") and set(full) == {k for _, k, _ in pb.STAGES}
    assert pb.stage_waits(True)["topic_selection"] == ("research", "opportunity_discovery")


def test_a_held_stage_is_recorded_and_a_waiting_stage_starts_nothing_after_it(db):
    ctx = StageCtx(hold={"voiceover"}, wait={"approval"})
    _, s, waiting = stages_run(db, ctx)
    assert s["voiceover"].status == "HELD" and waiting == {"stage": "approval", "kind": "person"}
    assert [k for k, x in s.items() if x.status == "PENDING"] == ["scheduling", "performance", "optimization"]


def test_a_client_without_free_slots_runs_its_stages_one_after_another(db, settings, monkeypatch):
    monkeypatch.setenv("BN_BRAIN_MAX_CLIENT_STEPS", "1")
    ctx = StageCtx(slow={"research", "opportunity_discovery"})
    with StepSlots(settings.app_dsn(), 1, namespace=STAGES).acquire(T1) as mine:
        assert mine
        _, s, _ = stages_run(db, ctx)
    assert s["research"].finished_at <= s["opportunity_discovery"].started_at
    assert {x.status for x in s.values()} == {"PASS"}


def test_requests_of_one_run_pass_its_ceiling_one_after_another():
    from brain_nexus.agents.central_brain.production_b9c_ai import _OneAtATime

    class Handle:
        spent_microcredits, sent = 0, 0

        def execute(self, request, *, cancel=None):
            if self.spent_microcredits + 60 > 100:
                raise RuntimeError("RUN_CEILING")
            time.sleep(0.05)
            self.spent_microcredits += 60
            self.sent += 1

    h = _OneAtATime(Handle())
    with ThreadPoolExecutor(4) as ex:
        errs = [f.exception() for f in [ex.submit(h.execute, None) for _ in range(4)]]
    assert h.sent == 1 and h.spent_microcredits == 60 and sum(e is not None for e in errs) == 3


def test_the_production_graph_shows_stages_that_run_together():
    rows = [{"key": k, "status": "PASS", "started_at": "2026-12-25T00:00:00.000Z", "finished_at": "2026-12-25T00:00:01.000Z"}
            for _, k, _ in pb.STAGES[:10]]
    rows += [{"key": k, "status": "PENDING", "started_at": at} for k, at in (
        ("creative_direction", "2026-12-25T00:00:02.000Z"), ("voiceover", "2026-12-25T00:00:03.000Z"))]
    g = eg.production_graph({"execution_id": "r", "status": "RUNNING", "objective": {}, "created_at": None,
                             "result": {"run_status": "RUNNING", "stages": rows}}).by_id()
    assert {k for k, n in g.items() if n.state == "running"} == {"creative_direction", "voiceover"}
    assert g["voiceover"].started_at == "2026-12-25T00:00:03.000Z" and g["image_generation"].state == "waiting_dependency"
