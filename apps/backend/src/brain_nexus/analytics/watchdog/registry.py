"""Expected-service registry: what must send heartbeats, how often and from when (T22: "register expected
service, cadence and start time before startup").

A registration is immutable: registering the same service again with an identical definition is a no-op;
a different definition is refused (``RegistrationConflict``) instead of silently changing what is
monitored. Owner and escalation entries are lane roles; named people stay PENDING until H0 assigns them.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlparse

from brain_nexus.analytics.watchdog.store import WatchdogStore

SERVICE_ID = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
SCOPE = re.compile(r"^(global|[a-z0-9][a-z0-9_.-]*(/[a-z0-9][a-z0-9_.-]*){0,2})$")
SEVERITIES = ("SEV1", "SEV2", "SEV3")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class RegistrationError(ValueError):
    pass


class RegistrationConflict(RegistrationError):
    pass


@dataclass(frozen=True)
class ExpectedService:
    service_id: str
    target: str               # loopback http(s) URL the watchdog probes (dev); see heartbeat.probe
    cadence_s: int
    grace_s: int
    start_delay_s: int        # first heartbeat expected by registration + start_delay + cadence + grace
    owner_role: str
    severity: str = "SEV2"
    scope: str = "global"     # what an incident freezes: global | tenant | tenant/brand | tenant/brand/property
    escalation: tuple[str, ...] = field(default_factory=tuple)
    ack_timeout_s: int = 300

    def validate(self) -> None:
        if not SERVICE_ID.match(self.service_id):
            raise RegistrationError(f"invalid service_id {self.service_id!r}")
        if not SCOPE.match(self.scope):
            raise RegistrationError(f"invalid scope {self.scope!r}")
        if self.severity not in SEVERITIES:
            raise RegistrationError(f"severity must be one of {SEVERITIES}")
        if not (1 <= self.cadence_s <= 86_400) or not (0 <= self.grace_s <= 86_400):
            raise RegistrationError("cadence_s must be 1..86400 and grace_s 0..86400")
        if not (0 <= self.start_delay_s <= 86_400) or not (1 <= self.ack_timeout_s <= 86_400):
            raise RegistrationError("start_delay_s must be 0..86400 and ack_timeout_s 1..86400")
        if not self.owner_role.strip() or not self.escalation:
            raise RegistrationError("owner_role and a non-empty escalation chain are required")
        require_loopback(self.target)

    def definition(self) -> dict[str, Any]:
        d = asdict(self)
        d["escalation"] = list(self.escalation)
        return d

    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.definition(), sort_keys=True).encode()).hexdigest()

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> ExpectedService:
        allowed = set(cls.__dataclass_fields__)
        unknown = set(raw) - allowed
        if unknown:
            raise RegistrationError(f"unknown service fields: {sorted(unknown)}")
        data = dict(raw)
        data["escalation"] = tuple(data.get("escalation") or ())
        return cls(**data)


def probe_hosts(environ: dict[str, str] | None = None) -> frozenset[str]:
    """Extra internal host names from ``BN_WATCHDOG_PROBE_HOSTS`` (comma list). Read here, not through the
    application's settings layer: the watchdog stays an independent process with no application imports (T22)."""
    import os

    raw = (os.environ if environ is None else environ).get("BN_WATCHDOG_PROBE_HOSTS", "")
    hosts = {h.strip().lower() for h in raw.split(",") if h.strip()}
    if any(not re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", h) for h in hosts):
        raise RegistrationError("BN_WATCHDOG_PROBE_HOSTS contains an invalid host name")
    return frozenset(hosts)


def require_loopback(url: str) -> None:
    """Probes reach this machine, plus only the internal service host names explicitly allow-listed in
    ``BN_WATCHDOG_PROBE_HOSTS`` (deployment network, e.g. ``backend``). Anything else is refused."""
    u = urlparse(url)
    allowed = LOOPBACK_HOSTS | probe_hosts()
    if u.scheme not in {"http", "https"} or (u.hostname or "").lower() not in allowed:
        raise RegistrationError(f"target must be a loopback or allow-listed internal http(s) URL: {url!r}")


def register(store: WatchdogStore, svc: ExpectedService, *, actor: str, now_ms: int) -> bool:
    """Returns True when newly registered, False when an identical registration already exists."""
    svc.validate()
    sha = svc.sha256()
    with store.tx() as c:
        row = c.execute("SELECT definition_sha256 FROM services WHERE service_id=?", (svc.service_id,)).fetchone()
        if row is not None:
            if row["definition_sha256"] != sha:
                raise RegistrationConflict(f"{svc.service_id} is already registered with a different definition")
            return False
        c.execute(
            "INSERT INTO services (service_id, scope, target, cadence_s, grace_s, start_time_ms, owner_role,"
            " severity, escalation, ack_timeout_s, definition_sha256, registered_at_ms, registered_by)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (svc.service_id, svc.scope, svc.target, svc.cadence_s, svc.grace_s, now_ms + svc.start_delay_s * 1000,
             svc.owner_role, svc.severity, json.dumps(list(svc.escalation)), svc.ack_timeout_s, sha, now_ms, actor))
        store.journal(c, now_ms, "service.registered", {"service_id": svc.service_id, "definition_sha256": sha,
                                                        "registered_by": actor})
    return True


def services(store: WatchdogStore) -> list[dict[str, Any]]:
    out = store.rows("SELECT * FROM services ORDER BY service_id")
    for r in out:
        r["escalation"] = json.loads(r["escalation"])
    return out


def get(store: WatchdogStore, service_id: str) -> dict[str, Any] | None:
    rows = [r for r in services(store) if r["service_id"] == service_id]
    return rows[0] if rows else None
