"""Prometheus text exposition (format 0.0.4) with the standard library only (Mission 39 lane I; sandbox, pre-T00).

No new dependency: counters, gauges and histograms with a fixed label allowlist and a per-metric series cap, plus
scrape-time collectors. Used by the backend ``/metrics`` route, the worker health port and the watchdog status page.

Cardinality and privacy rules (enforced here, not by convention):

* label NAMES must be in ``ALLOWED_LABELS``; tenant, brand, property, actor, correlation, user and request ids are
  refused (``ValueError`` at definition time), so no client identifier can ever become a time series;
* label VALUES are bounded (``MAX_LABEL_VALUE`` chars, control characters removed) and each metric keeps at most
  ``MAX_SERIES`` series; extra series are dropped and counted in ``bn_metrics_series_dropped_total``;
* a collector that cannot produce a value emits NOTHING for that metric (absent = "not reported") and sets
  ``bn_metric_unavailable{metric=...,reason=...} 1``; it never reports 0 for an unknown value.

This module has no application imports, so the watchdog (which has none) can use it too.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
ALLOWED_LABELS = frozenset({"method", "route", "status_class", "role", "queue", "state", "provider", "status",
                            "kind", "result", "metric", "reason", "service", "env", "job_type", "version", "source"})
FORBIDDEN_LABELS = frozenset({"tenant", "tenant_id", "brand", "brand_id", "property", "property_id", "actor",
                              "actor_id", "user", "user_id", "correlation_id", "request_id", "task_id", "job_id",
                              "workflow_id", "client", "client_id", "email", "account", "account_id"})
NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
LABEL = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
MAX_SERIES = 200
MAX_LABEL_VALUE = 120
DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _check_labels(labels: Sequence[str]) -> tuple[str, ...]:
    for name in labels:
        if name.lower() in FORBIDDEN_LABELS or name not in ALLOWED_LABELS:
            raise ValueError(f"metric label {name!r} is not allowed (low-cardinality allowlist; no client ids)")
    return tuple(labels)


def _value(v: object) -> str:
    s = _CTRL.sub("", str(v))[:MAX_LABEL_VALUE]
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _num(v: float) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if math.isinf(v):
        return "+Inf" if v > 0 else "-Inf"
    if math.isnan(v):
        return "NaN"
    return repr(float(v))


def _labels(names: Sequence[str], values: Sequence[str], extra: Iterable[tuple[str, str]] = ()) -> str:
    pairs = [*zip(names, values), *extra]
    if not pairs:
        return ""
    return "{" + ",".join(f'{k}="{_value(v)}"' for k, v in pairs) + "}"


@dataclass
class _Metric:
    name: str
    help: str
    labels: tuple[str, ...]
    registry: Registry
    kind: str = "untyped"
    _series: dict[tuple[str, ...], float] = field(default_factory=dict)

    def _key(self, labels: dict[str, object]) -> tuple[str, ...] | None:
        if set(labels) != set(self.labels):
            raise ValueError(f"{self.name}: labels must be exactly {list(self.labels)}")
        key = tuple(_CTRL.sub("", str(labels[k]))[:MAX_LABEL_VALUE] for k in self.labels)
        if key not in self._series and len(self._series) >= MAX_SERIES:
            self.registry._dropped(self.name)
            return None
        return key

    def lines(self) -> list[str]:
        return [f"{self.name}{_labels(self.labels, k)} {_num(v)}" for k, v in sorted(self._series.items())]


class Counter(_Metric):
    def inc(self, amount: float = 1.0, **labels: object) -> None:
        if amount < 0:
            raise ValueError("a counter only increases")
        with self.registry.lock:
            k = self._key(labels)
            if k is not None:
                self._series[k] = self._series.get(k, 0) + amount


class Gauge(_Metric):
    def set(self, value: float, **labels: object) -> None:
        with self.registry.lock:
            k = self._key(labels)
            if k is not None:
                self._series[k] = value

    def add(self, amount: float, **labels: object) -> None:
        with self.registry.lock:
            k = self._key(labels)
            if k is not None:
                self._series[k] = self._series.get(k, 0) + amount


class Histogram(_Metric):
    def __init__(self, *a, buckets: Sequence[float] = DEFAULT_BUCKETS, **kw):
        super().__init__(*a, **kw)
        self.buckets = tuple(sorted(buckets))
        self._h: dict[tuple[str, ...], list[float]] = {}  # counts per bucket, then +Inf count, then sum

    def observe(self, value: float, **labels: object) -> None:
        with self.registry.lock:
            k = self._key(labels)
            if k is None:
                return
            self._series.setdefault(k, 0)
            h = self._h.setdefault(k, [0.0] * (len(self.buckets) + 2))
            for i, b in enumerate(self.buckets):
                if value <= b:
                    h[i] += 1
            h[-2] += 1
            h[-1] += value

    def lines(self) -> list[str]:
        out = []
        for k, h in sorted(self._h.items()):
            for i, b in enumerate(self.buckets):
                out.append(f"{self.name}_bucket{_labels(self.labels, k, [('le', _num(b))])} {_num(h[i])}")
            out.append(f"{self.name}_bucket{_labels(self.labels, k, [('le', '+Inf')])} {_num(h[-2])}")
            out.append(f"{self.name}_count{_labels(self.labels, k)} {_num(h[-2])}")
            out.append(f"{self.name}_sum{_labels(self.labels, k)} {_num(h[-1])}")
        return out


@dataclass(frozen=True)
class Sample:
    """One collector sample: metric name, value and labels (validated like defined metrics)."""

    name: str
    value: float
    labels: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Family:
    name: str
    help: str
    kind: str  # gauge | counter
    labels: tuple[str, ...]


class Unavailable(Exception):
    """Raised by a collector: the metric is not reported (absent), with a bounded reason code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Registry:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self._metrics: dict[str, _Metric] = {}
        self._collectors: list[tuple[tuple[Family, ...], Callable[[], Iterable[Sample]]]] = []
        self._dropped_total: dict[str, int] = {}

    def _add(self, m: _Metric) -> _Metric:
        if not NAME.match(m.name):
            raise ValueError(f"invalid metric name {m.name!r}")
        with self.lock:
            if m.name in self._metrics:
                existing = self._metrics[m.name]
                if type(existing) is not type(m) or existing.labels != m.labels:
                    raise ValueError(f"metric {m.name} already defined differently")
                return existing
            self._metrics[m.name] = m
        return m

    def counter(self, name: str, help: str, labels: Sequence[str] = ()) -> Counter:
        return self._add(Counter(name, help, _check_labels(labels), self, "counter"))  # type: ignore[return-value]

    def gauge(self, name: str, help: str, labels: Sequence[str] = ()) -> Gauge:
        return self._add(Gauge(name, help, _check_labels(labels), self, "gauge"))  # type: ignore[return-value]

    def histogram(self, name: str, help: str, labels: Sequence[str] = (),
                  buckets: Sequence[float] = DEFAULT_BUCKETS) -> Histogram:
        return self._add(Histogram(name, help, _check_labels(labels), self, "histogram",  # type: ignore[return-value]
                                   buckets=buckets))

    def collector(self, families: Sequence[Family], fn: Callable[[], Iterable[Sample]]) -> None:
        """Scrape-time collector. ``fn`` yields ``Sample``s of the declared families or raises ``Unavailable``."""
        for f in families:
            if not NAME.match(f.name) or f.kind not in ("gauge", "counter"):
                raise ValueError(f"invalid family {f.name!r}")
            _check_labels(f.labels)
        with self.lock:
            self._collectors.append((tuple(families), fn))

    def _dropped(self, name: str) -> None:
        self._dropped_total[name] = self._dropped_total.get(name, 0) + 1

    def render(self) -> str:
        out: list[str] = []
        unavailable: list[tuple[str, str]] = []
        with self.lock:
            metrics = list(self._metrics.values())
            collectors = list(self._collectors)
        for m in sorted(metrics, key=lambda x: x.name):
            with self.lock:
                lines = m.lines()
            out += [f"# HELP {m.name} {m.help}", f"# TYPE {m.name} {m.kind}", *lines]
        for families, fn in collectors:
            by_name = {f.name: f for f in families}
            try:
                samples = list(fn())
            except Unavailable as e:
                unavailable += [(f.name, e.reason) for f in families]
                continue
            except Exception as e:  # noqa: BLE001 - a broken collector must not break the scrape
                unavailable += [(f.name, f"collector_error:{type(e).__name__}") for f in families]
                continue
            grouped: dict[str, list[Sample]] = {}
            for s in samples:
                if s.name not in by_name:
                    continue  # undeclared samples are dropped (no ad-hoc series)
                grouped.setdefault(s.name, []).append(s)
            for name, f in by_name.items():
                if name not in grouped:
                    unavailable.append((name, "not_reported"))
                    continue
                out += [f"# HELP {name} {f.help}", f"# TYPE {name} {f.kind}"]
                for s in grouped[name][:MAX_SERIES]:
                    lbl = dict(s.labels)
                    if set(lbl) != set(f.labels):
                        continue
                    out.append(f"{name}{_labels(f.labels, [lbl[k] for k in f.labels])} {_num(s.value)}")
        out += ["# HELP bn_metric_unavailable 1 for a metric family that is not reported on this scrape (absent, "
                "never 0)", "# TYPE bn_metric_unavailable gauge"]
        out += [f"bn_metric_unavailable{_labels(('metric', 'reason'), (n, r))} 1" for n, r in sorted(set(unavailable))]
        out += ["# HELP bn_metrics_series_dropped_total series refused by the per-metric cardinality cap",
                "# TYPE bn_metrics_series_dropped_total counter"]
        out += [f"bn_metrics_series_dropped_total{_labels(('metric',), (n,))} {c}"
                for n, c in sorted(self._dropped_total.items())]
        out.append(f"# bn scrape rendered at {time.time():.3f}")
        return "\n".join(out) + "\n"


class Cached:
    """Memoise an expensive collector (DB / Temporal) for ``ttl_s``; failures are cached too (no scrape storms)."""

    def __init__(self, fn: Callable[[], list[Sample]], ttl_s: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self.fn, self.ttl_s, self.clock = fn, ttl_s, clock
        self._at: float | None = None
        self._val: list[Sample] | Unavailable | None = None
        self._lock = threading.Lock()

    def __call__(self) -> list[Sample]:
        with self._lock:
            now = self.clock()
            if self._at is None or now - self._at >= self.ttl_s:
                try:
                    self._val = list(self.fn())
                except Unavailable as e:
                    self._val = e
                except Exception as e:  # noqa: BLE001
                    self._val = Unavailable(f"collector_error:{type(e).__name__}")
                self._at = now
            if isinstance(self._val, Unavailable):
                raise self._val
            return list(self._val or [])


def status_class(code: int) -> str:
    return f"{code // 100}xx" if 100 <= code <= 599 else "other"


def parse(text: str) -> dict[str, float]:
    """Test helper: ``{'name{a="b"}': value}`` for every sample line (comments skipped)."""
    out: dict[str, float] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        k, _, v = line.rpartition(" ")
        out[k] = float(v.replace("+Inf", "inf"))
    return out


__all__ = ["ALLOWED_LABELS", "CONTENT_TYPE", "Cached", "Counter", "Family", "FORBIDDEN_LABELS", "Gauge", "Histogram",
           "Registry", "Sample", "Unavailable", "parse", "status_class"]
