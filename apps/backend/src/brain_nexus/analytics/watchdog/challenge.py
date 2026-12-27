"""The weekly challenge of the watchdog (Mission 45, QA501-Q09-04): would it still notice?

A watchdog that never barks may be a quiet one or a dead one. So once a week it is given an outage to find: a decoy service
on this computer answers, is really stopped, and the same code that watches the real services must notice, name an owner, freeze
that scope and no other, report once, climb the escalation and refuse a program as the person who releases. The decoy lives in
a store of its own in memory: no real service, incident or freeze is touched. Only the time between the steps is made up.

The result goes into the watchdog's own journal, which nobody can change afterwards. The receipts are those of the mock
channel: that a person really receives a message is not proven here.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from brain_nexus.analytics.watchdog import detector, escalation, freeze, heartbeat, incident, notify, registry
from brain_nexus.analytics.watchdog.store import WatchdogStore

PASSED, FAILED = "challenge.passed", "challenge.failed"
DAY_MS = 86_400_000
EVERY_MS, AGAIN_MS = 7 * DAY_MS, DAY_MS  # after a failed one the next follows on the next day
LATE_MS = 8 * DAY_MS
SCOPE, OTHER = "challenge/decoy", "challenge/neighbour"
DECOY, CADENCE_S, GRACE_S, ACK_S = "challenge-decoy", 10, 5, 60


class Decoy:
    """A service that can really be stopped. It answers on this computer only."""

    def __init__(self) -> None:
        self.port, self._srv = 0, None

    def start(self) -> None:
        class Answer(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_a: Any) -> None:
                return

        self._srv = ThreadingHTTPServer(("127.0.0.1", self.port), Answer)
        self.port = self._srv.server_address[1]
        threading.Thread(target=self._srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def stop(self) -> None:
        if self._srv is not None:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None


def _refused(fn: Any) -> bool:
    try:
        fn()
    except incident.IncidentError:
        return True
    return False


def attempt(now_ms: int, sinks: list[notify.Sink] | None = None, decoy: Any = None) -> list[dict[str, Any]]:
    """Every step with its result. The steps after a failed one are not tried: they would say nothing."""
    own, sinks, d = WatchdogStore(":memory:"), sinks or [notify.MockSink("challenge")], decoy or Decoy()
    steps: list[dict[str, Any]] = []

    def step(name: str, ok: bool, text: str) -> bool:
        steps.append({"step": name, "ok": bool(ok), "text": text})
        return bool(ok)

    def look(at_ms: int) -> tuple[bool, list[dict[str, Any]]]:
        answers = heartbeat.probe(target)
        if answers:
            heartbeat.record(own, DECOY, at_ms=at_ms, source="challenge")
        return answers, detector.evaluate(own, sinks, at_ms)

    try:
        d.start()
        target = f"http://127.0.0.1:{d.port}/"
        registry.register(own, registry.ExpectedService(
            service_id=DECOY, target=target, cadence_s=CADENCE_S, grace_s=GRACE_S, start_delay_s=0, owner_role="on-call person of the challenge",
            severity="SEV2", scope=SCOPE, escalation=("next person of the challenge",), ack_timeout_s=ACK_S), actor="challenge", now_ms=now_ms)
        answers, found = look(now_ms)
        if not step("quiet", answers and not found, "a service that answers raises nothing"):
            return steps
        d.stop()
        down = now_ms + (CADENCE_S + GRACE_S) * 1000 + 1
        answers, found = look(down)
        if not step("noticed", not answers and [f["kind"] for f in found] == [detector.STALE] and found[0]["opened"], "a stopped service is noticed"):
            return steps
        inc = incident.incidents(own)[0]
        told = [r["target_role"] for r in notify.receipts(own, inc["incident_id"])]
        step("named", bool(inc["owner_role"]) and inc["severity"] == "SEV2" and inc["eta"] == "PENDING" and inc["owner_role"] in told,
             "the incident has an owner and a severity, the owner is told, and no time is invented")
        step("frozen", not freeze.check(own, SCOPE, "publish").allowed and freeze.check(own, OTHER, "publish").allowed,
             "nothing is published in this place, and its neighbour goes on")
        _, again = look(down + 1000)
        step("once", len(incident.incidents(own)) == 1 and [f["opened"] for f in again] == [False] and len(notify.receipts(own, inc["incident_id"])) == len(told),
             "the same outage is reported once")
        up = [e["level"] for e in escalation.escalate_due(own, sinks, down + ACK_S * 1000)]
        step("escalated", up == [1] and "next person of the challenge" in [r["target_role"] for r in notify.receipts(own, inc["incident_id"])],
             "nobody answered, so the next person is told")
        late = down + ACK_S * 1000 + 1000
        step("person_only", _refused(lambda: incident.ack(own, sinks, inc["incident_id"], actor="agent:challenge", eta="now", at_ms=late))
             and _refused(lambda: incident.reset(own, sinks, inc["incident_id"], actor="watchdog", reason="challenge", at_ms=late)),
             "a program cannot answer for a person")
        d.start()
        look(late)
        inc = incident.incidents(own)[0]
        step("held", inc["service_recovered_at_ms"] == late and inc["status"] != "RESOLVED" and not freeze.check(own, SCOPE, "publish").allowed,
             "the service is back, and the place stays closed until a person opens it")
    except Exception as e:  # noqa: BLE001 - a challenge that breaks off has failed; the watching goes on
        step("stopped", False, f"the challenge broke off with {type(e).__name__}")
    finally:
        d.stop()
        own._connect().close()
    return steps


def run(store: WatchdogStore, now_ms: int, sinks: list[notify.Sink] | None = None, decoy: Any = None) -> dict[str, Any]:
    """One challenge, written into the journal of the real watchdog whatever its result is."""
    t0 = time.monotonic()
    steps = attempt(now_ms, sinks, decoy)
    ok = bool(steps) and all(s["ok"] for s in steps)
    body = {"steps": steps, "seconds": round(time.monotonic() - t0, 2), "receipts": "mock channel only"}
    with store.tx() as c:
        store.journal(c, now_ms, PASSED if ok else FAILED, body)
    return {"passed": ok, "at_ms": now_ms, **body}


def last(store: WatchdogStore) -> dict[str, Any] | None:
    rows = store.rows("SELECT at_ms, kind, payload FROM events WHERE kind IN (?, ?) ORDER BY seq DESC LIMIT 1", (PASSED, FAILED))
    if not rows:
        return None
    p = json.loads(rows[0]["payload"])
    return {"at_ms": rows[0]["at_ms"], "passed": rows[0]["kind"] == PASSED, "failed_steps": [s["step"] for s in p["steps"] if not s["ok"]]}


def due(store: WatchdogStore, now_ms: int) -> bool:
    r = last(store)
    return r is None or now_ms - r["at_ms"] >= (EVERY_MS if r["passed"] else AGAIN_MS)


__all__ = ["Decoy", "EVERY_MS", "FAILED", "LATE_MS", "PASSED", "attempt", "due", "last", "run"]
