"""One free question to a provider: does this key work, and for what? (PROPOSED ADR-0085; beyond RC4, pre-T00)

Fixed addresses, ``GET`` without a body, no redirect, no second try. An order, an upload or a change of the account cannot be expressed
here. Of the answer only the plan and the kinds of work are kept; no account name, id, e-mail address or balance.

OpenAI ``/v1/models`` · ElevenLabs ``/v1/user/subscription`` and ``/v1/models`` · HeyGen ``/v3/users/me``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.connectors.adapters.heygen_adapter import StdlibTransport, Transport, TransportError

HOST = {"openai": "https://api.openai.com", "elevenlabs": "https://api.elevenlabs.io", "heygen": "https://api.heygen.com"}
ASK = {"openai": ("/v1/models",), "elevenlabs": ("/v1/user/subscription", "/v1/models"), "heygen": ("/v3/users/me",)}
HEADER = {"openai": ("Authorization", "Bearer "), "elevenlabs": ("xi-api-key", ""), "heygen": ("X-Api-Key", "")}
MAX_ANSWER = 4 * 1024 * 1024
OK, REFUSED, NO_RIGHT, BUSY, NOT_REACHED, FAULT, ODD = "OK", "KEY_REJECTED", "NOT_PERMITTED", "RATE_LIMITED", "PROVIDER_NOT_REACHED", "PROVIDER_ERROR", "ANSWER_NOT_READABLE"
AGAIN = frozenset({BUSY, NOT_REACHED, FAULT, ODD})  # says nothing about the key: the worker asks again later
_PLAN = re.compile(r"^[\w .+-]{1,60}$")


@dataclass(frozen=True)
class Checked:
    ok: bool
    code: str
    facts: dict[str, Any] = field(default_factory=dict)


def _get(provider: str, path: str, key: str, transport: Transport) -> tuple[str, Any]:
    name, before = HEADER[provider]
    try:
        r = transport.request("GET", HOST[provider] + path, headers={name: before + key, "Accept": "application/json"}, body=None,
                              connect_timeout_s=5.0, read_timeout_s=20.0, max_bytes=MAX_ANSWER)
    except TransportError:
        return NOT_REACHED, None
    if r.status == 401 and b"missing_permissions" in r.body[:4000]:  # ElevenLabs: a good key without the right to read the account
        return NO_RIGHT, None
    if r.status != 200:
        return {401: REFUSED, 403: NO_RIGHT, 429: BUSY}.get(r.status, FAULT), None
    try:
        return OK, json.loads(r.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ODD, None


def _plan(v: Any) -> str | None:
    return v if isinstance(v, str) and _PLAN.fullmatch(v) else None


def _openai(answers: list[Any], needed: Iterable[str]) -> dict[str, Any] | None:
    rows = answers[0].get("data") if isinstance(answers[0], dict) else None
    if not isinstance(rows, list):
        return None
    have = {r["id"] for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)}
    can = [w for w, look in (("texts", r"^(gpt-\d|o\d)"), ("pictures", r"image"), ("speech", r"tts"), ("films", r"^sora")) if any(re.search(look, x) for x in have)]
    return {"can": can, "missing_models": sorted(set(needed) - have)[:20]}


def _elevenlabs(answers: list[Any], needed: Iterable[str]) -> dict[str, Any] | None:
    if not isinstance(answers[0], dict) or not isinstance(answers[1], list):
        return None
    have = {r["model_id"]: r.get("can_do_text_to_speech") is True for r in answers[1] if isinstance(r, dict) and isinstance(r.get("model_id"), str)}
    return {"can": ["speech"] if any(have.values()) else [], "plan": _plan(answers[0].get("tier")), "missing_models": sorted(set(needed) - set(have))[:20]}


def _heygen(answers: list[Any], needed: Iterable[str]) -> dict[str, Any] | None:
    d = answers[0].get("data", answers[0]) if isinstance(answers[0], dict) else None
    if not isinstance(d, dict):
        return None
    sub = d.get("subscription")
    return {"can": ["presenter films"], "plan": _plan(sub.get("plan")) if isinstance(sub, dict) else None}  # it has no list of models by key


_READ = {"openai": _openai, "elevenlabs": _elevenlabs, "heygen": _heygen}


def check(provider: str, key: str, *, needed: Iterable[str] = (), transport: Transport | None = None) -> Checked:
    """``needed``: the models of the confirmed price list; those this key does not reach are named."""
    t, answers = transport or StdlibTransport(), []
    for path in ASK[provider]:
        code, got = _get(provider, path, key, t)
        if code != OK:
            return Checked(False, code)
        answers.append(got)
    facts = _READ[provider](answers, needed)
    return Checked(False, ODD) if facts is None else Checked(True, OK, {k: v for k, v in facts.items() if v})


__all__ = ["AGAIN", "ASK", "Checked", "HOST", "check"]
