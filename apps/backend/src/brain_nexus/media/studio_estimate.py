"""What one planned piece would cost before anything is ordered (Avatar & Voice Studio, beyond RC4). Read-only.

Two figures per part: what it costs at the starting price (expected) and the most it can cost (highest). Every line names
where its price comes from: a rate the owner verified, a price published by the provider, or "not known". A part whose price
is not known is never counted as free: the total then says that it is incomplete. An estimate authorizes nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import provider_routing as pr
from brain_nexus.media.benchmark.costs import PADDING_S, PRICES, usd
from brain_nexus.media.studio_choice import FORMS, Ask

CHARACTERS_PER_SECOND = 16  # an upper planning value for calm speech in English and Hindi
CLIP_S = {"b_roll": 6, "motion": 8}
PICTURES = {"static": 1, "whatsapp": 1, "whatsapp_image": 1, "static_graphic": 1, "whatsapp_text": 0, "carousel": 4,
            "whatsapp_carousel": 4, "longform": 10, "youtube_longform": 10, "longform_education": 10}
MODEL = {**{k: v["model_id"] for k, v in PRICES.items()}}


def verified_rates(db: Any, settings: Any, tenant: str, brand: str) -> dict[tuple[str, str], Any]:
    """Rates the owner verified and typed, from the configured gateway. No request."""
    try:
        from brain_nexus.media.generation import _gateway

        return {k: r for k, r in _gateway(db, settings, tenant, brand, None).rates.items() if r.source == "OWNER_VERIFIED"}
    except Exception:  # noqa: BLE001 - no activation, no verified rate: the published price is shown instead
        return {}


def price(engine: str, provider: str, model: str | None, rates: Mapping[tuple[str, str], Any]) -> dict[str, Any]:
    known = PRICES.get(engine)
    unit = (known or {}).get("unit") or "character"
    r = rates.get((provider, model or ""))
    if r is not None and r.unit == unit:
        per = (r.input_microcredits_per_unit or 0) + (r.output_microcredits_per_unit or 0)
        if per:
            return {"status": "VERIFIED", "unit": unit, "expected_per_unit": per, "highest_per_unit": per,
                    "source": f"verified by the owner ({r.version})"}
    if known and model in (None, known["model_id"]):
        return {"status": "PUBLISHED", "unit": unit, "expected_per_unit": known["starting"], "highest_per_unit": known["upper"],
                "source": known["source"]}
    return {"status": "NOT_KNOWN", "unit": unit, "expected_per_unit": None, "highest_per_unit": None,
            "source": "no verified or published price is on record for this engine or model"}


def estimate(sel: pp.ProviderPipeline, ask: Ask, *, rates: Mapping[tuple[str, str], Any], characters: int | None = None,
             pictures: int | None = None, b_roll: int | None = None, motion: int | None = None, presenter_engine: str | None = None,
             avatar_engines: list[str] | None = None) -> dict[str, Any]:
    shape, usual, speaks = ask.form()
    secs, assumed, lines = ask.seconds or usual, [], []
    video = secs > 0
    if ask.seconds is None and video:
        assumed.append(f"a length of {secs} seconds, usual for this format")
    if characters is None and speaks:
        characters = secs * CHARACTERS_PER_SECOND
        assumed.append(f"{CHARACTERS_PER_SECOND} characters of speech a second")
    if pictures is None:
        pictures = PICTURES.get(ask.content_format, 5 if video else 1)
        assumed.append(f"at most {pictures} picture(s)")
    if b_roll is None:
        b_roll = 0 if not video or sel.broll == "picture" else 2
        if b_roll:
            assumed.append(f"{b_roll} moving scenes of {CLIP_S['b_roll']} seconds")
    motion = motion or 0

    def add(role: str, label: str, engine: str | None, provider: str, units: int, count: int, why: list[str],
            model: str | None = None) -> None:
        if provider in ("local", "none") or engine is None:
            lines.append({"part": role, "label": label, "engine": engine, "provider_id": provider, "requests": 0, "units": 0,
                          "unit": None, "expected_microcredits": 0, "highest_microcredits": 0, "reasons": why,
                          "price": {"status": "NO_REQUEST", "source": "made here or not needed", "unit": None,
                                    "expected_per_unit": 0, "highest_per_unit": 0}})
            return
        m = price(engine, provider, model or MODEL.get(engine), rates)
        extra = PADDING_S if role == "presenter" else 1 if role in CLIP_S else 0
        lo, hi = m["expected_per_unit"], m["highest_per_unit"]
        lines.append({"part": role, "label": label, "engine": engine, "provider_id": provider, "requests": count,
                      "units": units * count, "unit": m["unit"], "price": m, "reasons": why,
                      "expected_microcredits": None if lo is None else lo * units * count,
                      "highest_microcredits": None if hi is None else hi * (units + extra) * count})

    if pictures:
        add("artwork", "Pictures", "openai_image", "openai", 1, pictures, ["pictures come from the selected provider"])
    if speaks and sel.narration not in ("none", "mock"):
        c = pr.choose(pr.Ask("narration", ask.content_format, ask.language), sel)
        # HeyGen's and OpenAI's speech have no price on record here
        eng = sel.narration if sel.narration == "elevenlabs" else f"{sel.narration}_speech"
        add("narration", "Narration", eng, sel.narration, characters or 0, 1, c.reasons,
            sel.speech_model if sel.narration == "elevenlabs" else "speech")
    if speaks and sel.presenter not in ("none", "mock") and ask.presenter is not False:
        def fits(e: Any) -> str | None:
            return None if not avatar_engines or e.key in avatar_engines else "the chosen presenter does not support it"

        s = sel if not presenter_engine else sel.model_copy(update={"presenter_engine": presenter_engine})
        c = pr.choose(pr.Ask("presenter", ask.content_format, ask.language, None, left_microcredits=ask.max_microcredits), s,
                      ready=fits, cost=lambda e: PRICES[e.key]["upper"] * (secs + PADDING_S))
        e = c.engine or pr.BY_KEY[("presenter", "avatar_6")]
        add("presenter", "Presenter video", e.key, e.provider_id, secs, 1,
            c.reasons + [f"{x['engine']}: {x['reason']}" for x in c.passed_over])
    for role, label, n in (("b_roll", "Moving scenes", b_roll), ("motion", "Motion graphics", motion)):
        if n:
            c = pr.choose(pr.Ask(role, ask.content_format, ask.language, CLIP_S[role]), sel)
            e = c.engine
            add(role, label, e.key if e else None, e.provider_id if e else "none", CLIP_S[role], n, c.reasons)
    unknown = [x["label"] for x in lines if x["highest_microcredits"] is None]
    lo, hi = (sum(x[k] or 0 for x in lines) for k in ("expected_microcredits", "highest_microcredits"))
    return {"lines": lines, "expected_microcredits": lo, "highest_microcredits": hi, "expected_usd": usd(lo),
            "highest_usd": usd(hi), "complete": not unknown, "not_known": unknown, "assumed": assumed, "shape": shape,
            "within_budget": None if ask.max_microcredits is None or unknown else hi <= ask.max_microcredits,
            "simulated_microcredits": 0,
            "note": "An estimate, not an approval. The text steps of a run are not in it; they have their own limit. A simulated "
                    "run costs nothing."}


__all__ = ["CHARACTERS_PER_SECOND", "FORMS", "estimate", "price", "verified_rates"]
