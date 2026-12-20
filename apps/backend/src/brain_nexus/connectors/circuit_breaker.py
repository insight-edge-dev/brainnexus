"""Per-provider circuit breaker and concurrency limiter (batch 5, lane A). In-process, thread-safe, injectable clock.

Circuit breaker (T23 "circuit open until healthy probe"):

* CLOSED: requests pass. ``failure_threshold`` consecutive *counted* failures open it.
* OPEN: requests are refused (``CIRCUIT_OPEN``) until ``cooldown_s`` has elapsed, then it becomes HALF_OPEN.
* HALF_OPEN: exactly one probe is admitted; success closes the circuit, a counted failure re-opens it.

Only transport/server/rate failures count (connect/read timeout, 5xx, 429 rate limit). Caller errors (invalid
request, auth, quota, content policy) say nothing about provider health and never open the circuit.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from brain_nexus.connectors.provider_types import ErrorKind

COUNTED = frozenset({ErrorKind.CONNECT_TIMEOUT, ErrorKind.READ_TIMEOUT, ErrorKind.SERVER_ERROR,
                     ErrorKind.RATE_LIMITED})

CLOSED, OPEN, HALF_OPEN = "CLOSED", "OPEN", "HALF_OPEN"


@dataclass
class CircuitBreaker:
    failure_threshold: int = 5
    cooldown_s: float = 30.0
    clock: Callable[[], float] = time.monotonic
    _state: str = CLOSED
    _failures: int = 0
    _opened_at: float = 0.0
    _probe_in_flight: bool = False
    last_error_kind: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def state(self) -> str:
        with self._lock:
            return self._peek()

    def _peek(self) -> str:
        if self._state == OPEN and self.clock() - self._opened_at >= self.cooldown_s:
            self._state, self._probe_in_flight = HALF_OPEN, False
        return self._state

    def allow(self) -> bool:
        """Admit one request (a HALF_OPEN circuit admits a single probe)."""
        with self._lock:
            st = self._peek()
            if st == CLOSED:
                return True
            if st == HALF_OPEN and not self._probe_in_flight:
                self._probe_in_flight = True
                return True
            return False

    def release_probe(self) -> None:
        """A probe ended without a provider verdict (e.g. cancelled before send): admit another probe later."""
        with self._lock:
            self._probe_in_flight = False

    def record_success(self) -> None:
        with self._lock:
            self._state, self._failures, self._probe_in_flight = CLOSED, 0, False

    def record_failure(self, kind: ErrorKind) -> None:
        with self._lock:
            self.last_error_kind = kind.value
            if kind not in COUNTED:
                if self._state == HALF_OPEN:
                    self._probe_in_flight = False
                return
            if self._peek() == HALF_OPEN:
                self._state, self._opened_at, self._probe_in_flight = OPEN, self.clock(), False
                return
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._state, self._opened_at = OPEN, self.clock()


@dataclass
class ConcurrencyLimiter:
    """Non-blocking per-provider slot counter: over the limit => refuse (never queue a billable call)."""

    limit: int
    _in_use: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def try_acquire(self) -> bool:
        with self._lock:
            if self._in_use >= self.limit:
                return False
            self._in_use += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._in_use = max(0, self._in_use - 1)

    @property
    def in_use(self) -> int:
        with self._lock:
            return self._in_use


__all__ = ["CircuitBreaker", "ConcurrencyLimiter", "COUNTED", "CLOSED", "OPEN", "HALF_OPEN"]
