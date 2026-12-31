"""Standalone watchdog process (T22 foundation, dev only). Monitoring and detection only: no restarts.

  python -m brain_nexus.analytics.watchdog register --config C --state S
  python -m brain_nexus.analytics.watchdog run      --config C --state S [--port 8090] [--once]
  python -m brain_nexus.analytics.watchdog serve    --config C --state S [--host H] [--port 8090]
  python -m brain_nexus.analytics.watchdog challenge --config C --state S
  python -m brain_nexus.analytics.watchdog test-alert --config C --state S
  python -m brain_nexus.analytics.watchdog status   --state S
  python -m brain_nexus.analytics.watchdog ack      INCIDENT --actor "Full Name" --eta "30m" --state S
  python -m brain_nexus.analytics.watchdog reset    INCIDENT --actor "Full Name" --reason "..." --state S

``run`` registers the configured services first (so ``dev.sh up`` can start the watchdog *before* the
services it watches), then probes each loopback target at its cadence. A successful HTTP 200 counts as a
heartbeat. It then evaluates absent/stale heartbeats and missed acknowledgements. A read-only status page
is served on 127.0.0.1 by default (--host for a private container network). Ack and reset are CLI-only and need a named human.

``serve`` (Mission 39 lane I) is the single-process container launcher: it validates the config, registers the
expected services (printing the registration result as one JSON line, as ``register`` does) and then runs, in one
Python process with no shell. It replaces ``sh -c "register && exec run"`` so a shell-less (distroless) image can run
the watchdog. A config or registration error exits non-zero before any probe runs.

Once a week the running watchdog is given an outage to find (``challenge``, Mission 45): a decoy service in a store of its own.
The result is an entry of the journal; ``challenge`` makes one now and ends with 1 when it failed.

Messages to a person (Mission 48, B-21) are off as shipped: ``notify`` says what switches them on. Each receiver has a
thread of its own, so none delays the probes or another receiver. ``test-alert`` sends one test message to each receiver and ends with 1 unless a person of the first
step got it.

The status server also answers ``GET /metrics`` (Prometheus text): last tick time, open incidents, active freezes and
the state of each registered service (service ids come from the reviewed config: low cardinality, no client data).
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from brain_nexus.analytics.watchdog import challenge, detector, escalation, expo, freeze, heartbeat, incident, notify, registry
from brain_nexus.analytics.watchdog.store import WatchdogStore

CONFIG_KEYS = {"services", "sinks", "tick_s", "note"}
COURIER_S = 2.0


def now_ms() -> int:
    return int(time.time() * 1000)


def load_config(path: str) -> dict[str, Any]:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = set(cfg) - CONFIG_KEYS
    if unknown:
        raise SystemExit(f"unknown config keys: {sorted(unknown)}")
    cfg["_services"] = [registry.ExpectedService.from_config(s) for s in cfg.get("services", [])]
    cfg["_sinks"] = notify.build_sinks(cfg.get("sinks", []))  # refuses what it does not know before anything runs
    return cfg


def register_all(store: WatchdogStore, cfg: dict[str, Any], actor: str) -> list[str]:
    t = now_ms()
    return [s.service_id for s in cfg["_services"] if registry.register(store, s, actor=actor, now_ms=t)]


def status(store: WatchdogStore, last_tick_ms: int | None = None, sinks: list[notify.Sink] | None = None) -> dict[str, Any]:
    svcs = []
    for s in registry.services(store):
        last = heartbeat.last_heartbeat_ms(store, s["service_id"])
        f = detector.assess(s, last, now_ms())
        svcs.append({"service_id": s["service_id"], "scope": s["scope"], "cadence_s": s["cadence_s"],
                     "last_heartbeat_ms": last, "state": f.kind if f else ("OK" if last else "AWAITING_FIRST")})
    open_inc = incident.incidents(store, unresolved_only=True)
    return {"service": "watchdog", "task": "T22 foundation (sandbox, pre-T00)", "monitoring_only": True,
            "auto_restart": False, "synthetic": True, "last_tick_ms": last_tick_ms, "services": svcs,
            "open_incidents": [{k: i[k] for k in ("incident_id", "service_id", "scope", "kind", "severity",
                                                  "owner_role", "eta", "status", "escalation_level",
                                                  "suppressed_count", "service_recovered_at_ms")} for i in open_inc],
            "active_freezes": [{"scope": f["scope"], "incident_id": f["incident_id"], "actions": f["actions"]}
                               for f in freeze.active(store)],
            "challenge": challenge.last(store),  # None: this watchdog was never put to the test
            "alerts": {**(notify.setup(sinks) if sinks is not None else {}), "last": notify.last_deliveries(store)},
            "notification_receipt": "messages are sent to people; that somebody read one is not proven here" if notify.real(sinks) and notify.enabled()
                                    else "HELD (B-13): no message leaves this computer"}


def serve_status(store: WatchdogStore, port: int, state: dict[str, Any], host: str = "127.0.0.1") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/metrics":  # Mission 39 lane I
                body = metrics_text(store, state.get("last_tick_ms"), state.get("sinks")).encode()
                self.send_response(200)
                self.send_header("Content-Type", expo.CONTENT_TYPE)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path not in ("/", "/status"):
                self.send_error(404)
                return
            body = json.dumps(status(store, state.get("last_tick_ms"), state.get("sinks")), sort_keys=True).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            self.send_error(405, "read-only: use the CLI for ack/reset")

        def log_message(self, *_a: Any) -> None:
            return

    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


SERVICE_STATES = ("OK", "AWAITING_FIRST", detector.ABSENT_INITIAL, detector.STALE)


def metrics_text(store: WatchdogStore, last_tick_ms: int | None, sinks: list[notify.Sink] | None = None) -> str:
    """Prometheus exposition of the watchdog's own state (``expo``: stdlib only, no application imports)."""
    st = status(store, last_tick_ms, sinks)
    fams: list = [("bn_watchdog_up", "1 while the watchdog status server answers", [({}, 1)])]
    if last_tick_ms is not None:  # before the first tick: absent ("not reported"), never 0
        fams.append(("bn_watchdog_last_tick_timestamp_seconds", "unix time of the last completed watchdog tick",
                     [({}, last_tick_ms / 1000.0)]))
    fams.append(("bn_watchdog_open_incidents", "unresolved incidents", [({}, len(st["open_incidents"]))]))
    fams.append(("bn_watchdog_active_freezes", "active freezes", [({}, len(st["active_freezes"]))]))
    if st["challenge"] is not None:  # never challenged: absent, not "failed"
        fams.append(("bn_watchdog_challenge_timestamp_seconds", "unix time of the last weekly challenge", [({}, st["challenge"]["at_ms"] / 1000.0)]))
        fams.append(("bn_watchdog_challenge_passed", "1 when the last weekly challenge was passed", [({}, int(st["challenge"]["passed"]))]))
    if sinks is not None:
        fams.append(("bn_watchdog_alerts_enabled", "1 when messages to people are switched on", [({}, int(st["alerts"]["on"]))]))
        fams.append(("bn_watchdog_alerts_reach_somebody", "1 when a person of the first step is set up and sending is on", [({}, int(st["alerts"]["somebody"]))]))
    if st["alerts"]["last"]:  # nothing sent yet: absent
        fams.append(("bn_watchdog_alert_delivered", "1 when the newest message to this receiver arrived",
                     [({"receiver": x["receiver"]}, int(x["result"] == "delivered")) for x in st["alerts"]["last"][:20]]))
    svc = []
    for s in st["services"][:200]:
        states = SERVICE_STATES if s["state"] in SERVICE_STATES else (*SERVICE_STATES, s["state"])
        svc += [({"service": s["service_id"], "state": x}, 1 if s["state"] == x else 0) for x in states]
    fams.append(("bn_watchdog_service_state", "1 for the current state of each registered service", svc))
    return expo.render(fams)


def tick(store: WatchdogStore, cfg: dict[str, Any], next_probe: dict[str, int]) -> dict[str, Any]:
    t = now_ms()
    for s in registry.services(store):
        if t >= next_probe.get(s["service_id"], 0):
            next_probe[s["service_id"]] = t + s["cadence_s"] * 1000
            if heartbeat.probe(s["target"]):
                heartbeat.record(store, s["service_id"], at_ms=now_ms(), source="probe")
    t = now_ms()
    return {"findings": detector.evaluate(store, cfg["_sinks"], t),
            "escalations": escalation.escalate_due(store, cfg["_sinks"], t), "at_ms": t}


def _courier(store: WatchdogStore, sinks: list[notify.Sink], stop: threading.Event) -> None:
    while not stop.wait(COURIER_S):
        try:
            notify.deliver(store, sinks, now_ms())
        except Exception as e:  # noqa: BLE001 - only the name: the text could repeat an address. The next round tries again
            print(json.dumps({"event": "alerts.round_failed", "reason": type(e).__name__}), flush=True)


def run(store: WatchdogStore, cfg: dict[str, Any], port: int, once: bool, host: str = "127.0.0.1") -> int:
    register_all(store, cfg, actor="watchdog-config")
    state: dict[str, Any] = {"last_tick_ms": None, "sinks": cfg["_sinks"]}
    srv = None if once else serve_status(store, port, state, host)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    next_probe: dict[str, int] = {}
    if notify.real(cfg["_sinks"]):
        told = notify.setup(cfg["_sinks"])
        with store.tx() as c:
            store.journal(c, now_ms(), "alerts.setup", told)
        print(json.dumps({"event": "alerts.setup", **told}), flush=True)
        if told["on"] and not once:
            for s in notify.real(cfg["_sinks"]):  # one for each receiver: one that hangs keeps nobody else waiting
                threading.Thread(target=_courier, args=(store, [s], stop), daemon=True).start()
    try:
        while not stop.is_set():
            out = tick(store, cfg, next_probe)
            state["last_tick_ms"] = out["at_ms"]
            for f in out["findings"]:
                if f["opened"]:
                    print(json.dumps({"event": "incident.opened", **f}), flush=True)
            if once:
                notify.deliver(store, cfg["_sinks"], now_ms())
                break
            if challenge.due(store, now_ms()):
                c = challenge.run(store, now_ms(), cfg["_sinks"])
                print(json.dumps({"event": challenge.PASSED if c["passed"] else challenge.FAILED, "steps": c["steps"]}), flush=True)
            stop.wait(float(cfg.get("tick_s", 5)))
    finally:
        stop.set()
        if srv:
            srv.shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m brain_nexus.analytics.watchdog")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("register", "run", "serve", "challenge", "test-alert", "status", "ack", "reset"):
        p = sub.add_parser(name)
        p.add_argument("--state", required=True)
        if name in ("register", "run", "serve", "challenge", "test-alert"):
            p.add_argument("--config", required=True)
        if name in ("run", "serve"):
            p.add_argument("--port", type=int, default=8090)
            # Loopback by default; a container sets 0.0.0.0 on its private network (status is read-only).
            p.add_argument("--host", default="127.0.0.1")
            p.add_argument("--once", action="store_true", help="one tick, no status server (tests)")
        if name in ("ack", "reset"):
            p.add_argument("incident_id")
            p.add_argument("--actor", required=True)
        if name == "ack":
            p.add_argument("--eta", required=True)
        if name == "reset":
            p.add_argument("--reason", required=True)
    a = ap.parse_args(argv)
    store = WatchdogStore(a.state)
    if a.cmd == "register":
        print(json.dumps({"registered": register_all(store, load_config(a.config), actor="watchdog-config")}))
        return 0
    if a.cmd == "run":
        return run(store, load_config(a.config), a.port, a.once, a.host)
    if a.cmd == "serve":
        # Mission 39 lane I: register, then run, in this one process (no shell); errors exit before any probe.
        try:
            cfg = load_config(a.config)
            registered = register_all(store, cfg, actor="watchdog-config")
        except (registry.RegistrationError, ValueError, TypeError, KeyError, OSError, SystemExit) as e:
            print(json.dumps({"event": "watchdog.serve_refused", "reason": type(e).__name__, "detail": str(e)[:300]}),
                  file=sys.stderr, flush=True)
            return 2
        print(json.dumps({"event": "watchdog.registered", "registered": registered,
                          "services": [s.service_id for s in cfg["_services"]]}), flush=True)
        return run(store, cfg, a.port, a.once, a.host)
    if a.cmd == "challenge":
        c = challenge.run(store, now_ms(), load_config(a.config)["_sinks"])
        print(json.dumps(c, indent=2, sort_keys=True))
        return 0 if c["passed"] else 1
    if a.cmd == "test-alert":
        out = notify.test(store, load_config(a.config)["_sinks"], now_ms())
        print(json.dumps(out, indent=2, sort_keys=True))
        return 0 if any(x["step"] == 1 and x["result"] == "delivered" for x in out) else 1
    if a.cmd == "status":
        print(json.dumps(status(store), indent=2, sort_keys=True))
        return 0
    try:
        if a.cmd == "ack":
            incident.ack(store, [notify.MockSink("cli")], a.incident_id, actor=a.actor, eta=a.eta, at_ms=now_ms())
        else:
            incident.reset(store, [notify.MockSink("cli")], a.incident_id, actor=a.actor, reason=a.reason,
                           at_ms=now_ms())
    except incident.IncidentError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"ok": True, a.cmd: a.incident_id}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
