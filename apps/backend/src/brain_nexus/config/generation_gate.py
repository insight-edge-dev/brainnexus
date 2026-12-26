"""May this SERVER make real AI content for clients? (Mission 45, PROPOSED ADR-0076; beyond RC4, pre-T00.) Closed by default.

Development needs no record; this module is asked for staging and production only. A server opens with one file,
``BN_GENERATION_GATE_FILE``, that people wrote and signed outside this system:

* it names exactly this environment, this release (the commit of the installed release manifest) and ADR-0076 as ACCEPTED;
* it is in force for at most 92 days;
* production: it names the evidence of the gates T19, T47 and T50, each with its digest;
* it carries valid Ed25519 signatures of different people in the roles ``REQUIRED`` asks for.

The public keys that count are in ``generation_gate_signers.json`` next to this file. The list is part of the reviewed code and is
EMPTY: until the owner adds keys by a reviewed change, every record is refused, whatever a server is given. A valid record switches
nothing on by itself: the switches, the approved budget of the client and each check of the gateway come after it.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

FILE_ENV = "BN_GENERATION_GATE_FILE"
WORKER_ENV = "BN_GENERATION_WORKER_ENABLED"
FORMAT, DECISION = "bn-generation-gate/1", "ADR-0076"
SIGNERS = Path(__file__).with_name("generation_gate_signers.json")
MAX_DAYS = 92
REQUIRED = {"staging": ("account_owner", "independent_reviewer"),
            "production": ("account_owner", "independent_reviewer", "release_human")}
EVIDENCE = {"staging": (), "production": ("T19", "T47", "T50")}
_SHA = re.compile(r"^[0-9a-f]{64}$")
_worker = False  # set by the generation worker's own start only


def this_is_the_worker() -> None:
    """Called by ``workflows.worker_main`` for the role ``generation``. No other program may hold the real switch on a server."""
    global _worker
    _worker = True


def signed_bytes(record: Mapping[str, Any], key_id: str, role: str, signed_at: str) -> bytes:
    from brain_nexus.core.release_manifest import canonical

    return canonical({"record": {k: v for k, v in record.items() if k != "signatures"}, "key_id": key_id, "role": role,
                      "signed_at": signed_at})


def _time(v: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else None


def _signed_by(record: Mapping[str, Any], sig: Any, signers: list[Mapping[str, Any]]) -> tuple[str, str] | None:
    """(role, person) of a valid signature with a registered key, else None."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    try:
        key = next(s for s in signers if s["key_id"] == sig["key_id"] and s["role"] == sig["role"] and not s.get("revoked_at"))
        pub = load_pem_public_key(str(key["public_key_pem"]).encode())
        if not isinstance(pub, Ed25519PublicKey) or _time(sig["signed_at"]) is None or not key["person_ref"]:
            return None
        pub.verify(base64.b64decode(str(sig["signature"]), validate=True),
                   signed_bytes(record, sig["key_id"], sig["role"], sig["signed_at"]))
        return str(sig["role"]), str(key["person_ref"])
    except (StopIteration, InvalidSignature, KeyError, TypeError, ValueError, binascii.Error):
        return None


def check(record: Any, environment: str, *, signers: list[Mapping[str, Any]], commit: str | None, now: datetime | None = None
          ) -> list[str]:
    """Every reason why this record does not open ``environment``. Pure."""
    now = now or datetime.now(timezone.utc)
    if environment not in REQUIRED:
        return ["GATE_ENVIRONMENT_UNKNOWN"]
    if not isinstance(record, Mapping) or record.get("format") != FORMAT:
        return ["GATE_RECORD_UNREADABLE"]
    out: list[str] = []
    if record.get("environment") != environment:
        out.append("GATE_FOR_ANOTHER_ENVIRONMENT")
    d = record.get("decision")
    if not isinstance(d, Mapping) or d.get("id") != DECISION or d.get("status") != "ACCEPTED":
        out.append("GATE_DECISION_NOT_ACCEPTED")
    if not commit or record.get("release_commit") != commit:
        out.append("GATE_FOR_ANOTHER_RELEASE")
    since, until = _time(record.get("valid_from")), _time(record.get("valid_until"))
    if since is None or until is None or not timedelta(0) < until - since <= timedelta(days=MAX_DAYS):
        out.append("GATE_PERIOD_INVALID")
    elif not since <= now < until:
        out.append("GATE_NOT_IN_FORCE")
    rows = record.get("evidence") or []
    have = {str(e.get("gate")) for e in rows if isinstance(e, Mapping) and e.get("ref") and _SHA.match(str(e.get("sha256")))} \
        if isinstance(rows, list) else set()
    out += [f"GATE_EVIDENCE_MISSING: {g}" for g in EVIDENCE[environment] if g not in have]
    sigs = record.get("signatures")
    by = dict(x for x in (_signed_by(record, s, signers) for s in (sigs if isinstance(sigs, list) else [])) if x)
    out += [f"GATE_SIGNATURE_MISSING: {r}" for r in REQUIRED[environment] if r not in by]
    people = [by[r] for r in REQUIRED[environment] if r in by]
    if len(set(people)) != len(people):
        out.append("GATE_SIGNED_TWICE_BY_ONE_PERSON")
    return out


def problems(environ: Mapping[str, str] | None = None) -> list[str]:
    """Why this server may not make real content for clients; empty = the gate is open."""
    from brain_nexus.config.environment import ConfigError, canonical_env

    env = os.environ if environ is None else environ
    try:
        name = canonical_env(env.get("BN_ENV"))
    except ConfigError:
        return ["GATE_ENVIRONMENT_UNKNOWN"]
    if not (p := (env.get(FILE_ENV) or "").strip()):
        return ["GATE_RECORD_MISSING"]
    try:
        record = json.loads(Path(p).read_text(encoding="utf-8"))
        signers = json.loads(SIGNERS.read_text(encoding="utf-8"))["signers"]
    except (OSError, ValueError, KeyError):
        return ["GATE_RECORD_UNREADABLE"]
    from brain_nexus.core.release_manifest import installed  # here: tools/ci/topology_check.py runs without the packages

    return check(record, name, signers=signers, commit=((installed() or {}).get("source") or {}).get("commit"))


def real_allowed(environ: Mapping[str, str] | None = None) -> bool:
    """May ``BN_PROVIDER_REAL_ENABLED=1`` stand in the settings of THIS program on a server? Only in the generation worker, and
    only with the gate record. The API and every other worker are always refused."""
    env = os.environ if environ is None else environ
    return _worker and (env.get(WORKER_ENV) or "").strip() == "1" and not problems(env)


__all__ = ["DECISION", "EVIDENCE", "FILE_ENV", "FORMAT", "MAX_DAYS", "REQUIRED", "SIGNERS", "check", "problems", "real_allowed",
           "signed_bytes", "this_is_the_worker"]
