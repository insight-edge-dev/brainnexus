"""Backend ``/metrics`` (Prometheus text format; Mission 39 lane I; sandbox, pre-T00). Not part of the API contract.

Families (low-cardinality labels only; no tenant, brand, user or request id ever becomes a label):

  bn_http_requests_total{method,route,status_class}        counter; ``route`` is the matched route TEMPLATE
                                                           (e.g. ``/sandbox/v1/brands/{brand_id}``) or ``unmatched``
  bn_http_request_duration_seconds{method,route}           histogram
  bn_build_info{env,version}                               1
  bn_provider_circuit_state{provider,state}                1 for the provider's current state (CLOSED/OPEN/HALF_OPEN);
                                                           only providers of the gateway this process built
  bn_provider_circuit_open{provider}                       1 open, 0 closed/half-open
  bn_media_jobs{state}                                     media jobs per state, summed over every client (cached)
  bn_temporal_task_queue_backlog{queue,kind}               DescribeTaskQueue approximate backlog (server stats);
                                                           absent when the server does not report stats
  bn_temporal_task_queue_pollers{queue,kind}               pollers seen by the server on that queue
  bn_temporal_task_queue_stats_reported{queue,kind}        1 stats reported, 0 the server returned no stats
                                                           (then the backlog series is ABSENT, never 0)

Unavailable collectors (database down, Temporal unreachable, feature disabled) emit nothing for their families and
``bn_metric_unavailable{metric,reason} 1`` instead.

Protection: ``config.observability`` (``BN_METRICS_ENABLED``, ``BN_METRICS_TOKEN``). Staging/production refuse an
enabled endpoint without a token; the comparison is constant time; the token is never logged (config/logs.py
redacts values of *_TOKEN variables).
"""

from __future__ import annotations

import asyncio
import hmac
import os
import time
from typing import Any

from fastapi import Request  # module level: FastAPI resolves the (string) annotation of the route below

from brain_nexus.config.observability import MetricsConfig, load_metrics_config
from brain_nexus.core.release_manifest import RELEASE
from brain_nexus.infra.metrics import CONTENT_TYPE, Cached, Family, Registry, Sample, Unavailable, status_class

MEDIA_STATES = ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED")
PLATFORM_EXCLUDE = "__bn_metrics_none__"  # platform_client_ids(p_exclude): exclude nothing
MAX_TENANTS = 5000


def _media_job_counts(db: Any) -> list[Sample]:
    """Media jobs per state across clients. Client ids come from the reviewed SECURITY DEFINER directory function
    (0029, platform claim, read-only); each count runs under that client's own forced-RLS claim. Only the per-state
    sums leave this function."""
    from sqlalchemy import text

    from brain_nexus.core.clients import claim

    try:
        with db.engine.begin() as conn:
            claim(conn, PLATFORM_EXCLUDE, None, platform=True)
            ids = [r[0] for r in conn.execute(text("SELECT platform_client_ids(:x)"), {"x": PLATFORM_EXCLUDE})]
    except Exception as e:  # noqa: BLE001
        raise Unavailable(f"database:{type(e).__name__}") from None
    if len(ids) > MAX_TENANTS:
        raise Unavailable("too_many_clients")
    totals = dict.fromkeys(MEDIA_STATES, 0)
    try:
        with db.engine.begin() as conn:
            for t in ids:
                claim(conn, t, None)
                for state, n in conn.execute(text("SELECT state, count(*) FROM media_jobs WHERE tenant_id=:t"
                                                  " GROUP BY state"), {"t": t}):
                    if state in totals:
                        totals[state] += int(n)
    except Exception as e:  # noqa: BLE001
        raise Unavailable(f"database:{type(e).__name__}") from None
    return [Sample("bn_media_jobs", float(n), (("state", s),)) for s, n in totals.items()]


async def describe_queues(client: Any, namespace: str, queues: list[str], timeout_s: float = 3.0) -> list[Sample]:
    """DescribeTaskQueue (legacy mode + report_stats) for workflow and activity task queues. Pure apart from RPCs."""
    from datetime import timedelta

    from temporalio.api.enums.v1 import TaskQueueKind, TaskQueueType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    out: list[Sample] = []
    for q in queues:
        for kind, tqt in (("workflow", TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW),
                          ("activity", TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY)):
            req = DescribeTaskQueueRequest(namespace=namespace,
                                           task_queue=TaskQueue(name=q, kind=TaskQueueKind.TASK_QUEUE_KIND_NORMAL),
                                           task_queue_type=tqt, report_stats=True)
            resp = await client.workflow_service.describe_task_queue(req, timeout=timedelta(seconds=timeout_s))
            lbl = (("queue", q), ("kind", kind))
            out.append(Sample("bn_temporal_task_queue_pollers", float(len(resp.pollers)), lbl))
            has = resp.HasField("stats")
            out.append(Sample("bn_temporal_task_queue_stats_reported", 1.0 if has else 0.0, lbl))
            if has:
                out.append(Sample("bn_temporal_task_queue_backlog", float(resp.stats.approximate_backlog_count), lbl))
    return out


def _queue_samples(queues: list[str], timeout_s: float = 3.0) -> list[Sample]:
    from brain_nexus.config.settings import load_runtime_config
    from brain_nexus.workflows.worker import connect

    async def go() -> list[Sample]:
        client = await asyncio.wait_for(connect(), timeout_s)
        return await describe_queues(client, load_runtime_config().temporal_namespace, queues, timeout_s)

    try:
        return asyncio.run(asyncio.wait_for(go(), timeout_s * 3))
    except Exception as e:  # noqa: BLE001 - Temporal down / TLS refused: not reported
        raise Unavailable(f"temporal:{type(e).__name__}") from None


def task_queues(env: dict[str, str] | None = None) -> list[str]:
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.automation.temporal_schedules import scheduler_queue_for

    e = os.environ if env is None else env
    wc = load_worker_config(e.get, for_api=False)
    return [wc.core_queue, scheduler_queue_for(wc.core_queue), wc.media_queue]


def _provider_samples(sandbox: Any) -> list[Sample]:
    brain = getattr(sandbox, "_brain", None)  # never builds the Central Brain just to be scraped
    gw = getattr(brain, "gateway", None) if brain is not None else None
    if gw is None:
        raise Unavailable("gateway_not_started")
    out: list[Sample] = []
    for pid in sorted(gw.registry):
        st = gw.breaker(pid).state
        for s in ("CLOSED", "OPEN", "HALF_OPEN"):
            out.append(Sample("bn_provider_circuit_state", 1.0 if st == s else 0.0, (("provider", pid), ("state", s))))
        out.append(Sample("bn_provider_circuit_open", 1.0 if st == "OPEN" else 0.0, (("provider", pid),)))
    return out


class AppMetrics:
    def __init__(self, cfg: MetricsConfig, env: str, *, registry: Registry | None = None):
        self.cfg, self.env = cfg, env
        self.registry = registry or Registry()
        r = self.registry
        self.requests = r.counter("bn_http_requests_total", "HTTP requests by method, route template, status class",
                                  ("method", "route", "status_class"))
        self.latency = r.histogram("bn_http_request_duration_seconds", "HTTP request latency by route template",
                                   ("method", "route"))
        r.gauge("bn_build_info", "build/environment marker", ("env", "version")).set(1, env=env, version=RELEASE)
        self.started = time.time()
        r.gauge("bn_process_start_time_seconds", "process start (unix seconds)").set(self.started)

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        m = method.upper() if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} else "OTHER"
        self.requests.inc(method=m, route=route, status_class=status_class(status))
        self.latency.observe(seconds, method=m, route=route)

    def authorized(self, header: str | None) -> bool:
        if not self.cfg.token:
            return self.env not in {"staging", "production"}  # load_metrics_config refuses this combination anyway
        scheme, _, value = (header or "").partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(value.strip().encode(), self.cfg.token.encode())


def install(app: Any, sandbox: Any, settings: Any) -> AppMetrics | None:
    """Register collectors and the ``/metrics`` route (``include_in_schema=False``: the contract is unchanged)."""
    from fastapi.responses import JSONResponse, PlainTextResponse

    cfg = load_metrics_config(env_name=settings.env)
    m = AppMetrics(cfg, settings.env)
    app.state.metrics = m
    if not cfg.enabled:
        return m
    r = m.registry
    r.collector([Family("bn_provider_circuit_state", "1 for the current circuit state per provider", "gauge",
                        ("provider", "state")),
                 Family("bn_provider_circuit_open", "1 when the provider circuit is OPEN", "gauge", ("provider",))],
                lambda: _provider_samples(sandbox))
    if cfg.media_jobs:
        r.collector([Family("bn_media_jobs", "media jobs per state, all clients (cached)", "gauge", ("state",))],
                    Cached(lambda: _media_job_counts(sandbox.db), cfg.cache_s))
    else:
        r.collector([Family("bn_media_jobs", "media jobs per state", "gauge", ("state",))],
                    lambda: (_ for _ in ()).throw(Unavailable("disabled")))
    qfam = [Family("bn_temporal_task_queue_backlog", "approximate backlog (server stats)", "gauge", ("queue", "kind")),
            Family("bn_temporal_task_queue_pollers", "pollers seen by the server", "gauge", ("queue", "kind")),
            Family("bn_temporal_task_queue_stats_reported", "1 when the server reported backlog stats", "gauge",
                   ("queue", "kind"))]
    queues: list[str] | None = None
    if cfg.queue_depth:
        from brain_nexus.config.environment import ConfigError

        try:
            queues = task_queues()
        except ConfigError:  # invalid queue settings are reported by config.check; metrics say "not reported"
            queues = None
    if queues:
        r.collector(qfam, Cached(lambda: _queue_samples(queues), cfg.cache_s))
    else:
        r.collector(qfam, lambda: (_ for _ in ()).throw(Unavailable("disabled" if not cfg.queue_depth else "config")))

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request):
        if not m.authorized(request.headers.get("authorization")):
            return JSONResponse(status_code=401, content={"error_code": "UNAUTHENTICATED",
                                                          "message": "metrics require the metrics bearer token"})
        return PlainTextResponse(r.render(), media_type=CONTENT_TYPE)

    return m


__all__ = ["AppMetrics", "describe_queues", "install", "task_queues"]
