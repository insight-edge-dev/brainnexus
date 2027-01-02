"""Who watches the watchdog (Mission 45, QA501-Q09-04): does it still write its journal, and did it pass its weekly challenge?

The watchdog is a program of its own with a journal of its own; this only reads it. A failed challenge is critical: an outage
would then not be noticed. A week without a challenge warns, because a watchdog nobody tests may be a dead one. Without
``BN_WATCHDOG_STATE`` this installation has no way to know, and says "not known" instead of guessing.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME

SOURCE = "watchdog"
LATE = timedelta(days=8)  # a week, and one day for a computer that was switched off
STEPS = {"quiet": "a service that works raised an alarm", "noticed": "a stopped service was not noticed", "named": "the incident had no owner or named a time "
         "nobody gave", "frozen": "the wrong place was closed, or none", "once": "the same outage was reported more than once", "escalated": "the next person was "
         "not told", "person_only": "a program could answer for a person", "held": "the place opened again without a person", "stopped": "the challenge broke off"}


def judge(state: dict[str, Any], last: dict[str, Any] | None, now: datetime) -> dict[str, tuple[float | None, str, str]]:
    """Pure. (value, state, sentence) for the two questions."""
    s = state["status"]
    alive = {"OK": (1.0, "ok", "It writes its journal."), "MISSING": (None, "unknown", "This installation cannot see the watchdog."),
             "STALE": (0.0, "critical", "It has written nothing for longer than its own limit.")}.get(
                 s, (0.0, "critical", "Its journal cannot be read."))
    if last is None:
        return {"watchdog_alive": alive, "watchdog_challenge": (None, "unknown", "It was never put to the test." if s in ("OK", "STALE") else "Not known.")}
    days = round(max(0.0, (now - last["at"]).total_seconds()) / 86400, 2)
    if not last["passed"]:
        why = "; ".join(STEPS.get(x, x) for x in last["failed_steps"]) or "no reason is recorded"
        return {"watchdog_alive": alive, "watchdog_challenge": (days, "critical", f"It failed its last challenge: {why}.")}
    late = now - last["at"] > LATE
    return {"watchdog_alive": alive, "watchdog_challenge": (days, "warning" if late else "ok", "Its last weekly challenge is overdue." if late else
                                                            "It found the outage it was given, told the owner and closed only that place.")}


def check(db: Any, now: datetime | None = None, env: dict[str, str] | None = None) -> int:
    from brain_nexus.sandbox.watchdog_router import WATCHDOG_ENV, read_alerts, read_last_challenge, read_watchdog_state

    at, op = now or datetime.now(timezone.utc), operator_tenant()
    path = (os.environ if env is None else env).get(WATCHDOG_ENV)
    state = read_watchdog_state(path, int(at.timestamp() * 1000))
    readable, last = read_last_challenge(path)
    out = judge(state, last, at)
    found, keep = [], []
    if path and state["status"] != "OK":
        found.append(AL.Finding(SOURCE, "watchdog.silent", "watchdog:alive", "critical", "The watchdog does not watch",
                                out["watchdog_alive"][2] if state["status"] != "MISSING" else "Its journal is not where it should be.",
                                "Start it, then look at its output. An outage would not be noticed meanwhile.", "/platform/guardian"))
    _, level, words = out["watchdog_challenge"]
    if path and not readable:
        keep.append("watchdog:challenge")  # what cannot be read is not good again
    elif path and level != "ok":
        found.append(AL.Finding(SOURCE, "watchdog.challenge", "watchdog:challenge", "critical" if level == "critical" else "warning",
                                "The weekly challenge of the watchdog", words, "Run the challenge by hand and look at the step that failed."
                                if level == "critical" else "It starts by itself while the watchdog runs; it can also be started by hand.", "/platform/guardian"))
    # Mission 48 (B-21): the watchdog sends by itself, so the application can say that nothing arrives
    told = read_alerts(path)
    if path and told is None:
        keep.append("watchdog:alerts")
    elif told and told["on"] and (told["broken"] or not told["somebody"]):
        found.append(AL.Finding(SOURCE, "watchdog.alerts", "watchdog:alerts", "critical", "The watchdog cannot tell anybody" if not told["somebody"] else
                                "Messages of the watchdog do not arrive", "Sending is switched on, and no receiver is set up." if not told["somebody"] else
                                "; ".join(f"{k}: the last two did not arrive ({code})" for k, code in told["broken"][:5]) + ".",
                                "Correct the setting on the server of the watchdog, then send its test message (watchdog test-alert).", "/platform/guardian"))
    with db.scoped(op) as conn:
        for k, (value, st, said) in out.items():
            ME.store(conn, op, k, "watchdog", value, "alive" if k == "watchdog_alive" else "days", st, "journal of the watchdog", text=said)
        AL.settle(conn, op, SOURCE, found, keep=keep, how="the watchdog runs and passed its challenge")
    return len(found)


__all__ = ["LATE", "check", "judge"]
