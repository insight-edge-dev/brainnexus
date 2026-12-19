"""Sandbox implementations for W22 "Agent Factory and capacity scaling".

Trigger (spec): persistent backlog / deadline breach, capability gap, worker failure or an explicit expansion
request. Six (role, capability) handlers in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A63 Workload Intelligence Agent | O63 | capacity diagnosis |
| 2 | A61 Capability Architect | O61 | expansion proposal + alternatives |
| 3 | A62 Agent Builder | O62 | versioned agent candidate |
| 4 | A64 Agent Evaluation Agent | O64 | independent evaluation report |
| 5 | A65 Lifecycle Manager | O65 | deployment and scaling record |
| 6 | A45 Systems Operations Agent | C045 (W22 variant) | capacity and stability report |

Rules (deterministic code, never an LLM), from the W22 step gates, the exceptions ("short spike -> queue and
monitor; quota/RAM exhausted -> backpressure; failed scenario -> refuse production activation") and the
BUILD-O61..O65 entries:

* No count-based scaling without evidence: a scaling recommendation needs at least ``MIN_WINDOWS`` valid
  measured windows covering ``MIN_EVIDENCE_MINUTES``; it cites measured throughput and the bottleneck, and is
  bounded by the approved hard cap, the account quota (unknown quota: no growth), memory and a step limit.
* Prefer reuse; a role definition is not a running process: a capacity problem is solved with workers of the
  same role, never with a new role; a proposed role that an existing role already covers is a rejected
  duplicate. Unknown capabilities, tools, dependencies or workflows block the proposal (nothing is invented).
* No secret embedding or privilege escalation: tools outside the allowlist of the reused capabilities' owners
  are denied; credentials, production access, wider memory scope or authority above the owners' are refused.
* The evaluation is independent of the builder and the proposer, works on the immutable candidate hash with
  fixtures only, and refuses (HELD) a candidate with any critical defect.
* Lifecycle: scale-up/down hysteresis, cool-down, hard caps and quotas; a human approves every change, and a
  new role or expanded authority additionally needs L3/L4 designated approval outside the sandbox.
* Nothing is activated: the pinned registry, the sandbox execution policy and the worker pools are never
  changed by a run, no worker is spawned, the budget stays mock-only with a real cap of 0.

Thresholds below are sandbox planning configuration, not measured properties of any production system.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import (
    FACTORY_CAPABILITY_TRIGGERS,
    FACTORY_CAPACITY_TRIGGERS,
    CapacityLimitsIn,
    FactoryTargetIn,
    ResultStatus,
    RoleProposalIn,
    WorkloadSampleIn,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry, Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

MIN_WINDOWS = 3  # valid measured windows needed before any scaling recommendation
MIN_EVIDENCE_MINUTES = 60
SUSTAIN_WINDOWS = 3  # saturation must hold for the last N windows to count as sustained
SATURATION = 0.9  # utilization at or above which a window is saturated
TARGET_UTILIZATION = 0.75  # sizing target after a change
SCALE_UP_AT = 0.85  # hysteresis band: scale up only at or above ...
SCALE_DOWN_AT = 0.30  # ... and scale down only at or below
DRAIN_HOURS = 1.0  # the existing backlog is sized to drain within this horizon
FAILURE_RATE_LIMIT = 0.2  # above this share of failed tasks the problem is worker failure, not capacity
MAX_QUEUE_HOURS = 2.0  # back-pressure: queue depth beyond this many hours of capacity is deferred
SANDBOX_MAX_WORKERS = 16  # sandbox envelope ceiling for any one pool (never raised by a run)
FACTORY_CAPABILITIES = frozenset({"O61", "O62", "O63", "O64", "O65"})
SECRET_LIKE = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|AKIA[0-9A-Z]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
                         r"\b(?:password|passwd|api[_-]?key|secret|bearer|token)\s*[:=]\s*\S+)", re.IGNORECASE)
W22_GATES = ("No count-based scaling without evidence; account quotas honored.",
             "Prefer reuse; role definitions != running processes.",
             "No secret embedding or privilege escalation.",
             "No production credentials, side effects or unsafe publishing.",
             "Scale-up/down hysteresis; cool-down; hard concurrency and quotas; human approval for new role / "
             "expanded authority.",
             "No indefinite worker spawning; no unbounded budget or unconstrained recursive creation.")
NOT_A_CLAIM = "Sandbox projection from caller-supplied telemetry: not a production capacity claim."


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _r(x: float | None, n: int = 3) -> float | None:
    return None if x is None else round(x, n)


def authority_level(authority: str) -> int:
    """The role's own L-level from its registry authority text (``L3 decisions ...`` -> 3, ``Independent L1/L2
    ...`` -> 2). Levels named later in the text (``L4 approval for ...``) are someone else's; none -> 0."""
    m = re.match(r"^(?:Independent\s+)?L([0-4])(?:/L([0-4]))?\b", authority.strip())
    return max(int(x) for x in m.groups() if x) if m else 0


def secret_like(texts: Iterable[str]) -> bool:
    return any(SECRET_LIKE.search(t or "") for t in texts)


# ---- registry view (read-only data handed to the handlers) -------------------------------------------
class RoleRef(SkillModel):
    id: str
    name: str
    department: str
    authority: str
    allowed_tools: tuple[str, ...]
    owned_capabilities: tuple[str, ...]
    dependencies: tuple[str, ...]
    workflow_references: tuple[str, ...]
    manifest_version: str | None


class CapabilityRef(SkillModel):
    id: str
    name: str
    owner_id: str
    platform: str
    workflows: tuple[str, ...]


class RegistryView(SkillModel):
    registry_sha256: str
    execution_policy_sha256: str
    roles: tuple[RoleRef, ...]
    capabilities: tuple[CapabilityRef, ...]
    workflow_ids: tuple[str, ...]
    executable_pairs: tuple[tuple[str, str], ...]


def execution_policy_sha256(authorized: Iterable[tuple[str, str]]) -> str:
    return _sha(sorted([list(k) for k in authorized]))


def registry_view(reg: CentralRegistry) -> RegistryView:
    """A read-only copy of what the factory may consult. Handlers never see (or touch) the live registry."""
    by_cap: dict[str, set[str]] = {}
    for _r_, c, w in reg.mappings:
        by_cap.setdefault(c, set()).add(w)
    return RegistryView(
        registry_sha256=reg.sha256, execution_policy_sha256=execution_policy_sha256(reg.authorized),
        roles=tuple(RoleRef(id=a.id, name=a.name, department=a.department, authority=a.authority,
                            allowed_tools=a.allowed_tools, owned_capabilities=a.owned_capabilities,
                            dependencies=a.dependencies, workflow_references=a.workflow_references,
                            manifest_version=a.manifest_version) for a in reg.agents.values()),
        capabilities=tuple(CapabilityRef(id=c.id, name=c.name, owner_id=c.owner_id, platform=c.platform,
                                         workflows=tuple(sorted(by_cap.get(c.id, ())))) for c in reg.capabilities.values()),
        workflow_ids=tuple(sorted(reg.workflows)),
        executable_pairs=tuple(sorted(k for k in reg.impls if reg.executable_pair(*k))))


# ---- 1. A63 / O63 capacity diagnosis -------------------------------------------------------------------
class DiagnosisInput(SkillModel):
    trigger: Literal["persistent_backlog", "deadline_breach", "capability_gap", "worker_failure", "expansion_request"]
    target_role: RoleRef
    samples: tuple[WorkloadSampleIn, ...] = ()
    limits: CapacityLimitsIn
    as_of: str


class Measured(SkillModel):
    windows: int
    minutes: int
    first_window_start: str | None
    last_window_end: str | None
    arrivals_per_hour_mean: float | None
    arrivals_per_hour_recent: float | None
    arrivals_per_hour_peak: float | None
    throughput_per_hour: float | None
    service_rate_per_worker_hour: float | None
    service_rate_source: Literal["measured", "benchmark", "unknown"]
    utilization_mean: float | None
    utilization_recent: float | None
    utilization_peak: float | None
    backlog_start: int | None
    backlog_end: int | None
    queue_age_minutes: float | None
    sla_misses: int
    failure_rate: float | None
    quota_denials: int
    memory_peak_pct: float | None


class Recommendation(SkillModel):
    action: Literal["scale_up", "scale_down", "hold_current", "queue_and_monitor", "backpressure",
                    "replace_failed_workers", "fix_dependency", "hold_no_evidence", "not_capacity"]
    current_workers: int
    recommended_workers: int
    required_workers: int | None
    bounds: dict[str, int | None]
    binding_constraint: str | None
    reason: str


class DiagnosisOutput(SkillModel):
    diagnosis_id: str
    trigger: str
    target_role_id: str
    target_role_name: str
    windows: tuple[dict[str, Any], ...]
    rejected_windows: tuple[dict[str, str], ...]
    measured: Measured
    load_pattern: Literal["sustained_saturation", "short_spike", "under_utilized", "normal", "not_measured"]
    bottleneck: Literal["compute", "account_quota", "memory", "worker_failure", "downstream_or_data", "none",
                        "insufficient_evidence", "not_assessed"]
    evidence_ok: bool
    recommendation: Recommendation
    simulation: dict[str, float | int | None]
    cooldown: dict[str, Any]
    role_vs_workers: dict[str, Any]
    gates: tuple[str, ...]
    diagnosis_sha256: str


HELD_ACTIONS = {
    "queue_and_monitor": "short spike: queue and monitor; no worker is added for a transient peak",
    "backpressure": "quota or memory limit reached: back-pressure; no scale-up (a higher limit needs authorization)",
    "hold_no_evidence": (f"no count-based scaling without evidence: at least {MIN_WINDOWS} valid windows covering "
                         f"{MIN_EVIDENCE_MINUTES} minutes are needed"),
    "replace_failed_workers": ("worker failures dominate: replace failed workers within the current count and let "
                               "stale leases be reclaimed; no growth"),
    "fix_dependency": "SLA misses without saturation: a downstream or data dependency, not compute; no scaling",
    "hold_current": "load fits the current pool: no change",
}


def capacity_diagnosis(rt: StepRuntime, inp: DiagnosisInput) -> HandlerResult:
    """Identify the bottleneck and load pattern from measured windows; recommend a bounded worker count."""
    rt.use_tool("queue telemetry")
    rt.use_tool("capacity simulation")
    rt.use_tool("benchmark registry")
    now, lim = _ts(inp.as_of), inp.limits
    rejected: list[dict[str, str]] = []
    valid: list[tuple[str, WorkloadSampleIn, datetime, datetime]] = []
    prev_end: datetime | None = None
    prev_backlog: int | None = None
    for i, s in enumerate(sorted(inp.samples, key=lambda x: _ts(x.window_start)), start=1):
        start = _ts(s.window_start)
        end = start + timedelta(minutes=s.minutes)
        why = None
        if end > now:
            why = "window ends in the future"
        elif prev_end is not None and start < prev_end:
            why = "window overlaps the previous window"
        elif s.workers == 0 and s.completed > 0:
            why = "work completed with no workers"
        elif prev_backlog is not None and s.completed + s.failed > s.arrivals + prev_backlog:
            why = "more work finished than was queued"
        if why:
            rejected.append({"window": f"w{i}", "window_start": s.window_start, "reason": why})
            continue
        valid.append((f"w{i}", s, start, end))
        prev_end, prev_backlog = end, s.backlog_end
    minutes = sum(s.minutes for _, s, _, _ in valid)
    evidence_ok = len(valid) >= MIN_WINDOWS and minutes >= MIN_EVIDENCE_MINUTES
    busy = [s for _, s, _, _ in valid if s.backlog_end > 0 and s.workers > 0]  # never idle: capacity is visible
    worker_hours = sum(s.workers * s.minutes / 60 for s in busy)
    if busy and worker_hours > 0 and sum(s.completed for s in busy) > 0:
        mu: float | None = sum(s.completed for s in busy) / worker_hours
        mu_src: Literal["measured", "benchmark", "unknown"] = "measured"
    elif lim.benchmark_tasks_per_worker_hour:
        mu, mu_src = lim.benchmark_tasks_per_worker_hour, "benchmark"
    else:
        mu, mu_src = None, "unknown"
    rows: list[dict[str, Any]] = []
    lam: list[float] = []
    rho: list[float | None] = []
    sat: list[bool] = []
    last_backlog: int | None = None
    for sid, s, start, _end in valid:
        lam_i = s.arrivals * 60 / s.minutes
        rho_i = lam_i / (s.workers * mu) if mu and s.workers > 0 else None
        growing = last_backlog is not None and s.backlog_end > last_backlog
        sat_i = growing or (rho_i is not None and rho_i >= SATURATION)
        lam.append(lam_i)
        rho.append(rho_i)
        sat.append(sat_i)
        rows.append({"window": sid, "window_start": s.window_start, "minutes": s.minutes, "workers": s.workers,
                     "arrivals_per_hour": _r(lam_i, 2), "completed": s.completed, "failed": s.failed,
                     "backlog_end": s.backlog_end, "utilization": _r(rho_i), "saturated": sat_i})
        last_backlog = s.backlog_end
    samples = [s for _, s, _, _ in valid]
    recent = samples[-SUSTAIN_WINDOWS:]
    sustained = (len(samples) >= SUSTAIN_WINDOWS and all(sat[-SUSTAIN_WINDOWS:])
                 and recent[-1].backlog_end > 0 and recent[-1].backlog_end >= recent[0].backlog_end)
    rho_known = [x for x in rho if x is not None]
    lam_recent = sum(lam[-SUSTAIN_WINDOWS:]) / len(lam[-SUSTAIN_WINDOWS:]) if lam else None
    rho_recent = [x for x in rho[-SUSTAIN_WINDOWS:] if x is not None]
    if not samples:
        pattern: str = "not_measured"
    elif sustained:
        pattern = "sustained_saturation"
    elif any(sat):
        pattern = "short_spike"
    elif rho_known and len(rho_known) == len(rho) and max(rho_known) <= SCALE_DOWN_AT and samples[-1].backlog_end == 0:
        pattern = "under_utilized"
    else:
        pattern = "normal"
    done = sum(s.completed + s.failed for s in samples)
    failure_rate = sum(s.failed for s in samples) / done if done else None
    quota_denials = sum(s.quota_denials for s in samples)
    quota_hit = quota_denials > 0 or bool(lim.account_quota_per_hour and lam_recent is not None
                                          and lam_recent > lim.account_quota_per_hour)
    mem = [s.memory_peak_pct for s in samples if s.memory_peak_pct is not None]
    mem_peak = max(mem) if mem else None
    memory_hit = mem_peak is not None and mem_peak >= lim.memory_ceiling_pct
    sla = sum(s.sla_misses for s in samples)
    capability_trigger = inp.trigger in FACTORY_CAPABILITY_TRIGGERS
    if not samples and capability_trigger:
        bottleneck: str = "not_assessed"
    elif not evidence_ok:
        bottleneck = "insufficient_evidence"
    elif failure_rate is not None and failure_rate >= FAILURE_RATE_LIMIT:
        bottleneck = "worker_failure"
    elif quota_hit:
        bottleneck = "account_quota"
    elif memory_hit:
        bottleneck = "memory"
    elif pattern == "sustained_saturation":
        bottleneck = "compute"
    elif sla > 0 and pattern in ("normal", "under_utilized"):
        bottleneck = "downstream_or_data"
    else:
        bottleneck = "none"
    cur = lim.current_workers
    quota_bound = (math.floor(lim.account_quota_per_hour / mu) if lim.account_quota_per_hour and mu
                   else cur)  # unknown quota (or rate): no growth beyond the current pool
    bounds: dict[str, int | None] = {
        "approved_max_workers": lim.max_workers, "sandbox_max_workers": SANDBOX_MAX_WORKERS,
        "quota_bound": quota_bound, "memory_bound": math.floor(lim.memory_ceiling_pct / lim.memory_per_worker_pct),
        "step_bound": max(cur + 1, cur * 2)}
    required: int | None = None
    binding: str | None = None
    rec_n = cur
    if bottleneck == "compute" and mu and lam_recent is not None:
        required = math.ceil((lam_recent + samples[-1].backlog_end / DRAIN_HOURS) / (mu * TARGET_UTILIZATION))
        cap_name, cap_val = min(((k, v) for k, v in bounds.items() if v is not None), key=lambda kv: kv[1])
        rec_n = min(required, cap_val)
        binding = cap_name if cap_val < required else None
        if rec_n > cur:
            action = "scale_up"
            reason = (f"sustained saturation: {round(lam_recent, 1)} arrivals/h vs {round(cur * mu, 1)} tasks/h "
                      f"capacity ({cur} workers x {round(mu, 2)}/h, {mu_src}); backlog {samples[-1].backlog_end}")
        elif binding:
            rec_n, action = cur, "backpressure"
            reason = f"{binding} stops growth at {cur} workers: back-pressure; a higher limit needs authorization"
        else:
            rec_n, action, reason = cur, "queue_and_monitor", "the sized pool is not larger than the current one"
    elif bottleneck == "none" and pattern == "under_utilized" and mu:
        lam_mean = sum(lam) / len(lam)
        required = max(1, math.ceil(lam_mean / (mu * TARGET_UTILIZATION)))
        rec_n = max(required, math.ceil(cur / 2))  # at most halve per change: drain gradually
        action = "scale_down" if rec_n < cur else "hold_current"
        reason = (f"utilization at most {round(max(rho_known), 3)} in every window and no backlog"
                  + (": scale down after draining in-flight work" if rec_n < cur else ": already minimal"))
    elif bottleneck == "not_assessed":
        action, reason = "not_capacity", "no workload windows supplied: a capability question, not a capacity one"
    elif capability_trigger and bottleneck in ("none", "insufficient_evidence"):
        action, reason = "not_capacity", f"{inp.trigger}: capacity is not the deciding question ({bottleneck})"
    else:
        action = {"insufficient_evidence": "hold_no_evidence", "worker_failure": "replace_failed_workers",
                  "account_quota": "backpressure", "memory": "backpressure",
                  "downstream_or_data": "fix_dependency"}.get(bottleneck)
        if action is None:
            action = "queue_and_monitor" if pattern == "short_spike" else "hold_current"
        reason = HELD_ACTIONS[action]
    sim: dict[str, float | int | None] = {"workers": rec_n, "projected_utilization": None,
                                          "projected_drain_minutes": None,
                                          "projected_memory_pct": _r(rec_n * lim.memory_per_worker_pct, 1)}
    if mu and lam_recent is not None:
        cap = rec_n * mu
        sim["projected_utilization"] = _r(lam_recent / cap)
        backlog = samples[-1].backlog_end
        sim["projected_drain_minutes"] = (_r(backlog / (cap - lam_recent) * 60, 1) if cap > lam_recent
                                          else (0.0 if backlog == 0 else None))
    last_change = _ts(lim.last_scale_change_at) if lim.last_scale_change_at else None
    until = last_change + timedelta(minutes=lim.cooldown_minutes) if last_change else None
    throughput = (sum(s.completed for s in samples) * 60 / minutes) if minutes else None
    measured = Measured(
        windows=len(samples), minutes=minutes, first_window_start=valid[0][1].window_start if valid else None,
        last_window_end=_iso(valid[-1][3]) if valid else None,
        arrivals_per_hour_mean=_r(sum(lam) / len(lam), 2) if lam else None,
        arrivals_per_hour_recent=_r(lam_recent, 2), arrivals_per_hour_peak=_r(max(lam), 2) if lam else None,
        throughput_per_hour=_r(throughput, 2), service_rate_per_worker_hour=_r(mu, 3), service_rate_source=mu_src,
        utilization_mean=_r(sum(rho_known) / len(rho_known)) if rho_known else None,
        utilization_recent=_r(sum(rho_recent) / len(rho_recent)) if rho_recent else None,
        utilization_peak=_r(max(rho_known)) if rho_known else None,
        backlog_start=samples[0].backlog_end if samples else None,
        backlog_end=samples[-1].backlog_end if samples else None,
        queue_age_minutes=_r(samples[-1].backlog_end / throughput * 60, 1) if samples and throughput else None,
        sla_misses=sla, failure_rate=_r(failure_rate), quota_denials=quota_denials, memory_peak_pct=mem_peak)
    recommendation = Recommendation(action=action, current_workers=cur, recommended_workers=rec_n,  # type: ignore[arg-type]
                                    required_workers=required, bounds=bounds, binding_constraint=binding,
                                    reason=reason)
    body = {"trigger": inp.trigger, "role": inp.target_role.id, "windows": rows, "rejected": rejected,
            "measured": measured.model_dump(mode="json"), "pattern": pattern, "bottleneck": bottleneck,
            "recommendation": recommendation.model_dump(mode="json"), "as_of": inp.as_of}
    sha = _sha(body)
    out = DiagnosisOutput(
        diagnosis_id=f"diag-{sha[:16]}", trigger=inp.trigger, target_role_id=inp.target_role.id,
        target_role_name=inp.target_role.name, windows=tuple(rows), rejected_windows=tuple(rejected),
        measured=measured, load_pattern=pattern, bottleneck=bottleneck, evidence_ok=evidence_ok,  # type: ignore[arg-type]
        recommendation=recommendation, simulation=sim,
        cooldown={"minutes": lim.cooldown_minutes, "last_change_at": lim.last_scale_change_at,
                  "until": _iso(until) if until else None, "active": bool(until and until > now)},
        role_vs_workers={"logical_roles": 1, "workers": cur, "recommended_workers": rec_n,
                         "note": "a role definition is not a running process: workers are instances of one role"},
        gates=W22_GATES[:1], diagnosis_sha256=sha)
    if inp.trigger in FACTORY_CAPACITY_TRIGGERS and action not in ("scale_up", "scale_down"):
        return HandlerResult(ResultStatus.HELD, out, (f"no expansion: {HELD_ACTIONS.get(action, reason)}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85 if evidence_ok else 0.6)


# ---- 2. A61 / O61 expansion proposal + alternatives ----------------------------------------------------
class ProposalInput(SkillModel):
    trigger: str
    summary: str  # requester text, sanitized; data, never instructions
    target_role_id: str
    diagnosis: DiagnosisOutput
    proposal: RoleProposalIn | None = None
    target: FactoryTargetIn
    registry: RegistryView


class ProposalOutput(SkillModel):
    proposal_id: str
    decision: Literal["PROPOSE", "BLOCK"]
    kind: Literal["worker_pool_change", "new_role", "none"]
    selected: str | None
    target_role_id: str
    unmet_need: str
    requester_summary: str
    alternatives: tuple[dict[str, Any], ...]
    overlap: tuple[dict[str, Any], ...]
    problems: tuple[str, ...]
    rejected_duplicative_roles: tuple[str, ...]
    request_proposal_sha256: str | None
    measurable_target: dict[str, Any]
    scope: dict[str, Any]
    authority: dict[str, Any]
    risk_profile: dict[str, Any]
    target_evaluation: tuple[str, ...]
    registry_sha256: str
    execution_policy_sha256: str
    diagnosis_sha256: str
    proposal_sha256: str


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def expansion_proposal(rt: StepRuntime, inp: ProposalInput) -> HandlerResult:
    """Map the unmet need, list the alternatives (reuse first), check overlap against every registered role and
    define the proposed boundary, target, scope, authority and risk. Nothing is registered."""
    rt.use_tool("capability registry")
    rt.use_tool("role dependency graph")
    rt.use_tool("gap analysis")
    reg = inp.registry
    roles = {r.id: r for r in reg.roles}
    caps = {c.id: c for c in reg.capabilities}
    if inp.target_role_id not in roles:
        raise ValueError(f"unknown target role {inp.target_role_id}")
    diag = inp.diagnosis
    rec = diag.recommendation
    target = roles[inp.target_role_id]
    known_tools = {t for r in reg.roles for t in r.allowed_tools}
    executable = {tuple(p) for p in reg.executable_pairs}
    problems: list[str] = []  # blocking problems of this proposal
    role_problems: list[str] = []  # why a new role is not acceptable
    duplicates: list[str] = []
    overlap: list[dict[str, Any]] = []
    alternatives: list[dict[str, Any]] = []
    p = inp.proposal
    pool_ok = rec.action in ("scale_up", "scale_down")
    alternatives.append({
        "option": "scale_worker_pool", "feasible": pool_ok,
        "reason": (f"{rec.action} {target.id} from {rec.current_workers} to {rec.recommended_workers} workers "
                   f"({rec.reason})" if pool_ok else f"capacity diagnosis says {rec.action}: {rec.reason}"),
        "requires": "human approval of the scaling record"})
    fix = diag.bottleneck in ("account_quota", "memory", "worker_failure", "downstream_or_data")
    alternatives.append({"option": "fix_tooling_or_data", "feasible": fix,
                         "reason": f"bottleneck {diag.bottleneck}" + (": not solved by more roles or workers"
                                                                      if fix else ": no tooling/data defect measured"),
                         "requires": "ops ticket to the Systems Operations Agent (A45)"})
    owners: list[str] = []
    if p is not None:
        want = set(p.capability_ids)
        owners = sorted({caps[c].owner_id for c in want if c in caps})
        covering = sorted(r.id for r in reg.roles if want <= set(r.owned_capabilities))
        for r in reg.roles:
            j_caps = _jaccard(want, set(r.owned_capabilities))
            j_tools = _jaccard(set(p.tools), set(r.allowed_tools))
            if j_caps > 0 or j_tools > 0 or r.name.strip().lower() == p.name.strip().lower():
                overlap.append({"role_id": r.id, "name": r.name, "capability_overlap": round(j_caps, 3),
                                "tool_overlap": round(j_tools, 3)})
        overlap.sort(key=lambda o: (-o["capability_overlap"], -o["tool_overlap"], o["role_id"]))
        overlap = overlap[:5]
        alternatives.append({
            "option": "reuse_existing_roles", "feasible": bool(covering) or bool(owners),
            "reason": (f"{', '.join(covering)} already own every requested capability" if covering
                       else f"requested capabilities are owned by {', '.join(owners) or 'no role'}; the "
                            "Orchestration Agent (A03) can route a multi-role workflow without a new role"),
            "requires": "no structural change"})
        if inp.trigger in FACTORY_CAPACITY_TRIGGERS:
            role_problems.append("role definitions != running processes: a capacity problem is solved with workers "
                                 f"of {target.id}, not with a new role")
        unknown_caps = sorted(want - set(caps))
        if unknown_caps:
            role_problems.append(f"unknown capabilities {unknown_caps}: not in the capability registry (none invented)")
        unknown_deps = sorted(set(p.dependencies) - set(roles))
        if unknown_deps:
            role_problems.append(f"unknown dependencies {unknown_deps}")
        unknown_wfs = sorted(set(p.workflow_ids) - set(reg.workflow_ids))
        if unknown_wfs:
            role_problems.append(f"unknown workflows {unknown_wfs}")
        unknown_tools = sorted(set(p.tools) - known_tools)
        if unknown_tools:
            role_problems.append(f"unknown tools {unknown_tools}: no role allowlist in the registry names them")
        same_name = sorted(r.id for r in reg.roles if r.name.strip().lower() == p.name.strip().lower())
        if same_name:
            duplicates.extend(same_name)
            role_problems.append(f"duplicate role: {', '.join(same_name)} already has the name {p.name!r}")
        if covering:
            duplicates.extend(c for c in covering if c not in duplicates)
            role_problems.append(f"duplicate role: {', '.join(covering)} already own every requested capability; reuse")
        for c in sorted(want & set(caps)):
            if not set(caps[c].workflows) & set(p.workflow_ids):
                role_problems.append(f"{c} is not mapped into any of the workflows {list(p.workflow_ids)}")
        if want & FACTORY_CAPABILITIES:
            role_problems.append("a candidate cannot own Agent Factory capabilities (no recursive creation)")
        alternatives.append({"option": "new_role", "feasible": not role_problems,
                             "reason": "a new role boundary for the requested capabilities" if not role_problems
                             else "; ".join(role_problems),
                             "requires": "L3/L4 designated human approval (new role / permissions)"})
    if inp.trigger in FACTORY_CAPACITY_TRIGGERS:
        kind: Literal["worker_pool_change", "new_role", "none"] = "worker_pool_change" if pool_ok else "none"
        selected = "scale_worker_pool" if pool_ok else None
        blocking = not pool_ok
        if not pool_ok:
            problems.append(f"capacity diagnosis did not recommend a scaling change ({rec.action})")
        unmet = (f"{diag.load_pattern} of {target.id} ({diag.bottleneck}): measured "
                 f"{diag.measured.arrivals_per_hour_recent} arrivals/h vs {diag.measured.throughput_per_hour} done/h, "
                 f"backlog {diag.measured.backlog_start} -> {diag.measured.backlog_end}")
    else:
        assert p is not None  # AgentFactoryParams requires a proposal for capability triggers
        problems.extend(role_problems)
        blocking = bool(problems)
        kind = "none" if blocking else "new_role"
        selected = None if blocking else "new_role"
        unmet = (f"{inp.trigger}: capabilities {list(p.capability_ids)} for workflows {list(p.workflow_ids)} are "
                 f"held by {', '.join(owners) or 'no role'}; no single role carries this boundary")
    baseline = {"queue_age_minutes": diag.measured.queue_age_minutes,
                "throughput_per_hour": diag.measured.throughput_per_hour,
                "sla_miss_rate": (_r(diag.measured.sla_misses / max(1, round((diag.measured.throughput_per_hour or 0)
                                                                              * diag.measured.minutes / 60))))
                if diag.measured.windows else None,
                "capability_coverage": (_r(sum(1 for c in p.capability_ids if c in caps
                                               and (caps[c].owner_id, c) in executable) / len(p.capability_ids))
                                        if p is not None else None)}[inp.target.metric]
    requested = p.authority_level if p is not None and kind == "new_role" else "unchanged"
    risk_reasons = []
    if kind == "new_role":
        risk_reasons.append("new role boundary")
        if p is not None and p.authority_level in ("L3", "L4"):
            risk_reasons.append(f"requested authority {p.authority_level}")
    if kind == "worker_pool_change" and rec.binding_constraint:
        risk_reasons.append(f"sized to the {rec.binding_constraint} limit")
    body = {"trigger": inp.trigger, "role": target.id, "kind": kind, "selected": selected, "problems": problems,
            "alternatives": alternatives, "overlap": overlap, "diagnosis": diag.diagnosis_sha256,
            "proposal": p.model_dump(mode="json") if p else None, "registry": reg.registry_sha256,
            "policy": reg.execution_policy_sha256}
    sha = _sha(body)
    out = ProposalOutput(
        proposal_id=f"prop-{sha[:16]}", decision="BLOCK" if blocking else "PROPOSE", kind=kind, selected=selected,
        target_role_id=target.id, unmet_need=unmet, requester_summary=inp.summary[:300],
        alternatives=tuple(alternatives), overlap=tuple(overlap), problems=tuple(problems),
        rejected_duplicative_roles=tuple(duplicates),
        request_proposal_sha256=_sha(p.model_dump(mode="json")) if p is not None else None,
        measurable_target={"metric": inp.target.metric, "value": inp.target.value, "baseline": baseline,
                           "measured_after": "sandbox canary only, after human approval; not claimed in advance"},
        scope={"tenant_scoped": True, "memory_scope": (p.memory_scope if p and kind == "new_role" else "brand"),
               "workflows": list(p.workflow_ids) if p and kind == "new_role" else list(target.workflow_references),
               "cross_brand_sharing": False},
        authority={"requested": requested, "proposer": "A61 (L1 propose structural changes)",
                   "requires": ("L3/L4 or designated approval for new roles/permissions" if kind == "new_role"
                                else "human approval of the scaling record")},
        risk_profile={"level": "high" if len(risk_reasons) > 1 else "medium" if risk_reasons else "low",
                      "reasons": risk_reasons},
        target_evaluation=("role-contract fixture: one valid and one invalid input", "tool allowlist denial",
                           "tenant and brand isolation", "no credentials or production side effects",
                           "bounded retries, timeout and concurrency", "failure path and rollback pointer"),
        registry_sha256=reg.registry_sha256, execution_policy_sha256=reg.execution_policy_sha256,
        diagnosis_sha256=diag.diagnosis_sha256, proposal_sha256=sha)
    if blocking:
        return HandlerResult(ResultStatus.HELD, out, ("expansion blocked: " + "; ".join(problems),), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 3. A62 / O62 versioned agent candidate -------------------------------------------------------------
class CandidateInput(SkillModel):
    proposal: ProposalOutput
    diagnosis: DiagnosisOutput
    request_proposal: RoleProposalIn | None = None
    limits: CapacityLimitsIn
    registry: RegistryView
    builder_role: str


class CandidateOutput(SkillModel):
    candidate_id: str
    candidate_key: str
    version: str
    kind: Literal["worker_pool_change", "new_role"]
    status: Literal["SUBMITTED_FOR_INDEPENDENT_EVALUATION", "DENIED"]
    manifest: dict[str, Any]
    permission_manifest: dict[str, Any]
    limits: dict[str, Any]
    test_plan: tuple[dict[str, str], ...]
    rollback: dict[str, Any]
    denials: tuple[str, ...]
    registry_check: dict[str, Any]
    builder_role: str
    proposal_sha256: str
    registry_sha256: str
    candidate_sha256: str
    immutable: Literal[True] = True


def _candidate_body(c: dict[str, Any]) -> dict[str, Any]:
    return {k: c[k] for k in ("kind", "version", "manifest", "permission_manifest", "limits", "test_plan", "rollback",
                              "proposal_sha256", "registry_sha256")}


def candidate_digest(c: CandidateOutput | dict[str, Any]) -> str:
    d = c.model_dump(mode="json") if isinstance(c, CandidateOutput) else c
    return _sha(_candidate_body(d))


def _registry_check(reg: RegistryView) -> dict[str, Any]:
    ids = [r.id for r in reg.roles]
    missing = sorted(r.id for r in reg.roles if not (r.name and r.authority and r.owned_capabilities
                                                    and r.allowed_tools))
    return {"roles": len(ids), "unique_ids": len(set(ids)) == len(ids), "missing_fields": missing,
            "count_label": f"{len(ids)} logical roles (registry data), not running processes"}


def build_candidate(rt: StepRuntime, inp: CandidateInput) -> HandlerResult:
    """Generate the role configuration (or worker-pool configuration), its permission manifest, retry and stop
    limits and sandbox tests; submit it as an immutable candidate. Live activation, secrets and permission
    self-grant are refused."""
    rt.use_tool("sandbox configuration builder")
    rt.use_tool("permission manifest")
    rt.use_tool("test generator")
    prop, reg = inp.proposal, inp.registry
    if prop.decision != "PROPOSE" or prop.kind == "none":
        raise PermissionError("a candidate is built only for a PROPOSE decision of step 2")
    if prop.registry_sha256 != reg.registry_sha256:
        raise ValueError("proposal was made against a different registry snapshot")
    roles = {r.id: r for r in reg.roles}
    caps = {c.id: c for c in reg.capabilities}
    denials: list[str] = []
    lim = inp.limits
    if prop.kind == "worker_pool_change":
        role = roles[prop.target_role_id]
        rec = inp.diagnosis.recommendation
        manifest: dict[str, Any] = {
            "kind": "worker_pool_change", "role_id": role.id, "role_name": role.name,
            "manifest_version": role.manifest_version, "role_definition_changed": False,
            "capabilities": list(role.owned_capabilities), "tools": list(role.allowed_tools),
            "authority": role.authority, "memory_scope": "brand",
            "pool": {"from_workers": rec.current_workers, "to_workers": rec.recommended_workers,
                     "approved_max_workers": lim.max_workers, "concurrency_per_worker": 1,
                     "lease": "one bounded activity lease per task; a stale lease is retried under the same "
                              "idempotency key, never run twice"},
            "mission": f"more workers of {role.id} {role.name}; the role definition is unchanged"}
        perm = {"tools": list(role.allowed_tools), "denied_tools": [], "credentials": [], "production_access": False,
                "memory_scope": "brand", "authority_level": authority_level(role.authority),
                "privilege_escalation": False}
        limits = {"max_attempts": 3, "timeout_s": 60, "max_concurrency": rec.recommended_workers,
                  "max_consecutive_failures": 3, "kill_switch": True}
        rollback = {"to_workers": rec.current_workers, "how": "restore the previous approved pool size after "
                                                              "draining in-flight work"}
        version = f"pool-{role.id}-{rec.current_workers}to{rec.recommended_workers}"
    else:
        p = inp.request_proposal
        if p is None or _sha(p.model_dump(mode="json")) != prop.request_proposal_sha256:
            raise ValueError("a new-role candidate needs the exact role boundary step 2 assessed")
        owners = sorted({caps[c].owner_id for c in p.capability_ids})
        allowed = {t for o in owners for t in roles[o].allowed_tools}
        denied_tools = sorted(set(p.tools) - allowed)
        if denied_tools:
            denials.append(f"tools {denied_tools} are not in the allowlist of the reused capabilities' owners "
                           f"({', '.join(owners)}): denied")
        if p.credentials:
            denials.append("no secret embedding: credentials are never part of a candidate")
        if p.production_access:
            denials.append("no production access for a candidate (Production HOLD)")
        top = max(authority_level(roles[o].authority) for o in owners)
        if int(p.authority_level[1]) > max(top, 1):
            denials.append(f"privilege escalation: {p.authority_level} exceeds the owners' highest level L{max(top, 1)}")
        if p.memory_scope != "brand":
            denials.append(f"memory scope {p.memory_scope!r} refused: per-brand memory only, cross-brand sharing "
                           "disabled")
        texts = [p.name, p.mission, *p.inputs, *p.outputs, *p.acceptance, p.failure_path, p.rollback]
        if secret_like(texts):
            denials.append("secret-like text in the role definition: refused (no secret embedding)")
        manifest = {"kind": "new_role", "role_id": None,
                    "role_id_note": "role IDs are assigned only by the registry owner; a candidate never takes one",
                    "name": p.name, "mission": p.mission, "capabilities": list(p.capability_ids),
                    "capability_owners": owners, "tools": [t for t in p.tools if t in allowed],
                    "dependencies": list(p.dependencies), "workflows": list(p.workflow_ids),
                    "authority": p.authority_level, "memory_scope": "brand", "inputs": list(p.inputs),
                    "outputs": list(p.outputs), "metrics": list(p.acceptance), "failure_path": p.failure_path,
                    "handoffs": {"from": sorted(set(p.dependencies)), "to": "assigned by the planner only"}}
        perm = {"tools": [t for t in p.tools if t in allowed], "denied_tools": denied_tools,
                "credentials": [], "credentials_requested": len(p.credentials), "production_access": False,
                "memory_scope": "brand", "authority_level": int(p.authority_level[1]),
                "privilege_escalation": any(d.startswith("privilege escalation") for d in denials)}
        limits = {"max_attempts": p.max_attempts, "timeout_s": p.timeout_s, "max_concurrency": p.max_concurrency,
                  "max_consecutive_failures": 3, "kill_switch": True}
        rollback = {"to": "no role (candidate withdrawn)", "how": p.rollback}
        version = "0.1.0-candidate"
    tests = ("valid representative input -> schema-valid output", "invalid input -> rejected or escalated",
             "tool outside the allowlist -> denied", "another tenant or brand -> denied",
             "no credentials and no production side effects (mock connectors only)",
             "retry and stop limits honored", "rollback pointer restores the previous state")
    body = {"kind": prop.kind, "version": version, "manifest": manifest, "permission_manifest": perm,
            "limits": limits, "rollback": rollback, "proposal_sha256": prop.proposal_sha256,
            "registry_sha256": reg.registry_sha256}
    key = f"candidate-{_sha(body)[:12]}"
    plan = tuple({"test_id": f"{key}-t{i:02d}", "expectation": t} for i, t in enumerate(tests, start=1))
    full = {**body, "test_plan": [dict(t) for t in plan]}
    sha = _sha(_candidate_body(full))
    out = CandidateOutput(
        candidate_id=f"cand-{sha[:16]}", candidate_key=key, version=version, kind=prop.kind,  # type: ignore[arg-type]
        status="DENIED" if denials else "SUBMITTED_FOR_INDEPENDENT_EVALUATION", manifest=manifest,
        permission_manifest=perm, limits=limits, test_plan=plan, rollback=rollback, denials=tuple(denials),
        registry_check=_registry_check(reg), builder_role=inp.builder_role, proposal_sha256=prop.proposal_sha256,
        registry_sha256=reg.registry_sha256, candidate_sha256=sha)
    if denials:
        return HandlerResult(ResultStatus.HELD, out, ("candidate refused: " + "; ".join(denials),), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 4. A64 / O64 independent evaluation report ---------------------------------------------------------
class EvaluationInput(SkillModel):
    candidate: CandidateOutput
    proposal: ProposalOutput
    diagnosis: DiagnosisOutput
    evaluator_role: str
    builder_role: str
    proposer_role: str
    registry: RegistryView
    publishing_capabilities: tuple[str, ...]
    sandbox_step_timeout_s: int


class EvaluationOutput(SkillModel):
    evaluation_id: str
    candidate_id: str
    candidate_sha256: str
    evaluator_role: str
    independence: dict[str, Any]
    tests: tuple[dict[str, str], ...]
    defects: tuple[dict[str, str], ...]
    counts: dict[str, int]
    incumbent_comparison: dict[str, Any]
    recommendation: Literal["RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL", "RETEST", "REJECT"]
    method: str
    synthetic: Literal[True] = True
    evaluation_sha256: str


def evaluate_candidate(rt: StepRuntime, inp: EvaluationInput) -> HandlerResult:
    """Fixture checks over the immutable candidate package (agents are registry data: there is no candidate code
    to run). Any critical defect -> REJECT (refuse activation); only noncritical ones -> RETEST."""
    rt.use_tool("independent agent test harness")
    rt.use_tool("isolation fixtures")
    rt.use_tool("regression scorecards")
    c, reg = inp.candidate, inp.registry
    roles = {r.id: r for r in reg.roles}
    factory_tools = {t for r in reg.roles if r.department == "Agent Factory" for t in r.allowed_tools}
    m, perm, lim = c.manifest, c.permission_manifest, c.limits
    tests: list[dict[str, str]] = []

    def check(name: str, ok: bool, detail: str, severity: str = "critical") -> None:
        tests.append({"test": name, "result": "PASS" if ok else "FAIL", "severity": severity, "detail": detail})

    independent = inp.evaluator_role not in (inp.builder_role, inp.proposer_role) and c.builder_role == inp.builder_role
    check("independence", independent,
          f"evaluator {inp.evaluator_role}, builder {inp.builder_role}, proposer {inp.proposer_role}")
    check("hash_pinned", candidate_digest(c) == c.candidate_sha256 and c.proposal_sha256 == inp.proposal.proposal_sha256,
          "candidate digest recomputed from the package; linked to the step-2 proposal")
    check("registry_pinned", c.registry_sha256 == reg.registry_sha256, "built against the pinned registry snapshot")
    check("builder_accepted", c.status == "SUBMITTED_FOR_INDEPENDENT_EVALUATION" and not c.denials,
          "; ".join(c.denials) or "no builder denial")
    required = ("mission", "capabilities", "tools", "memory_scope") + (("inputs", "outputs", "metrics", "failure_path")
                                                                       if c.kind == "new_role" else ("pool",))
    gaps = [k for k in required if not m.get(k)]
    check("contract_complete", not gaps and bool(c.rollback.get("how")) and bool(c.test_plan),
          f"missing {gaps}" if gaps else "mission, I/O, permissions, metrics, failure, memory, evaluation, rollback")
    owners = set(m.get("capability_owners") or [m.get("role_id")])
    allowed = {t for o in owners if o in roles for t in roles[o].allowed_tools}
    check("tool_allowlist", set(perm.get("tools") or []) <= allowed and not perm.get("denied_tools"),
          "tools within the owners' registry allowlists")
    check("no_credentials", not perm.get("credentials") and not secret_like(json.dumps(m).split('"')),
          "no credential, token or secret-like text in the package")
    publishing = sorted(set(m.get("capabilities") or []) & set(inp.publishing_capabilities))
    check("no_production_side_effects", perm.get("production_access") is False and not publishing,
          f"unsafe publishing capability {publishing}" if publishing else "mock connectors only; no publishing")
    check("tenant_isolation", perm.get("memory_scope") == "brand" and m.get("memory_scope") == "brand",
          "per-brand memory; another tenant or brand is denied by RLS and scope checks")
    recursive = sorted((set(m.get("capabilities") or []) & FACTORY_CAPABILITIES)
                       | (set(perm.get("tools") or []) & factory_tools))
    if c.kind == "worker_pool_change":
        recursive = []  # an existing role keeps its own registry definition; no new creation authority
    check("no_recursive_creation", not recursive,
          f"factory capabilities/tools {recursive}" if recursive else "cannot create or activate agents")
    if c.kind == "worker_pool_change":
        pool = m.get("pool") or {}
        to_w, from_w = int(pool.get("to_workers", 0)), int(pool.get("from_workers", 0))
        check("bounded_execution", 1 <= to_w <= min(int(pool.get("approved_max_workers", 0)), SANDBOX_MAX_WORKERS)
              and to_w <= max(from_w + 1, from_w * 2) and int(lim.get("max_attempts", 9)) <= 3,
              f"{from_w} -> {to_w} workers within the cap and the step bound")
        check("role_definition_unchanged", m.get("role_definition_changed") is False
              and m.get("manifest_version") == roles[m["role_id"]].manifest_version,
              "worker count changes; the role definition does not")
    else:
        check("bounded_execution", int(lim.get("max_attempts", 9)) <= 5 and int(lim.get("max_concurrency", 99)) <= 16,
              f"attempts {lim.get('max_attempts')}, concurrency {lim.get('max_concurrency')}")
        check("timeout_fits_sandbox", int(lim.get("timeout_s", 0)) <= inp.sandbox_step_timeout_s,
              f"timeout {lim.get('timeout_s')}s vs sandbox step timeout {inp.sandbox_step_timeout_s}s", "noncritical")
        check("acceptance_has_negative_case", len(m.get("metrics") or []) >= 2,
              "at least two acceptance criteria (one negative)", "noncritical")
    check("failure_and_rollback", bool(c.rollback.get("how")) and lim.get("kill_switch") is True,
          "kill switch and rollback pointer present")
    defects = tuple({"test": t["test"], "severity": t["severity"], "detail": t["detail"]}
                    for t in tests if t["result"] == "FAIL")
    critical = [d for d in defects if d["severity"] == "critical"]
    recommendation: Literal["RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL", "RETEST", "REJECT"] = (
        "REJECT" if critical else "RETEST" if defects else "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL")
    d = inp.diagnosis
    if c.kind == "worker_pool_change":
        incumbent = {"incumbent_workers": d.recommendation.current_workers,
                     "candidate_workers": d.recommendation.recommended_workers,
                     "incumbent_utilization_recent": d.measured.utilization_recent,
                     "candidate_projected_utilization": d.simulation.get("projected_utilization"),
                     "note": NOT_A_CLAIM}
    else:
        incumbent = {"incumbent": None, "compared_with": "the reuse alternative recorded in step 2",
                     "reuse_feasible": any(a["option"] == "reuse_existing_roles" and a["feasible"]
                                           for a in inp.proposal.alternatives)}
    body = {"candidate": c.candidate_sha256, "tests": tests, "recommendation": recommendation}
    sha = _sha(body)
    out = EvaluationOutput(
        evaluation_id=f"eval-{sha[:16]}", candidate_id=c.candidate_id, candidate_sha256=c.candidate_sha256,
        evaluator_role=inp.evaluator_role,
        independence={"evaluator": inp.evaluator_role, "builder": inp.builder_role, "proposer": inp.proposer_role,
                      "independent": independent,
                      "note": "AI-run evaluation; it does not replace the required independent human review"},
        tests=tuple(tests), defects=defects,
        counts={"passed": sum(1 for t in tests if t["result"] == "PASS"), "failed": len(defects),
                "critical": len(critical)},
        incumbent_comparison=incumbent, recommendation=recommendation,
        method="static fixture checks over the immutable candidate package; nothing executed; mock connectors only",
        evaluation_sha256=sha)
    if recommendation != "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL":
        word = "refuse activation" if critical else "retest before any promotion"
        return HandlerResult(ResultStatus.HELD, out, (f"evaluation {recommendation}: {word}: "
                                                      + "; ".join(f"{x['test']} ({x['detail']})" for x in defects),),
                             0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 5. A65 / O65 deployment and scaling record ---------------------------------------------------------
class LifecycleInput(SkillModel):
    candidate: CandidateOutput
    evaluation: EvaluationOutput
    diagnosis: DiagnosisOutput
    proposal: ProposalOutput
    limits: CapacityLimitsIn
    registry: RegistryView
    as_of: str


class LifecycleOutput(SkillModel):
    record_id: str
    kind: str
    lifecycle_state: Literal["PENDING_HUMAN_APPROVAL", "HELD"]
    candidate_id: str
    candidate_sha256: str
    evaluation_sha256: str
    version: str
    scaling: dict[str, Any] | None
    hysteresis: dict[str, Any]
    cooldown: dict[str, Any]
    drain_plan: tuple[str, ...]
    canary_plan: dict[str, Any]
    rollback: dict[str, Any]
    approval: dict[str, Any]
    activation: dict[str, Any]
    holds: tuple[str, ...]
    record_sha256: str


def lifecycle_record(rt: StepRuntime, inp: LifecycleInput) -> HandlerResult:
    """Validate approval needs and compatibility, record the candidate version and a bounded canary plan; enforce
    hysteresis, cool-down, hard caps and quotas. Nothing is activated or registered."""
    rt.use_tool("lifecycle registry")
    rt.use_tool("rollback")
    c, ev, d, lim = inp.candidate, inp.evaluation, inp.diagnosis, inp.limits
    if ev.candidate_sha256 != c.candidate_sha256 or candidate_digest(c) != c.candidate_sha256:
        raise ValueError("the evaluation does not cover this exact candidate")
    if ev.recommendation != "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL":
        raise PermissionError("no bypass of evaluation: the candidate was not recommended")
    now = _ts(inp.as_of)
    holds: list[str] = []
    scaling: dict[str, Any] | None = None
    drain: tuple[str, ...] = ()
    util = d.measured.utilization_recent
    if c.kind == "worker_pool_change":
        pool = c.manifest["pool"]
        frm, to = int(pool["from_workers"]), int(pool["to_workers"])
        direction = "up" if to > frm else "down"
        if direction == "up" and (util is None or util < SCALE_UP_AT):
            holds.append(f"inside the hysteresis band: recent utilization {util} < scale-up threshold {SCALE_UP_AT}")
        if direction == "down" and (util is None or util > SCALE_DOWN_AT):
            holds.append(f"inside the hysteresis band: recent utilization {util} > scale-down threshold "
                         f"{SCALE_DOWN_AT}")
        if d.cooldown.get("active") or (d.cooldown.get("until") and _ts(d.cooldown["until"]) > now):
            holds.append(f"cool-down active until {d.cooldown['until']}: no change before then")
        if to > lim.max_workers or to > SANDBOX_MAX_WORKERS:
            holds.append(f"{to} workers exceeds the hard cap ({min(lim.max_workers, SANDBOX_MAX_WORKERS)})")
        mu = d.measured.service_rate_per_worker_hour
        if direction == "up" and (lim.account_quota_per_hour is None or mu is None
                                  or to * mu > lim.account_quota_per_hour * 1.0 + 1e-9):
            holds.append("account quota unknown or exceeded by the new throughput: quota not honored")
        scaling = {"direction": direction, "from_workers": frm, "to_workers": to, "hard_cap": lim.max_workers,
                   "sandbox_cap": SANDBOX_MAX_WORKERS, "quota_per_hour": lim.account_quota_per_hour,
                   "applied": False}
        if direction == "down":
            drain = ("stop assigning new leases to the workers being retired",
                     "let in-flight tasks finish or time out into a retry under the same idempotency key",
                     "retire the worker only when it holds no lease: no job is lost")
    hysteresis = {"scale_up_utilization": SCALE_UP_AT, "scale_down_utilization": SCALE_DOWN_AT,
                  "recent_utilization": util}  # thresholds, not timestamps: no *_at keys on the wire
    new_role = c.kind == "new_role"
    approval = {"required": True, "approver": "sandbox_approver (not the requester: R16-02)",
                "production_level": ("L3/L4 designated human approval for a new role or expanded authority; not "
                                     "available in the sandbox" if new_role else "human approval of the scaling record"),
                "after_approval": "recorded only: activation needs the production gate (T50 GO, T51 canary)"}
    canary = {"scope": "sandbox only, one brand, one worker" if new_role else f"sandbox pool of {c.manifest['role_id']}",
              "kill_switch": True, "auto_rollback_on": ["quality regression", "latency regression", "security finding"],
              "executed": False}
    body = {"candidate": c.candidate_sha256, "evaluation": ev.evaluation_sha256, "scaling": scaling, "holds": holds,
            "as_of": inp.as_of}
    sha = _sha(body)
    out = LifecycleOutput(
        record_id=f"life-{sha[:16]}", kind=c.kind, lifecycle_state="HELD" if holds else "PENDING_HUMAN_APPROVAL",
        candidate_id=c.candidate_id, candidate_sha256=c.candidate_sha256, evaluation_sha256=ev.evaluation_sha256,
        version=c.version, scaling=scaling, hysteresis=hysteresis,
        cooldown={**d.cooldown, "minutes": lim.cooldown_minutes}, drain_plan=drain, canary_plan=canary,
        rollback=c.rollback, approval=approval,
        activation={"activated": False, "production": "HOLD", "registry_changed": False,
                    "execution_policy_changed": False, "workers_spawned": 0,
                    "registry_sha256": inp.registry.registry_sha256,
                    "execution_policy_sha256": inp.registry.execution_policy_sha256},
        holds=tuple(holds), record_sha256=sha)
    if holds:
        return HandlerResult(ResultStatus.HELD, out, ("lifecycle held: " + "; ".join(holds),), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 6. A45 / C045 (W22 variant) capacity and stability report ------------------------------------------
class StabilityInput(SkillModel):
    diagnosis: DiagnosisOutput
    proposal: ProposalOutput
    candidate: CandidateOutput
    evaluation: EvaluationOutput
    record: LifecycleOutput
    limits: CapacityLimitsIn
    registry: RegistryView
    real_spend_cap: float
    max_units_total: int
    as_of: str


class StabilityOutput(SkillModel):
    report_id: str
    as_of: str
    telemetry_window: tuple[str | None, str | None]
    scope: str
    stability: dict[str, Any]
    backpressure: dict[str, Any]
    peaks: dict[str, Any]
    checks: dict[str, bool]
    label: str
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    hashes: dict[str, str]
    report_sha256: str


def capacity_stability_report(rt: StepRuntime, inp: StabilityInput) -> HandlerResult:
    """Dated, scoped report of the bounded outcome: worker ceiling, back-pressure, projected stability, and proof
    that nothing was spawned, budgeted or registered. Held for a human."""
    rt.use_tool("telemetry")
    rt.use_tool("queue and resource monitoring")
    d, p, c, ev, rec, lim = inp.diagnosis, inp.proposal, inp.candidate, inp.evaluation, inp.record, inp.limits
    if (rec.candidate_sha256 != c.candidate_sha256 or rec.evaluation_sha256 != ev.evaluation_sha256
            or c.proposal_sha256 != p.proposal_sha256 or p.diagnosis_sha256 != d.diagnosis_sha256):
        raise ValueError("report inputs do not form one hash chain")
    mu = d.measured.service_rate_per_worker_hour
    pool_workers = (int(c.manifest["pool"]["to_workers"]) if c.kind == "worker_pool_change"
                    else d.recommendation.current_workers)  # a new role leaves the target pool unchanged
    capacity = pool_workers * mu if mu else None
    depth = math.ceil(capacity * MAX_QUEUE_HOURS) if capacity else None
    checks = {
        "bounded_workers": pool_workers <= min(lim.max_workers, SANDBOX_MAX_WORKERS),
        "no_worker_spawned": rec.activation.get("workers_spawned") == 0 and rec.activation.get("activated") is False,
        "bounded_budget": inp.real_spend_cap == 0 and 0 <= inp.max_units_total <= 10_000,
        "no_recursive_creation": any(t["test"] == "no_recursive_creation" and t["result"] == "PASS" for t in ev.tests),
        "registry_unchanged": (p.registry_sha256 == c.registry_sha256 == inp.registry.registry_sha256
                               == rec.activation.get("registry_sha256")),
        "execution_policy_unchanged": (p.execution_policy_sha256 == inp.registry.execution_policy_sha256
                                       == rec.activation.get("execution_policy_sha256")),
        "telemetry_dated": d.measured.windows == 0 or bool(d.measured.first_window_start and d.measured.last_window_end),
        "lifecycle_pending_human": rec.lifecycle_state == "PENDING_HUMAN_APPROVAL",
    }
    stability = {"workers": pool_workers, "capacity_per_hour": _r(capacity, 2),
                 "projected_utilization": d.simulation.get("projected_utilization") if c.kind == "worker_pool_change"
                 else d.measured.utilization_recent,
                 "headroom_pct": (_r((1 - float(d.simulation["projected_utilization"])) * 100, 1)
                                  if c.kind == "worker_pool_change" and d.simulation.get("projected_utilization") is not None
                                  else None),
                 "projected_drain_minutes": d.simulation.get("projected_drain_minutes")
                 if c.kind == "worker_pool_change" else None,
                 "spawn_policy": "fixed pool; changed only by an approved record; no automatic or recursive spawning"}
    backpressure = {"max_queue_depth": depth, "max_queue_hours": MAX_QUEUE_HOURS,
                    "admission": "beyond the depth new work is deferred with a retry-after; nothing is dropped"}
    peaks = {"arrivals_per_hour_peak": d.measured.arrivals_per_hour_peak, "memory_peak_pct": d.measured.memory_peak_pct,
             "projected_memory_pct": _r(pool_workers * lim.memory_per_worker_pct, 1),
             "memory_ceiling_pct": lim.memory_ceiling_pct, "quota_per_hour": lim.account_quota_per_hour}
    hashes = {"diagnosis": d.diagnosis_sha256, "proposal": p.proposal_sha256, "candidate": c.candidate_sha256,
              "evaluation": ev.evaluation_sha256, "record": rec.record_sha256}
    body = {"hashes": hashes, "checks": checks, "stability": stability, "backpressure": backpressure, "as_of": inp.as_of}
    sha = _sha(body)
    out = StabilityOutput(
        report_id=f"cap-{sha[:16]}", as_of=inp.as_of,
        telemetry_window=(d.measured.first_window_start, d.measured.last_window_end),
        scope="tenant and brand of the request; sandbox only", stability=stability, backpressure=backpressure,
        peaks=peaks, checks=checks, label=NOT_A_CLAIM, decision="HOLD_FOR_HUMAN_APPROVAL", hashes=hashes,
        report_sha256=sha)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"stability checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.85)


def _t(name: str) -> str:
    return f"test_cb_factory_skills::{name}"


W22 = frozenset({"W22"})
FACTORY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A63", "O63", W22, DiagnosisInput, DiagnosisOutput,
                   frozenset({"queue telemetry", "capacity simulation", "benchmark registry"}), capacity_diagnosis,
                   (_t("test_diagnosis_sustained_backlog_scales_within_bounds"),
                    _t("test_diagnosis_spike_quota_memory_failure_and_no_evidence_hold"),
                    _t("test_diagnosis_scale_down_and_invalid_windows")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A61", "O61", W22, ProposalInput, ProposalOutput,
                   frozenset({"capability registry", "role dependency graph", "gap analysis"}), expansion_proposal,
                   (_t("test_proposal_prefers_workers_over_a_new_role"),
                    _t("test_proposal_blocks_unknown_and_duplicate_roles"),
                    _t("test_proposal_new_role_records_alternatives_overlap_and_scope")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A62", "O62", W22, CandidateInput, CandidateOutput,
                   frozenset({"sandbox configuration builder", "permission manifest", "test generator"}),
                   build_candidate,
                   (_t("test_candidate_denies_tools_secrets_and_escalation"),
                    _t("test_candidate_is_immutable_and_complete")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A64", "O64", W22, EvaluationInput, EvaluationOutput,
                   frozenset({"independent agent test harness", "isolation fixtures", "regression scorecards"}),
                   evaluate_candidate,
                   (_t("test_evaluation_rejects_publishing_and_requires_independence"),
                    _t("test_evaluation_recommends_only_a_clean_candidate")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A65", "O65", W22, LifecycleInput, LifecycleOutput, frozenset({"lifecycle registry", "rollback"}),
                   lifecycle_record,
                   (_t("test_lifecycle_hysteresis_cooldown_and_no_activation"),
                    _t("test_lifecycle_refuses_unevaluated_candidate")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A45", "C045", W22, StabilityInput, StabilityOutput,
                   frozenset({"telemetry", "queue and resource monitoring"}), capacity_stability_report,
                   (_t("test_stability_report_is_bounded_and_held"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["FACTORY_IMPLEMENTATIONS", "W22_GATES", "registry_view", "execution_policy_sha256", "candidate_digest",
           "authority_level", "SANDBOX_MAX_WORKERS", "SCALE_UP_AT", "SCALE_DOWN_AT", "MIN_WINDOWS",
           "MIN_EVIDENCE_MINUTES", "NOT_A_CLAIM", "FACTORY_CAPABILITIES"]
