"""When a provider's voice stops (Mission 44, beyond RC4). One place for announced ends; the dates are in
``voice_ends.json`` (another file: ``BN_VOICE_ENDS``), never in code.

The provider's own date for one voice comes first. Without it an announced end of the voice's whole category counts, unless
the account still listed the voice after that day: then the announcement did not come true for it."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

ENV = "BN_VOICE_ENDS"


@dataclass(frozen=True)
class End:
    on: date            # the last day it can be used, or the day its owner switches it off
    announced: bool     # True: for the whole category; False: the provider names this voice

    @property
    def note(self) -> str:
        day = f"{self.on.day} {self.on:%b %Y}"
        return f"This voice is announced to end on {day}." if self.announced else f"Its owner ends this voice on {day}."


def announced(environ: Mapping[str, str] | None = None) -> dict[str, dict[str, date]]:
    raw = (os.environ if environ is None else environ).get(ENV)
    data = json.loads((Path(raw) if raw else Path(__file__).with_suffix(".json")).read_text(encoding="utf-8"))
    return {p: {c: date.fromisoformat(x["ends_on"]) for c, x in rows.items()} for p, rows in data.items() if p != "schema"}


def end_of(provider: str, category: str | None, ends_at_unix: int | None, *, seen_at: datetime | None = None) -> End | None:
    """``seen_at``: when the account last listed the voice. ``None``: nothing says that it ends."""
    if ends_at_unix is not None:
        return End(datetime.fromtimestamp(ends_at_unix, timezone.utc).date(), False)
    on = announced().get(provider, {}).get(category or "")
    return None if on is None or (seen_at is not None and seen_at.date() > on) else End(on, True)


def over(end: End | None, now: datetime | None = None) -> bool:
    """Only announced ends: the provider's own moment is compared to the second where it is read."""
    return end is not None and end.announced and (now or datetime.now(timezone.utc)).date() > end.on


__all__ = ["ENV", "End", "announced", "end_of", "over"]
