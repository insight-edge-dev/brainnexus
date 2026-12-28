"""ElevenLabs credits of real speech requests: estimated, reserved, compared with the balance, reconciled (beyond RC4).

The balance is what the account itself said last (a reading in the database or the account file, the newer one), less what
our own requests hold or used since then. The gateway asks inside the transaction that reserves the money, one order at a
time, and refuses what the balance does not cover. Credits are counted besides dollars: a paid plan includes them, and we
never go into usage beyond them, whatever the account would allow.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import speech_models as sm

PROVIDER = "elevenlabs"
EXCEEDED, UNKNOWN = "CREDITS_EXCEEDED", "CREDITS_NOT_KNOWN"


@dataclass(frozen=True)
class Balance:
    allowed: int
    used: int          # as the account said at ``read_at``
    read_at: datetime
    held: int          # open requests of ours
    spent: int         # finished requests of ours since then

    @property
    def left(self) -> int:
        return max(0, self.allowed - self.used - self.held - self.spent)

    def view(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "used": self.used, "read_at": self.read_at, "held": self.held,
                "spent_since": self.spent, "left": self.left}


def balance(conn: Connection, facts: Any = None, *, lock: bool = False) -> Balance | None:
    """``facts``: ``provider_accounts.AccountFacts``. ``None``: nobody read the balance yet."""
    a = getattr(facts, "elevenlabs", None)
    have = a is not None and a.credits_used is not None and a.credits_allowed is not None
    r = conn.execute(text("SELECT allowed, used, read_at, held, spent FROM provider_credits(:p, :u, :a, :t, :l)"),
                     {"p": PROVIDER, "u": a.credits_used if have else None, "a": a.credits_allowed if have else None,
                      "t": facts.read_at if have else None, "l": lock}).first()
    return None if r is None or r[2] is None else Balance(int(r[0]), int(r[1]), r[2], int(r[3]), int(r[4]))


def voice_rate(conn: Connection, voice_id: str) -> float | None:
    """The factor a Voice Library owner may have set, as the provider stated it."""
    v = conn.execute(text("SELECT facts->>'rate' FROM provider_people WHERE provider_id='elevenlabs' AND kind='voice' AND"
                          " person_id=:v"), {"v": voice_id}).scalar()
    return float(v) if v is not None else None


def needed(conn: Connection, request: Any) -> int:
    """The most credits this request can use."""
    m = sm.catalogue(sm.stored(conn)).get(request.model_id or sm.DEFAULT)
    return sm.credits(m, sum(len(t) for t in request.input_texts),
                      voice_rate=voice_rate(conn, str(request.options.get("voice_id") or "")))


def used(response: Any) -> int | None:
    v = (response.output_json or {}).get("character_cost_reported") if isinstance(response.output_json, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


__all__ = ["Balance", "EXCEEDED", "UNKNOWN", "balance", "needed", "used", "voice_rate"]
