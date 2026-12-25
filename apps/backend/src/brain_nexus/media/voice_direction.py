"""How a voice speaks: pace, delivery and the pronunciation list of a brand (Avatar & Voice Studio, Mission 44, beyond RC4;
migration 0059; sandbox, pre-T00).

Pace and delivery are ordinary preferences (``provider_pipeline``: every level from platform to the single request). The
pronunciations belong to a brand: how a name or an abbreviation is to be said. They change only the text the voice reads,
never the script, the captions or what is approved in writing; which ones applied is kept with the run's choice, so whoever
listens to the piece can see them. Numbers cannot be respelled: an amount or a rate is always read as it is written.

What ElevenLabs documents (read 2026-12-26): ``stability`` 0..1, lower is more expressive; ``speed`` 0.7..1.2, not on v3 and
v4; ``style`` is best left at 0 and is not used here. What a model cannot do is left out of the order and said so.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.connectors.speech_models import FIXED_PACE
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, is_platform_admin, require_client_admin
from brain_nexus.core.taxonomy import audit_event

Pace = Literal["slower", "normal", "faster"]
Delivery = Literal["steady", "natural", "expressive"]
SPEED = {"slower": 0.9, "faster": 1.1}
STABILITY = {"steady": 0.75, "expressive": 0.3}
NO_PACE = FIXED_PACE  # nor any other delivery than their own or a very even one
MAX_WORDS = 200  # active entries per brand
_EDGE = r"[\w\u0900-\u097F]"  # Hindi vowel signs are no word characters for ``re``


class Say(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    written: str = Field(min_length=2, max_length=60)
    spoken: str = Field(min_length=1, max_length=120)


class Direction(BaseModel):
    """What the run was asked for. The default changes nothing in an order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pace: Pace = "normal"
    delivery: Delivery = "natural"
    say: tuple[Say, ...] = Field(default=(), max_length=MAX_WORDS)

    @property
    def plain(self) -> bool:
        return self.pace == "normal" and self.delivery == "natural" and not self.say

    def settings(self, model_id: str) -> dict[str, float]:
        """``voice_settings`` of the request; nothing for what was not asked or what the model does not take."""
        if model_id in NO_PACE:
            return {"stability": 1.0} if self.delivery == "steady" else {}
        return {**({"speed": SPEED[self.pace]} if self.pace in SPEED else {}),
                **({"stability": STABILITY[self.delivery]} if self.delivery in STABILITY else {})}

    def notes(self, model_id: str | None, narrator: str) -> list[str]:
        if self.plain:
            return []
        if narrator != "elevenlabs":
            return ["Pace, delivery and pronunciations are used by ElevenLabs voices only; this piece has another narrator."]
        out = []
        if model_id in NO_PACE and self.pace != "normal":
            out.append("The chosen speech model has no setting for the pace: the voice keeps its own.")
        if model_id in NO_PACE and self.delivery == "expressive":
            out.append("The chosen speech model is expressive by itself: nothing is added.")
        return out

    def spoken(self, script: str) -> str:
        """The text the voice reads. Each word is looked up once; a replacement is never replaced again."""
        if not self.say:
            return script
        exact = {s.written: s.spoken for s in self.say}
        loose = {s.written.lower(): s.spoken for s in self.say if not _abbreviation(s.written)}
        words = sorted(exact, key=len, reverse=True)
        find = re.compile(rf"(?<!{_EDGE})(?:{'|'.join(re.escape(w) for w in words)})(?!{_EDGE})", re.IGNORECASE)

        def put(m: re.Match[str]) -> str:
            got = exact.get(m.group(0)) or loose.get(m.group(0).lower())
            return got if got is not None else m.group(0)

        return find.sub(put, script)

    def used_in(self, script: str) -> list[Say]:
        return [s for s in self.say if self.model_copy(update={"say": (s,)}).spoken(script) != script]


def _abbreviation(w: str) -> bool:
    """SIP is not "sip": an abbreviation is found only as it is written."""
    return sum(c.isupper() for c in w) >= 2


def _clean(v: str, what: str) -> str:
    v = " ".join(unicodedata.normalize("NFC", v).split())
    if not v or any(not (c.isalpha() or unicodedata.category(c) in ("Mn", "Mc") or c in " -'’.&\u200c\u200d") for c in v):
        raise ClientError(422, "PRONUNCIATION_INVALID", f"{what}: use letters only. Numbers are always read as they are written")
    if not any(c.isalpha() for c in v):
        raise ClientError(422, "PRONUNCIATION_INVALID", f"{what}: there is no word in it")
    return v


def of_brand(conn: Any, tenant: str, brand: str, language: str) -> tuple[Say, ...]:
    """The active entries for one language; an entry without a language counts for all."""
    rows = conn.execute(text(
        "SELECT written, spoken FROM voice_pronunciations WHERE tenant_id=:t AND brand_id=:b AND retired_at IS NULL"
        " AND (language IS NULL OR language=:l) ORDER BY language NULLS FIRST, written"),
        {"t": tenant, "b": brand, "l": language.split("-")[0]}).all()
    return tuple(Say(written=w, spoken=s) for w, s in {r[0]: r[1] for r in rows}.items())  # the language's own entry wins


def direction(db: Any, tenant: str, brand: str, language: str, sel: Any) -> Direction:
    with db.scoped(tenant, brand) as conn:
        return Direction(pace=sel.pace, delivery=sel.delivery, say=of_brand(conn, tenant, brand, language))


@dataclass
class Pronunciations:
    db: Any
    settings: Any

    def _at(self, p: Principal, tenant_id: str | None, brand_id: str | None) -> tuple[str, str]:
        from brain_nexus.media.studio_library import Library

        t, b = Library(self.db, self.settings).scope(p, tenant_id, brand_id)
        if b is None:
            raise ClientError(422, "BRAND_REQUIRED", "a pronunciation belongs to a brand")
        return t, b

    @staticmethod
    def _may_change(p: Principal, t: str) -> bool:
        try:
            Pronunciations._writer(p, t)
        except ClientError:
            return False
        return True

    @staticmethod
    def _writer(p: Principal, t: str) -> None:
        require_client_admin(p, t)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "a person decides how a word is said")

    def list(self, p: Principal, *, tenant_id: str | None, brand_id: str | None) -> dict[str, Any]:
        t, b = self._at(p, tenant_id, brand_id)
        with self.db.scoped(t, b) as conn:
            rows = conn.execute(text(
                "SELECT pronunciation_id::text AS pronunciation_id, language, written, spoken, created_by, created_at"
                " FROM voice_pronunciations WHERE tenant_id=:t AND brand_id=:b AND retired_at IS NULL ORDER BY lower(written),"
                " language NULLS FIRST"), {"t": t, "b": b}).mappings()
            return {"tenant_id": t, "brand_id": b, "items": [dict(r) for r in rows], "may_change": self._may_change(p, t),
                    "most": MAX_WORDS}

    def add(self, p: Principal, *, tenant_id: str | None, brand_id: str | None, written: str, spoken: str,
            language: str | None) -> dict[str, Any]:
        """A new entry; one for the same word and language is ended and replaced, both stay on record."""
        t, b = self._at(p, tenant_id, brand_id)
        self._writer(p, t)
        w, s = _clean(written, "The word"), _clean(spoken, "How it is said")
        if len(w) < 2 or w == s:
            raise ClientError(422, "PRONUNCIATION_INVALID", "name a word of at least two letters and another way to say it")
        with self.db.scoped(t, b) as conn:
            claim(conn, t, b, platform=is_platform_admin(p))
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('voice_pronunciations:' || :b, 0))"), {"b": b})
            self._end(conn, p, "lower(written)=lower(:w) AND language IS NOT DISTINCT FROM :l", {"t": t, "b": b, "w": w, "l": language})
            if conn.execute(text("SELECT count(*) FROM voice_pronunciations WHERE tenant_id=:t AND brand_id=:b AND retired_at IS"
                                 " NULL"), {"t": t, "b": b}).scalar_one() >= MAX_WORDS:
                raise ClientError(409, "PRONUNCIATIONS_FULL", f"a brand has at most {MAX_WORDS} entries")
            i = str(uuid.uuid4())
            conn.execute(text(
                "INSERT INTO voice_pronunciations (pronunciation_id, tenant_id, brand_id, language, written, spoken, created_by)"
                " VALUES (CAST(:i AS uuid), :t, :b, :l, :w, :s, :who)"),
                {"i": i, "t": t, "b": b, "l": language, "w": w, "s": s, "who": p.actor_id})
            audit_event(conn, self.settings, tenant=t, brand=b, actor=p.actor_id, event_type="voice.pronunciation.set", ref=i,
                        detail={"language": language, "written": w, "spoken": s})
        return self.list(p, tenant_id=tenant_id, brand_id=b)

    def end(self, p: Principal, pronunciation_id: str, *, tenant_id: str | None, brand_id: str | None) -> dict[str, Any]:
        t, b = self._at(p, tenant_id, brand_id)
        self._writer(p, t)
        with self.db.scoped(t, b) as conn:
            claim(conn, t, b, platform=is_platform_admin(p))
            if not self._end(conn, p, "pronunciation_id::text = :i", {"t": t, "b": b, "i": pronunciation_id}):
                raise ClientError(404, "NOT_FOUND", "pronunciation not found")
            audit_event(conn, self.settings, tenant=t, brand=b, actor=p.actor_id, event_type="voice.pronunciation.ended",
                        ref=pronunciation_id, detail={})
        return self.list(p, tenant_id=tenant_id, brand_id=b)

    @staticmethod
    def _end(conn: Any, p: Principal, which: str, args: Mapping[str, Any]) -> int:
        return conn.execute(text("UPDATE voice_pronunciations SET retired_at=clock_timestamp(), retired_by=:who WHERE tenant_id=:t"
                                 f" AND brand_id=:b AND retired_at IS NULL AND {which}"), {**args, "who": p.actor_id}).rowcount


def of_record(raw: Any) -> Direction:
    """The direction kept with a run's choice; an older choice has none."""
    return Direction.model_validate(raw) if isinstance(raw, dict) else Direction()


def longest(d: Direction, texts: Iterable[str], limit: int) -> int:
    """How long a part of the script may be so that what is read still fits into one request."""
    grown = max((len(d.spoken(t)) / len(t) for t in texts if t), default=1.0)
    return limit if grown <= 1 else max(200, int(limit / (grown * 1.5)))


__all__ = ["Delivery", "Direction", "MAX_WORDS", "NO_PACE", "Pace", "Pronunciations", "Say", "direction", "longest", "of_brand", "of_record"]
