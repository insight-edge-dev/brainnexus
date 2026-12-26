"""ElevenLabs speech models: what is documented, what the account's own list says, and which one speaks a piece
(Avatar & Voice Studio, operator-approved 2026-12-25, beyond RC4; sandbox, pre-T00).

``DOCUMENTED`` comes from the public pages (elevenlabs.io/docs models and text-to-dialogue, elevenlabs.io/pricing/api; read
2026-12-25). ``GET /v1/models`` of the account (``provider_speech_models``) is laid over it: a model the account does not
list cannot be ordered, and the credit factor the account states counts instead of the documented one. A price or factor
nobody stated is ``None`` ("not known"), never 0.

``choose`` is a fixed set of rules, no model decides anything. A named model is used or refused with its reason; another
one is never put in its place. Choosing authorizes nothing: the gateway asks for its own activation, rate and limits.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import Connection, text

AUTOMATIC = "automatic"
DEFAULT = "eleven_multilingual_v2"
READ = "read 2026-12-25"
PRICE_SOURCE = f"elevenlabs.io/pricing/api ({READ}), the same on every plan"


@dataclass(frozen=True)
class SpeechModel:
    model_id: str
    name: str
    languages: frozenset[str]            # of the languages this product uses (en, hi)
    max_characters: int                  # per request
    route: str                           # speech | dialogue | live
    microcredits_per_character: int | None
    credits_per_character: float | None
    good_for: str
    account: str = "NOT_READ"            # LISTED | NOT_LISTED | NEEDS_ACCESS | NOT_READ
    factor_from: str = "documentation"   # or "account"

    @property
    def usable(self) -> str | None:
        """Why the product cannot order with it (``None``: it can)."""
        if self.route == "live":
            return "ElevenLabs offers it only for live conversations, not for finished files"
        if self.account == "NOT_LISTED":
            return "the account's own model list does not contain it"
        if self.account == "NEEDS_ACCESS":
            return "ElevenLabs has not opened it to this account"
        return None


_EN_HI = frozenset({"en", "hi"})
DOCUMENTED: dict[str, SpeechModel] = {m.model_id: m for m in (
    SpeechModel("eleven_multilingual_v2", "Multilingual v2", _EN_HI, 10_000, "speech", 80, 1.0,
                "the most even voice over long texts"),
    SpeechModel("eleven_v4", "Eleven v4", _EN_HI, 2_000, "dialogue", 80, 1.0,
                "the most expressive one; recommended by ElevenLabs for narration"),
    SpeechModel("eleven_v3", "Eleven v3", _EN_HI, 5_000, "speech", 80, 1.0, "expressive speech"),
    SpeechModel("eleven_flash_v2_5", "Flash v2.5", _EN_HI, 40_000, "speech", 40, 0.5, "fast, at half the price"),
    SpeechModel("eleven_flash_v2", "Flash v2", frozenset({"en"}), 30_000, "speech", 40, 0.5, "fast, at half the price, English only"),
    SpeechModel("eleven_v4_turbo", "Eleven v4 Turbo", _EN_HI, 2_000, "live", 40, None, "live conversations"),
    SpeechModel("eleven_v3_conversational", "Eleven v3 Conversational", _EN_HI, 5_000, "live", 40, 0.5, "live conversations"),
)}
USABLE = tuple(k for k, m in DOCUMENTED.items() if m.route != "live")
OPTIONS = (*USABLE[:1], AUTOMATIC, *USABLE[1:])
FIXED_PACE = frozenset({"eleven_v3", "eleven_v4"})  # no ``speed`` in their settings (documentation, read 2026-12-26)
LONG = 2_000  # characters: from here on an even voice matters more than expression, and v4 would need several requests


def stored(conn: Connection) -> dict[str, dict[str, Any]]:
    """The account's own list as it was last read (public facts, no account data)."""
    return {r["model_id"]: dict(r) for r in conn.execute(text(
        "SELECT model_id, name, speaks, languages, max_characters, credits_per_character, needs_access, available, read_at"
        " FROM provider_speech_models WHERE provider_id='elevenlabs'")).mappings()}


def catalogue(rows: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, SpeechModel]:
    """The documented models with what the account says about them. Only the lower limit of two counts."""
    if not rows:
        return dict(DOCUMENTED)
    out = {}
    for k, m in DOCUMENTED.items():
        r = rows.get(k)
        if r is None or not r["available"] or not r["speaks"]:
            out[k] = replace(m, account="NOT_LISTED")
            continue
        f = r["credits_per_character"]
        said = {str(x).split("-")[0].lower() for x in r["languages"]}
        out[k] = replace(m, account="NEEDS_ACCESS" if r["needs_access"] else "LISTED",
                         languages=m.languages & said if said else m.languages,
                         max_characters=min(m.max_characters, int(r["max_characters"] or m.max_characters)),
                         credits_per_character=float(f) if f is not None else m.credits_per_character,
                         factor_from="account" if f is not None else "documentation")
    return out


def credits(model: SpeechModel | None, characters: int, *, voice_rate: float | None = None) -> int:
    """The most credits a request can use. A factor that is not known counts as at least 1; never as nothing."""
    f = model.credits_per_character if model and model.credits_per_character is not None else 1.0
    return math.ceil(characters * f * max(1.0, voice_rate or 1.0))


@dataclass
class ModelChoice:
    model_id: str | None
    automatic: bool
    reasons: list[str] = field(default_factory=list)
    passed_over: list[dict[str, str]] = field(default_factory=list)

    def record(self) -> dict[str, Any]:
        return {"model_id": self.model_id, "automatic": self.automatic, "reasons": self.reasons,
                "passed_over": self.passed_over}


def _order(quality: str, characters: int | None) -> tuple[Iterable[str], str]:
    if quality == "economy":
        return ("eleven_flash_v2_5", "eleven_multilingual_v2"), "economy quality: the cheapest model first"
    if (characters or 0) > LONG:
        return ("eleven_multilingual_v2", "eleven_v3", "eleven_flash_v2_5"), \
            "a long text: ElevenLabs calls this model the most stable one for long-form"
    if quality == "premium":
        return ("eleven_v4", "eleven_v3", "eleven_multilingual_v2"), \
            "premium quality and a short text: the most expressive model first"
    return ("eleven_multilingual_v2", "eleven_v3", "eleven_flash_v2_5"), "standard quality"


def choose(wanted: str | None, *, language: str, quality: str = "standard", characters: int | None = None,
           models: Mapping[str, SpeechModel] | None = None, simulated: bool = True, priced: Collection[str] | None = None,
           left_microcredits: int | None = None, left_credits: int | None = None, default: str = DEFAULT,
           paced: bool = False) -> ModelChoice:
    """``priced``: models with a rate the owner verified (``None``: not asked). Speed is no criterion: a finished file is
    made once, nobody waits for its first sound. ``paced``: the voice is to speak slower or faster than usual."""
    models = models or DOCUMENTED
    lang = language.split("-")[0]
    named = wanted not in (None, AUTOMATIC)
    keys, why = ((wanted or default,), "the model is chosen in the settings" if named else
                 "the model of the provider settings") if wanted != AUTOMATIC else _order(quality, characters)
    out = ModelChoice(None, wanted == AUTOMATIC, [why])
    for k in keys:
        m = models.get(str(k))
        no = "the product does not know this model" if m is None else m.usable
        if m is not None and no is None and lang not in m.languages:
            no = f"is not documented for {lang!r}"
        if m is not None and no is None and wanted == AUTOMATIC:
            n = characters or 0
            if paced and k in FIXED_PACE:
                no = "its pace cannot be set"
            elif not simulated and m.account == "NOT_READ" and k != default:
                no = "the account's model list was not read yet, so it is not known whether the account has it"
            elif not simulated and priced is not None and k not in priced:
                no = "the owner has not verified a price for it"
            elif left_microcredits is not None and n and (m.microcredits_per_character or 0) * n > left_microcredits:
                no = "costs more than is left for this piece"
            elif left_credits is not None and n and credits(m, n) > left_credits:
                no = f"needs {credits(m, n)} credits, {left_credits} are left"
        if no is None:
            out.model_id = str(k)
            out.reasons.append(f"{m.name}: {m.good_for}")  # type: ignore[union-attr]
            return out
        out.passed_over.append({"model_id": str(k), "reason": no})
        if wanted != AUTOMATIC:  # kept, so that the check names what is missing for the model that was asked for
            out.model_id = str(k)
            return out
    return out


__all__ = ["AUTOMATIC", "DEFAULT", "DOCUMENTED", "LONG", "ModelChoice", "OPTIONS", "PRICE_SOURCE", "SpeechModel", "USABLE",
           "catalogue", "choose", "credits", "stored"]
