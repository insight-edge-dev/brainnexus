"""The most each request of the real benchmark can cost, and whether it all fits (Mission 41 Lane E; Mission 44, OP-13).

``PRICES`` are planning figures read from public pages and from the owner's signed-in HeyGen account on 2026-12-25. They
authorize nothing: the gateway admits only a rate the owner verified and typed (``RateSnapshot.source`` OWNER_VERIFIED),
and the approved limits decide. HeyGen shows starting prices ("from"); a starting price is never used as a ceiling here.
Until the owner confirms the figure, the plan counts the stated upper bound:

* Avatar 6: twice the starting price, the largest multiplier the documentation names (the fast tier, which we never ask
  for). Whether the 1080p standard model is billed at the starting price is the ONE figure the owner has to confirm.
* Video 1: the documented three-fold step between 768p and 1080p is counted, though 768p is ordered.
* Avatar 3 and HyperFrames: no price factor is published, so four times the starting price is reserved.

``benchmark_plan`` puts the orders in their priority, counts every second a clip may run over, leaves out what does not
fit (only what ``orders.MAY_BE_LEFT_OUT`` names) and says how many paid repairs the rest of the money allows.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_CEILING, Decimal
from typing import Any

from brain_nexus.connectors.activation_b91 import GO_MAX_REQUESTS, proposed_budget
from brain_nexus.media.benchmark.definition import BenchmarkDefinition, definition
from brain_nexus.media.benchmark.orders import (BY_ID, MAX_REPAIRS, MAY_BE_LEFT_OUT, BenchmarkOrder,
                                                orders_of)

USD_PER_MICROCREDIT = Decimal("0.000001")   # PROPOSED (activation_b91.PROPOSED_BUDGET.usd_per_microcredit)
PROVIDERS = ("openai", "elevenlabs", "heygen")
READ = "read 2026-12-25"
# engine -> unit, starting price and planned upper bound in microcredits per unit, what it rests on
PRICES: dict[str, dict[str, Any]] = {
    "openai_image": {"unit": "image", "starting": 72_680, "upper": 75_000, "model_id": "gpt-image-2.6-sunburst",
                     "source": f"developers.openai.com/api/docs/pricing ({READ}): high quality, up to USD 0.0527 a picture "
                               "plus at most 4,000 characters of prompt"},
    "elevenlabs": {"unit": "character", "starting": 80, "upper": 80, "model_id": "eleven_multilingual_v2",
                   "source": f"elevenlabs.io/pricing/api ({READ}): USD 0.08 per 1,000 characters on every plan"},
    "avatar_6": {"unit": "second", "starting": 50_000, "upper": 100_000, "model_id": "heygen-avatar-6",
                 "source": f"owner's signed-in account ({READ}): from USD 0.05 a second; upper bound twice that"},
    "avatar_3": {"unit": "second", "starting": 10_000, "upper": 40_000, "model_id": "avatar_iii",
                 "source": f"owner's signed-in account ({READ}): from USD 0.01 a second; upper bound four times that"},
    "video_1": {"unit": "second", "starting": 20_000, "upper": 60_000, "model_id": "heygen-video-1",
                "source": f"owner's signed-in account ({READ}): from USD 0.02 a second; upper bound three times that"},
    "hyperframes": {"unit": "second", "starting": 2_500, "upper": 10_000, "model_id": "hyperframes-render",
                    "source": f"owner's signed-in account ({READ}): from USD 0.15 a minute; upper bound four times that"},
}
STARTING_ONLY = frozenset({"avatar_6", "avatar_3", "video_1", "hyperframes"})  # HeyGen states "from" prices, no upper one
PADDING_S = 3  # a lip-synced clip may run this much longer than its speech (``video_tasks.PADDING_S``)
# Finished files per deliverable (Mission 43 decision D5): only these go to Cloudinary, once, after the stage; samples,
# layers, captions, manifests and replaced attempts stay on local storage. Checked against real compositions in the tests.
FINALS = {"D01": 1, "D02": 1, "D03": 1, "D04": 1, "D05": 4, "D06": 1, "D07": 1, "D08": 2, "D09": 2, "D10": 2, "D11": 2,
          "D12": 2}
UPLOAD_BYTES = {"static": 3_000_000, "video": 90_000_000}  # planning size of one finished file


def usd(v: Decimal | int) -> str:
    d = Decimal(v) * USD_PER_MICROCREDIT if isinstance(v, int) else v
    return f"{d.quantize(Decimal('0.0001'), rounding=ROUND_CEILING)}"


def units_of(o: BenchmarkOrder, increment_s: int = 1) -> int:
    """The most units one request of this order can be billed for."""
    if o.engine == "openai_image":
        return 1
    if o.engine == "elevenlabs":
        return len(o.need.text)
    s = (o.art.max_seconds or 0) + PADDING_S if o.art is not None else o.clip.seconds + 1  # type: ignore[union-attr]
    return -(-s // increment_s) * increment_s


def order_max(o: BenchmarkOrder, prices: Mapping[str, int] | None = None, increment_s: int = 1) -> int:
    """Microcredits. ``prices``: owner-confirmed price per unit by engine; without one the upper bound counts."""
    per = (prices or {}).get(o.engine, PRICES[o.engine]["upper"])
    return units_of(o, increment_s) * int(per)


def speech_of(orders: tuple[BenchmarkOrder, ...]) -> dict[str, int]:
    """The speech a presenter clip is lip-synced to: one request per different text (words already bought are reused)."""
    out: dict[str, int] = {}
    seen = {o.need.text for o in orders if o.engine == "elevenlabs"}
    for o in orders:
        if o.engine in ("avatar_6", "avatar_3") and o.need.text not in seen:
            seen.add(o.need.text)
            out[o.order_id] = len(o.need.text)
    return out


def benchmark_plan(stage: str = "full", *, prices: Mapping[str, int] | None = None, increment_s: int = 1,
                   ceilings: Mapping[str, int] | None = None, left_out: tuple[str, ...] = ()) -> dict[str, Any]:
    """Every request of a stage with its maximum. The full stage includes what the smoke stage already bought."""
    prices = dict(prices or {})
    cap = {p: int((ceilings or {}).get(p, proposed_budget(p).max_microcredits)) for p in PROVIDERS}
    orders, dropped = list(orders_of(stage)), []
    asked = [x for x in left_out if any(o.order_id == x for o in orders)]
    orders = [o for o in orders if o.order_id not in left_out]
    price = lambda o: order_max(o, prices, increment_s)  # noqa: E731
    for oid in MAY_BE_LEFT_OUT:
        o = BY_ID[oid]
        if o in orders and sum(price(x) for x in orders if x.provider_id == o.provider_id) > cap[o.provider_id]:
            orders.remove(o)
            dropped.append(oid)
    per_char = prices.get("elevenlabs", PRICES["elevenlabs"]["upper"])
    speech = speech_of(tuple(orders))
    lines = [{"item": o.order_id, "step": o.engine, "title": o.title, "deliverable_id": o.deliverable_id,
              "stage": o.stage, "provider_id": o.provider_id, "model_id": PRICES[o.engine]["model_id"],
              "label": "OWNER_CONFIRMED" if o.engine in prices else "ESTIMATED", "requests": 1,
              "units": {"kind": PRICES[o.engine]["unit"], "maximum": units_of(o, increment_s)},
              "max_microcredits": price(o), "max_usd": usd(price(o)), "derivation": PRICES[o.engine]["source"]}
             for o in orders]
    lines += [{"item": f"{oid}+voice", "step": "elevenlabs", "title": f"Speech for {oid}", "stage": BY_ID[oid].stage,
               "deliverable_id": BY_ID[oid].deliverable_id, "provider_id": "elevenlabs",
               "model_id": PRICES["elevenlabs"]["model_id"], "requests": 1,
               "label": "OWNER_CONFIRMED" if "elevenlabs" in prices else "ESTIMATED",
               "units": {"kind": "character", "maximum": n}, "max_microcredits": n * per_char,
               "max_usd": usd(n * per_char), "derivation": PRICES["elevenlabs"]["source"]} for oid, n in speech.items()]
    providers, problems = [], []
    for p in PROVIDERS:
        mine = [x for x in lines if x["provider_id"] == p]
        total = sum(x["max_microcredits"] for x in mine)
        # one repair is the dearest request a person would order again: a picture, a speech, a 30 second presenter clip
        short = [x["max_microcredits"] for x in mine if x["item"] not in ("H3", "H6")] or [0]
        one = max(short)
        n = 0 if stage == "smoke" or not one else max(0, min(MAX_REPAIRS[p], (cap[p] - total) // one))
        biggest = max((x["max_microcredits"] for x in mine), default=0)
        lim = proposed_budget(p)
        providers.append({"provider_id": p, "requests": len(mine), "max_per_request_microcredits": biggest,
                          "planned_microcredits": total, "repairs": n, "repair_max_microcredits": one,
                          "max_microcredits": total + n * one, "max_usd": usd(total + n * one),
                          "max_requests": len(mine) + n, "ceiling_microcredits": cap[p], "ceiling_usd": usd(cap[p])})
        for code, bad, text in (
                ("PLAN_ABOVE_CEILING", total > cap[p], f"up to USD {usd(total)} is needed, USD {usd(cap[p])} is the ceiling"),
                ("PLAN_ABOVE_PER_REQUEST_LIMIT", biggest > lim.per_request_max_microcredits,
                 f"one request can cost USD {usd(biggest)}, the limit is USD {usd(lim.per_request_max_microcredits)}"),
                ("PLAN_ABOVE_GO_REQUESTS", len(mine) + n > GO_MAX_REQUESTS, f"{len(mine) + n} requests, one GO allows "
                 f"{GO_MAX_REQUESTS}")):
            if bad:
                problems.append({"code": code, "item": "stage", "step": "sum", "provider_id": p, "detail": f"{p}: {text}"})
    up = store_uploads(stage, "cloudinary")
    if up and not up["fits_one_go"]:
        problems.append({"code": "STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS", "item": "stage", "step": "store",
                         "provider_id": "cloudinary", "detail": f"{up['planned_uploads']} uploads, one GO allows "
                                                                f"{GO_MAX_REQUESTS}"})
    whole = sum(x["max_microcredits"] for x in providers)
    return {"stage": stage, "lines": lines, "by_provider": providers, "left_out": [
                {"order_id": x, "title": BY_ID[x].title, "max_microcredits": price(BY_ID[x]), "max_usd": usd(
                    price(BY_ID[x])), "reason": why} for ids, why in (
                        (asked, "its price is not confirmed"), (dropped, "does not fit under the ceiling at these prices"))
                for x in ids],
            "max_microcredits": whole, "max_usd": usd(whole), "fits": not problems, "conflicts": problems,
            "unconfirmed_prices": sorted(e for e in {o.engine for o in orders} if e not in prices),
            "billing_increment_s": increment_s, "store_uploads": up}


def whole_test() -> dict[str, int]:
    """Orders and stored files by provider that one authorization for both stages needs at least. The first stage's files
    are counted on top: the full stage checks room for all of its own files before it buys anything."""
    out = {x["provider_id"]: x["requests"] for x in benchmark_plan("full", left_out=MAY_BE_LEFT_OUT)["by_provider"]}
    return {**out, "cloudinary": sum((store_uploads(s, "cloudinary") or {})["planned_uploads"] for s in ("smoke", "full"))}


def store_uploads(stage: str, backend: str) -> dict[str, Any] | None:
    """The stage's planned uploads against the Cloudinary GO (None when the store is not Cloudinary). The full stage
    uploads again nothing the smoke stage stored: a file the brand already holds is not sent twice."""
    if backend != "cloudinary":
        return None
    d = definition()
    ids = d.stage(stage).deliverables
    n = sum(FINALS[x] for x in ids)
    size = sum(UPLOAD_BYTES["video"] + UPLOAD_BYTES["static"] if d.deliverable(x).kind == "video"
               else FINALS[x] * UPLOAD_BYTES["static"] for x in ids)
    return {"planned_uploads": n, "go_max_requests": GO_MAX_REQUESTS, "fits_one_go": n <= GO_MAX_REQUESTS,
            "max_bytes": size, "basis": "ESTIMATED upper bound: finished files only ("
            + ", ".join(f"{k} {FINALS[k]}" for k in ids) + "); one upload is one Cloudinary GO request"}


def stage_plan(stage: str, providers: dict[str, str], *, backend: str = "local", d: BenchmarkDefinition | None = None,
               live_scope: bool = False, prices: Mapping[str, int] | None = None, increment_s: int = 1) -> dict[str, Any]:
    """The cost table of a stage. A mock run costs nothing: every step is the mock provider or local work."""
    d = d or definition()
    head = {"stage": stage, "providers": dict(providers), "media_store": backend,
            "usd_per_microcredit": str(USD_PER_MICROCREDIT) + " (PROPOSED)",
            "label": "ESTIMATED: a plan, never an authorization"}
    if live_scope:
        p = benchmark_plan(stage, prices=prices, increment_s=increment_s)
        waiting = [e for e in p["unconfirmed_prices"]]
        return {**head, **p, "scope": "live requests", "pending_owner": [f"price:{e}" for e in waiting],
                "stage_maximum": f"at most USD {p['max_usd']}" + (
                    f" (the owner still confirms the price of: {', '.join(waiting)})" if waiting else ""),
                "store_uploads": store_uploads(stage, backend)}
    lines = []
    for did in d.stage(stage).deliverables:
        for s in d.deliverable(did).steps:
            role = providers.get(s.role)
            paid = s.step in ("artwork", "narration", "presenter") and role not in (None, "none")
            lines.append({"item": did, "step": s.step, "title": s.note, "deliverable_id": did, "stage": stage,
                          "provider_id": role if paid else None, "requests": 0, "max_microcredits": None,
                          "label": "SYNTHETIC" if paid else "NONE",
                          "derivation": "mock provider: synthetic, never money" if paid else "local work: no request"})
    return {**head, "scope": "mock run", "lines": lines, "by_provider": [], "left_out": [], "max_microcredits": None,
            "max_usd": None, "fits": True, "pending_owner": [], "unconfirmed_prices": [], "conflicts": [],
            "stage_maximum": "NONE / SYNTHETIC (no money: mock provider and local work only)",
            "store_uploads": store_uploads(stage, backend)}


__all__ = ["FINALS", "PRICES", "PROVIDERS", "USD_PER_MICROCREDIT", "benchmark_plan", "order_max", "speech_of",
           "stage_plan", "store_uploads", "units_of", "usd"]
