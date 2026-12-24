"""Maximum cost per benchmark operation (Mission 41 Lane E, operator-approved beyond RC4).

Every figure is either:

* ``NONE``          no provider call (approved copy, local composition, deterministic QC);
* ``SYNTHETIC``     the mock provider (synthetic microcredits, never money);
* ``ESTIMATED``     derived from an AI-read planning price that the owner has NOT verified (ElevenLabs USD 0.08 per
                    1K characters; HeyGen USD 3-6 per minute billed in 60 s increments). AI-read prices are not
                    admissible to the gateway (``RateSnapshot.source`` must be OWNER_VERIFIED), so an ESTIMATED
                    figure plans a budget and never authorizes one;
* ``PENDING_OWNER`` no admissible figure exists (OpenAI image: the per-image ceiling needs an OWNER_VERIFIED (size,
                    quality) rate; Cloudinary: the plan / rate card or an owner attestation of the free plan).

The conflicts with the proposed activation ceilings (``activation_b91.PROPOSED_BUDGET``, also enforced by the
``provider_activation_records`` CHECKs) and with the Mission 40 validation-plan caps are computed and returned with
every plan: nothing here raises a limit, and a step whose maximum does not fit is HELD, never squeezed through.
"""

from __future__ import annotations

import math
from decimal import ROUND_CEILING, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.benchmark.definition import (BenchmarkDefinition, BenchmarkDeliverable,
                                                    BenchmarkSample, definition)
from brain_nexus.media.creative.repair import MAX_ATTEMPTS as REPAIR_MAX_ATTEMPTS

USD_PER_MICROCREDIT = Decimal("0.000001")   # PROPOSED (activation_b91.PROPOSED_BUDGET.usd_per_microcredit)
Label = Literal["NONE", "SYNTHETIC", "ESTIMATED", "PENDING_OWNER", "NOT_APPLICABLE"]

PLANNING = {
    "elevenlabs": {"usd_per_1k_chars": Decimal("0.08"), "label": "ESTIMATED",
                   "source": "AI-read planning price (./dev.sh elevenlabs estimate --usd-per-1k 0.08); owner "
                             "verification pending, not admissible to the gateway"},
    "heygen": {"usd_per_minute_low": Decimal("3"), "usd_per_minute_high": Decimal("6"), "billing_increment_s": 60,
               "label": "ESTIMATED",
               "source": "planning range USD 3-6 per minute, billed in 60 s increments (docs/sandbox/"
                         "HEYGEN_INTEGRATION.md section 9; AI-read, owner verification pending)"},
}
# Mission 40 validation plan caps (docs/sandbox/M40_REAL_PROVIDER_VALIDATION_PLAN.md, cost table): USD per session.
M40_PLAN_CAPS_USD = {"openai_text": Decimal("1.00"), "openai_image": Decimal("0.50"), "tts": Decimal("0.50"),
                     "avatar": Decimal("5.00"), "total": Decimal("7.01")}
# Objects a live run of a stage stores on a brand that holds none of them yet. With Cloudinary selected each is ONE
# upload, i.e. one request of the Cloudinary GO (``cloudinary_ops.DbGovernor.begin_upload``, which also refuses every
# upload beyond the GO; content addressed, so an object the brand already holds is not uploaded again).
# MEASURED on the mock first stage, fresh brand, 2026-12-24 (test_m41_le_benchmark_api): 53 objects when no item was
# repaired, 58 when D01 used all of its repair attempts as component repairs; D01 stored 7 assets and D10 20 (samples,
# the composed video's outputs, every layer, keyframe and manifest). The mock D10 is always HELD by the mock narration
# and presenter blockers, so it was never repaired; a live D10 can be. ESTIMATED upper bound for a live first stage
# (an assumption, not a measurement): the no-repair objects + every repairable item using all of its repair attempts
# as full regenerations that each store its whole asset set again + the provider image of a live L1 (the mock L1
# answers with a reference only). The full stage has no live definition.
MOCK_FIRST_STAGE_OBJECTS = (53, 58)          # measured: (no repair, D01 repaired 3 times)
FIRST_STAGE_ITEM_ASSETS = {"D01": 7, "D10": 20}  # measured on the same runs
STAGE_STORE_UPLOADS: dict[str, int | None] = {
    "first": MOCK_FIRST_STAGE_OBJECTS[0] + REPAIR_MAX_ATTEMPTS * sum(FIRST_STAGE_ITEM_ASSETS.values()) + 1,
    "full": None}


class CostLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item: str                     # D01..D12 / L1..L4
    step: str
    provider_id: str | None
    label: Label
    max_usd_low: str | None = None
    max_usd_high: str | None = None
    max_microcredits: int | None = None   # worst case (high) in PROPOSED microcredits; None = not known
    units: dict[str, Any] = {}
    derivation: str


def usd(v: Decimal) -> str:
    return f"{v.quantize(Decimal('0.0001'), rounding=ROUND_CEILING)}"


def microcredits(v: Decimal) -> int:
    return int((v / USD_PER_MICROCREDIT).to_integral_value(rounding=ROUND_CEILING))


def presenter_bound_s(chars: int) -> int:
    from brain_nexus.media.video_tasks import duration_bound_s

    return duration_bound_s("x" * max(1, chars), billing_increment_s=PLANNING["heygen"]["billing_increment_s"])


def narration_line(item: str, provider_id: str | None, chars: int | None) -> CostLine:
    if provider_id in (None, "none"):
        return CostLine(item=item, step="narration", provider_id=provider_id, label="NOT_APPLICABLE",
                        derivation="the provider pipeline selects no narration")
    if provider_id == "mock":
        return CostLine(item=item, step="narration", provider_id="mock", label="SYNTHETIC",
                        derivation="mock provider: synthetic microcredits, never money")
    if provider_id == "elevenlabs" and chars:
        rate = PLANNING["elevenlabs"]["usd_per_1k_chars"]
        v = Decimal(chars) * rate / Decimal(1000)
        return CostLine(item=item, step="narration", provider_id="elevenlabs", label="ESTIMATED", max_usd_low=usd(v),
                        max_usd_high=usd(v), max_microcredits=microcredits(v), units={"chars_max": chars},
                        derivation=f"{chars} chars (definition bound) x USD {rate} / 1K chars = USD {usd(v)} "
                                   f"({PLANNING['elevenlabs']['source']})")
    return CostLine(item=item, step="narration", provider_id=provider_id, label="PENDING_OWNER",
                    units={"chars_max": chars},
                    derivation=f"no owner-verified speech rate for {provider_id} (a token-unit speech rate needs the "
                               "owner-verified audio-output price); AI-read prices are not admissible")


def presenter_line(item: str, provider_id: str | None, chars: int | None) -> CostLine:
    if provider_id in (None, "none"):
        return CostLine(item=item, step="presenter", provider_id=provider_id, label="NOT_APPLICABLE",
                        derivation="the provider pipeline selects no presenter")
    if provider_id == "mock":
        return CostLine(item=item, step="presenter", provider_id="mock", label="SYNTHETIC",
                        derivation="mock provider: locally rendered SYNTHETIC placeholder, never money")
    if provider_id == "heygen" and chars:
        b = presenter_bound_s(chars)
        pl = PLANNING["heygen"]
        lo = Decimal(b) / Decimal(60) * pl["usd_per_minute_low"]
        hi = Decimal(b) / Decimal(60) * pl["usd_per_minute_high"]
        return CostLine(item=item, step="presenter", provider_id="heygen", label="ESTIMATED", max_usd_low=usd(lo),
                        max_usd_high=usd(hi), max_microcredits=microcredits(hi),
                        units={"chars_max": chars, "bound_seconds": b,
                               "billing_increment_s": pl["billing_increment_s"]},
                        derivation=f"bound ceil({chars} / 8) + 3 s rounded up to the 60 s increment = {b} s; "
                                   f"{b} s x USD 3-6 / min = USD {usd(lo)}-{usd(hi)} ({pl['source']})")
    return CostLine(item=item, step="presenter", provider_id=provider_id, label="PENDING_OWNER",
                    derivation="no admissible presenter rate")


def artwork_line(item: str, provider_id: str | None) -> CostLine:
    if provider_id == "mock":
        return CostLine(item=item, step="artwork", provider_id="mock", label="SYNTHETIC",
                        derivation="mock provider: reference only (the creative lab draws its procedural stand-in)")
    return CostLine(item=item, step="artwork", provider_id=provider_id, label="PENDING_OWNER",
                    units={"images": 1, "size": "1024x1024", "quality": "low"},
                    derivation="image requests are admitted only for an explicit (size, quality) with an "
                               "OWNER_VERIFIED per-image ceiling; none exists, and AI-read prices are not admissible")


def store_line(item: str, backend: str, objects: int | None) -> CostLine:
    if backend == "cloudinary":
        return CostLine(item=item, step="store", provider_id="cloudinary", label="PENDING_OWNER",
                        units={"uploads": objects},
                        derivation="Cloudinary cost basis PENDING_OWNER (owner attestation of the free plan or a rate "
                                   "card); each upload is one GO request (GO_MAX_REQUESTS = 10 per GO)")
    return CostLine(item=item, step="store", provider_id=None, label="NONE",
                    derivation=f"media store backend {backend!r}: no provider charge")


def _free(item: str, step: str, why: str) -> CostLine:
    return CostLine(item=item, step=step, provider_id=None, label="NONE", derivation=why)


def deliverable_lines(d: BenchmarkDeliverable, providers: dict[str, str], backend: str) -> list[CostLine]:
    out: list[CostLine] = []
    for s in d.steps:
        if s.step == "copy":
            out.append(_free(d.deliverable_id, "copy", "approved brand knowledge: no provider call"))
        elif s.step == "artwork":
            out.append(artwork_line(d.deliverable_id, providers.get("text")))
        elif s.step == "narration":
            out.append(narration_line(d.deliverable_id, providers.get("narration"), d.narration_max_chars))
        elif s.step == "presenter":
            out.append(presenter_line(d.deliverable_id, providers.get("presenter"), d.presenter_max_chars))
        elif s.step == "composition":
            out.append(_free(d.deliverable_id, "composition", "local composition (Chromium / FFmpeg)"))
        elif s.step == "qc":
            out.append(_free(d.deliverable_id, "qc", "deterministic rubric; the AI advisory is the mock provider"))
        elif s.step == "store":
            out.append(store_line(d.deliverable_id, backend, None))
    return out


def sample_lines(s: BenchmarkSample, providers: dict[str, str], backend: str) -> list[CostLine]:
    if s.op == "artwork_image":
        return [artwork_line(s.sample_id, providers.get("text")), store_line(s.sample_id, backend, 1)]
    if s.op == "narration":
        return [narration_line(s.sample_id, providers.get("narration"), s.max_chars),
                store_line(s.sample_id, backend, 1)]
    if s.op == "presenter":
        return [presenter_line(s.sample_id, providers.get("presenter"), s.max_chars),
                store_line(s.sample_id, backend, None)]
    return [_free(s.sample_id, "composition", "composer presenter_short (local FFmpeg)"),
            store_line(s.sample_id, backend, None)]


def _sum(lines: list[CostLine], attr: str) -> Decimal:
    return sum((Decimal(getattr(x, attr)) for x in lines if getattr(x, attr) is not None), Decimal(0))


def conflicts(lines: list[CostLine]) -> list[dict[str, Any]]:
    """Every ESTIMATED maximum that does not fit the proposed activation ceilings or the Mission 40 plan caps."""
    from brain_nexus.connectors.activation_b91 import PROPOSED_BUDGET as PB

    out: list[dict[str, Any]] = []
    lim = {"per_request": PB.per_request_max_microcredits, "per_run": PB.per_run_max_microcredits,
           "daily": PB.daily_max_microcredits, "total": PB.max_microcredits}
    by_provider: dict[str, int] = {}
    for x in lines:
        if x.label != "ESTIMATED" or x.max_microcredits is None or x.provider_id is None:
            continue
        by_provider[x.provider_id] = by_provider.get(x.provider_id, 0) + x.max_microcredits
        if x.max_microcredits > lim["per_request"]:
            out.append({"code": "ESTIMATE_ABOVE_PROPOSED_PER_REQUEST_LIMIT", "item": x.item, "step": x.step,
                        "provider_id": x.provider_id, "max_microcredits": x.max_microcredits,
                        "limit_microcredits": lim["per_request"],
                        "detail": f"{x.item} {x.step}: worst case USD {x.max_usd_high} > the proposed per-request "
                                  f"limit USD {usd(Decimal(lim['per_request']) * USD_PER_MICROCREDIT)}"})
    for prov, total in sorted(by_provider.items()):
        for k in ("per_run", "daily", "total"):
            if total > lim[k]:
                out.append({"code": f"ESTIMATE_ABOVE_PROPOSED_{k.upper()}_LIMIT", "item": "stage", "step": "sum",
                            "provider_id": prov, "max_microcredits": total, "limit_microcredits": lim[k],
                            "detail": f"{prov}: stage worst case USD {usd(Decimal(total) * USD_PER_MICROCREDIT)} > "
                                      f"the proposed {k.replace('_', '-')} limit USD "
                                      f"{usd(Decimal(lim[k]) * USD_PER_MICROCREDIT)}"
                                      + (" (also above the provider_activation_records CHECK of 5,000,000 "
                                         "microcredits: needs a reviewed migration)" if k == "total" else "")})
    caps = {"elevenlabs": ("tts", "TTS"), "heygen": ("avatar", "avatar video")}
    for prov, (key, name) in caps.items():
        worst = max((Decimal(x.max_usd_high) for x in lines
                     if x.provider_id == prov and x.label == "ESTIMATED" and x.max_usd_high), default=None)
        if worst is not None and worst > M40_PLAN_CAPS_USD[key]:
            out.append({"code": "ESTIMATE_ABOVE_M40_PLAN_CAP", "item": "stage", "step": prov, "provider_id": prov,
                        "detail": f"{prov}: worst case per clip USD {usd(worst)} > the Mission 40 plan's {name} cap "
                                  f"USD {M40_PLAN_CAPS_USD[key]}"})
    return out


def store_uploads(stage: str, backend: str) -> dict[str, Any] | None:
    """The stage's planned uploads against the Cloudinary GO ceiling (None when the store is not Cloudinary)."""
    from brain_nexus.connectors.activation_b91 import GO_MAX_REQUESTS

    if backend != "cloudinary":
        return None
    n = STAGE_STORE_UPLOADS.get(stage)
    return {"planned_uploads": n, "go_max_requests": GO_MAX_REQUESTS,
            "fits_one_go": None if n is None else n <= GO_MAX_REQUESTS,
            "basis": (f"ESTIMATED upper bound: {MOCK_FIRST_STAGE_OBJECTS[0]} objects the mock first stage stored "
                      f"with no repair + {REPAIR_MAX_ATTEMPTS} full-regeneration repair attempts of D01 and D10 "
                      f"({sum(FIRST_STAGE_ITEM_ASSETS.values())} assets) + the live L1 image (measured: "
                      f"{MOCK_FIRST_STAGE_OBJECTS[0]} and {MOCK_FIRST_STAGE_OBJECTS[1]} objects on two mock runs); "
                      "one upload = one Cloudinary GO request") if n is not None
            else "no live definition for this stage"}


def store_conflicts(stage: str, backend: str) -> list[dict[str, Any]]:
    s = store_uploads(stage, backend)
    if not s or s["fits_one_go"] is not False:
        return []
    return [{"code": "STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS", "item": "stage", "step": "store",
             "provider_id": "cloudinary",
             "detail": f"the {stage} stage stores up to {s['planned_uploads']} objects (one Cloudinary upload = one GO "
                       f"request each); one GO allows at most {s['go_max_requests']} requests "
                       "(activation_b91.GO_MAX_REQUESTS): the live preflight refuses "
                       "CLOUDINARY_GO_UPLOADS_INSUFFICIENT until a reviewed L00 decision"}]


def stage_plan(stage: str, providers: dict[str, str], *, backend: str = "local",
               d: BenchmarkDefinition | None = None, live_scope: bool = False) -> dict[str, Any]:
    """The cost table of a stage. ``live_scope``: only the operations a live run of the stage really sends (the
    first stage's samples; the deliverables' creative-lab productions use the mock provider in every mode)."""
    d = d or definition()
    sd = d.stage(stage)
    lines: list[CostLine] = []
    if not live_scope:
        for did in sd.deliverables:
            lines += deliverable_lines(d.deliverable(did), providers, backend)
    for sid in sd.samples:
        lines += sample_lines(d.sample(sid), providers, backend)
    pending = [x for x in lines if x.label == "PENDING_OWNER"]
    est = [x for x in lines if x.label == "ESTIMATED"]
    lo, hi = _sum(est, "max_usd_low"), _sum(est, "max_usd_high")
    if pending:
        maximum = "PENDING_OWNER (incomplete: " + ", ".join(f"{x.item} {x.step}" for x in pending) + ")"
    elif est:
        maximum = f"ESTIMATED USD {usd(hi)}"
    else:  # every step is the mock provider or local work: no money is involved, so no amount is stated
        maximum = "NONE / SYNTHETIC (no money: mock provider and local work only)"
    return {"stage": stage, "scope": "live operations" if live_scope else "every step (planning)",
            "providers": dict(providers), "media_store": backend, "lines": [x.model_dump(mode="json") for x in lines],
            "estimated_known_usd_low": usd(lo) if est else None, "estimated_known_usd_high": usd(hi) if est else None,
            "estimated_known_microcredits_high": microcredits(hi) if est else None,
            "pending_owner": [f"{x.item}:{x.step}:{x.provider_id}" for x in pending],
            "stage_maximum": maximum,
            "conflicts": conflicts(lines) + store_conflicts(stage, backend),
            "store_uploads": store_uploads(stage, backend),
            "usd_per_microcredit": str(USD_PER_MICROCREDIT) + " (PROPOSED)",
            "label": "ESTIMATED / PENDING_OWNER: a plan, never an authorization"}


def ceil_div(a: int, b: int) -> int:
    return -(-a // b) if b else 0


def bound_summary() -> dict[str, Any]:
    """The presenter-script bound that keeps one clip inside ONE 60 s billing increment."""
    from brain_nexus.media.benchmark.definition import PRESENTER_SCRIPT_MAX_CHARS as M

    return {"presenter_script_max_chars": M, "bound_seconds": presenter_bound_s(M),
            "next_char_bound_seconds": presenter_bound_s(M + 1), "formula": "ceil(chars / 8) + 3 s, rounded up to "
            "the 60 s increment (media.video_tasks.duration_bound_s)",
            "worst_case_usd": f"{usd(Decimal(presenter_bound_s(M)) / 60 * PLANNING['heygen']['usd_per_minute_high'])}"
                              " at USD 6 / min", "typical_seconds": math.ceil(M / 14)}


__all__ = ["CostLine", "FIRST_STAGE_ITEM_ASSETS", "M40_PLAN_CAPS_USD", "MOCK_FIRST_STAGE_OBJECTS", "PLANNING",
           "REPAIR_MAX_ATTEMPTS", "STAGE_STORE_UPLOADS",
           "USD_PER_MICROCREDIT", "artwork_line", "bound_summary", "conflicts", "deliverable_lines", "microcredits",
           "narration_line", "presenter_bound_s", "presenter_line", "sample_lines", "stage_plan", "store_conflicts",
           "store_line", "store_uploads", "usd"]
