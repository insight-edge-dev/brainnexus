"""The most each request of the real benchmark can cost, and whether it all fits (Mission 41 Lane E; Mission 44, OP-13).

``PRICES`` are planning figures read from public pages and from the owner's signed-in HeyGen account on 2026-12-25. They
authorize nothing: the gateway admits only a rate the owner verified and typed (``RateSnapshot.source`` OWNER_VERIFIED),
and the approved limits decide. HeyGen shows starting prices ("from"); a starting price is never used as a ceiling here.
Until the owner confirms the figure, the plan counts the stated upper bound:

* Avatar 6: twice the starting price, the largest multiplier the documentation names (the fast tier, which we never ask
  for). Whether the 1080p standard model is billed at the starting price is the ONE figure the owner has to confirm.
* Video 1: the documented three-fold step between 768p and 1080p is counted, though 768p is ordered.
* Avatar 3 and HyperFrames: no price factor is published, so four times the starting price is reserved.

``benchmark_plan`` adds up the fixed maximum per kind of order of every piece (``media.piece_limits``); the texts are written
later, and an order above its maximum is refused. It says how many paid replacements the rest of the money allows.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_CEILING, Decimal
from typing import Any

from brain_nexus.connectors.activation_b91 import GO_MAX_REQUESTS, proposed_budget
from brain_nexus.media.benchmark.definition import BenchmarkDefinition, definition
from brain_nexus.media.benchmark import pieces as P
from brain_nexus.media.piece_limits import ONE_SPEECH, SCRIPTS

USD_PER_MICROCREDIT = Decimal("0.000001")   # PROPOSED (activation_b91.PROPOSED_BUDGET.usd_per_microcredit)
PROVIDERS = ("openai", "elevenlabs", "heygen")
READ = "read 2026-12-25"
# engine -> unit, starting price and planned upper bound in microcredits per unit, what it rests on
PRICES: dict[str, dict[str, Any]] = {
    "openai_text": {"unit": "script request", "starting": 40_000, "upper": 100_000, "model_id": "gpt-6.2-sol",
                    "source": "developers.openai.com/api/docs/models/gpt-6.2-sol (read 2026-12-20): USD 2 a million tokens in, "
                              "USD 10 a million out; at most 4,000 tokens out and 27,000 in for each request"},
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
MAX_REQUESTS = 100  # one development authorization (migration 0050); a staging GO allows GO_MAX_REQUESTS
STARTING_ONLY = frozenset({"avatar_6", "avatar_3", "video_1", "hyperframes"})  # HeyGen states "from" prices, no upper one
PADDING_S = 3  # a lip-synced clip may run this much longer than its speech (``video_tasks.PADDING_S``)
MAX_REPAIRS = {"openai": 6, "elevenlabs": 3, "heygen": 1}  # paid replacements, each asked for by a person
UPLOAD_BYTES = {"static": 3_000_000, "video": 90_000_000}  # planning size of one finished file


def usd(v: Decimal | int) -> str:
    d = Decimal(v) * USD_PER_MICROCREDIT if isinstance(v, int) else v
    return f"{d.quantize(Decimal('0.0001'), rounding=ROUND_CEILING)}"


def finals_of(p: P.Piece) -> int:
    """Finished files of a piece that go to Cloudinary, once, after the stage: a video and its cover, or its pages."""
    return {"video": 2, "carousel": 6}.get(p.kind, 1)


def orders_of(p: P.Piece, prices: Mapping[str, int] | None = None, increment_s: int = 1) -> list[dict[str, Any]]:
    """The most this piece may order: engine, number of requests, units, the dearest request and all of them."""
    m, price = p.most, lambda e: int((prices or {}).get(e, PRICES[e]["upper"]))
    up = lambda s: -(-s // increment_s) * increment_s  # noqa: E731
    rows = [("openai_text", SCRIPTS, SCRIPTS, 1), ("openai_image", m.pictures, m.pictures, 1),
            ("elevenlabs", m.speeches, m.speech_characters, min(ONE_SPEECH, m.speech_characters))]
    if m.clips:  # each clip is rounded up to the billing step on its own
        rows.append((p.presenter_engine, m.clips, m.clip_seconds + m.clips * (increment_s - 1), up(m.longest_clip)))
    if m.scenes:
        one = up(m.scene_seconds // m.scenes)
        rows.append(("video_1", m.scenes, one * m.scenes, one))
    if m.motion:
        one = up(m.motion_seconds // m.motion)
        rows.append(("hyperframes", m.motion, one * m.motion, one))
    return [{"engine": e, "requests": n, "units": u, "each": one * price(e), "total": u * price(e)}
            for e, n, u, one in rows if n]


_WHAT = {"openai_text": "script (with one repair)", "openai_image": "pictures", "elevenlabs": "speech",
         "avatar_6": "presenter clips", "avatar_3": "presenter clips with Avatar 3", "video_1": "generated background scenes", "hyperframes": "motion graphics"}


def benchmark_plan(stage: str = "full", *, prices: Mapping[str, int] | None = None, increment_s: int = 1,
                   ceilings: Mapping[str, int] | None = None, max_requests: int = MAX_REQUESTS,
                   without: frozenset[str] = frozenset()) -> dict[str, Any]:
    """The fixed maximum of a stage by piece and kind of order. The full stage includes what the small one already made.
    ``max_requests``: the most requests one decision can allow a provider. ``without``: pieces that are already made."""
    prices = dict(prices or {})
    cap = {p: int((ceilings or {}).get(p, proposed_budget(p).max_microcredits)) for p in PROVIDERS}

    def line(item: str, title: str, st: str, did: str | None, o: dict[str, Any]) -> dict[str, Any]:
        e = o["engine"]
        return {"item": item, "step": e, "title": title, "deliverable_id": did, "stage": st, "provider_id": P.PROVIDER[e],
                "model_id": PRICES[e]["model_id"], "label": "OWNER_CONFIRMED" if e in prices else "ESTIMATED",
                "requests": o["requests"], "units": {"kind": PRICES[e]["unit"], "maximum": o["units"]},
                "max_per_request_microcredits": o["each"], "max_microcredits": o["total"], "max_usd": usd(o["total"]),
                "derivation": PRICES[e]["source"]}

    lines = [line(p.piece_id, f"{p.title}: {_WHAT[o['engine']]}", p.stage, p.piece_id, o) for p in P.pieces_of(stage)
             if p.piece_id not in without for o in orders_of(p, prices, increment_s)]
    n = len(P.SAMPLE.text) * int(prices.get("elevenlabs", PRICES["elevenlabs"]["upper"]))
    lines.append(line(P.SAMPLE_ID, "Hindi speech, one full scene", "smoke", None, {
        "engine": "elevenlabs", "requests": 1, "units": len(P.SAMPLE.text), "each": n, "total": n}))
    providers, problems = [], []
    for p in PROVIDERS:
        mine = [x for x in lines if x["provider_id"] == p]
        total, count = sum(x["max_microcredits"] for x in mine), sum(x["requests"] for x in mine)
        biggest = max((x["max_per_request_microcredits"] for x in mine), default=0)
        k = 0 if stage == "smoke" or not biggest else max(0, min(MAX_REPAIRS[p], (cap[p] - total) // biggest,
                                                                 max_requests - count))
        lim = proposed_budget(p)
        providers.append({"provider_id": p, "requests": count, "max_per_request_microcredits": biggest,
                          "planned_microcredits": total, "repairs": k, "repair_max_microcredits": biggest,
                          "max_microcredits": total + k * biggest, "max_usd": usd(total + k * biggest),
                          "max_requests": count + k, "ceiling_microcredits": cap[p], "ceiling_usd": usd(cap[p])})
        for code, bad, text in (
                ("PLAN_ABOVE_CEILING", total > cap[p], f"up to USD {usd(total)} is needed, USD {usd(cap[p])} is the ceiling"),
                ("PLAN_ABOVE_PER_REQUEST_LIMIT", biggest > lim.per_request_max_microcredits,
                 f"one request can cost USD {usd(biggest)}, the limit is USD {usd(lim.per_request_max_microcredits)}"),
                ("PLAN_ABOVE_GO_REQUESTS", count + k > max_requests, f"{count + k} requests, one decision allows "
                 f"{max_requests}")):
            if bad:
                problems.append({"code": code, "item": "stage", "step": "sum", "provider_id": p, "detail": f"{p}: {text}"})
    up = store_uploads(stage, "cloudinary")
    if up and not up["fits_one_go"]:
        problems.append({"code": "STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS", "item": "stage", "step": "store",
                         "provider_id": "cloudinary", "detail": f"{up['planned_uploads']} uploads, one GO allows "
                                                                f"{GO_MAX_REQUESTS}"})
    whole = sum(x["max_microcredits"] for x in providers)
    return {"stage": stage, "lines": lines, "by_provider": providers, "left_out": [], "max_microcredits": whole,
            "max_usd": usd(whole), "fits": not problems, "conflicts": problems,
            "unconfirmed_prices": sorted(e for e in {x["step"] for x in lines} if e not in prices),
            "billing_increment_s": increment_s, "store_uploads": up}


def whole_test() -> dict[str, int]:
    """Orders and stored files by provider that one authorization for both stages needs at least. The first stage's files
    are counted on top: the full stage checks room for all of its own files before it buys anything."""
    out = {x["provider_id"]: x["requests"] for x in benchmark_plan("full")["by_provider"]}
    return {**out, "cloudinary": sum((store_uploads(s, "cloudinary") or {})["planned_uploads"] for s in ("smoke", "full"))}


def store_uploads(stage: str, backend: str) -> dict[str, Any] | None:
    """The stage's planned uploads against the Cloudinary GO (None when the store is not Cloudinary). The full stage
    uploads again nothing the smoke stage stored: a file the brand already holds is not sent twice."""
    if backend != "cloudinary":
        return None
    mine = P.pieces_of(stage)
    n = sum(map(finals_of, mine))
    size = sum(UPLOAD_BYTES["video"] + UPLOAD_BYTES["static"] if p.kind == "video" else finals_of(p) * UPLOAD_BYTES["static"]
               for p in mine)
    return {"planned_uploads": n, "go_max_requests": GO_MAX_REQUESTS, "fits_one_go": n <= GO_MAX_REQUESTS,
            "max_bytes": size, "basis": "ESTIMATED upper bound: finished files only ("
            + ", ".join(f"{p.piece_id} {finals_of(p)}" for p in mine) + "); one upload is one Cloudinary GO request"}


def stage_plan(stage: str, providers: dict[str, str], *, backend: str = "local", d: BenchmarkDefinition | None = None,
               live_scope: bool = False, prices: Mapping[str, int] | None = None, increment_s: int = 1,
               without: frozenset[str] = frozenset()) -> dict[str, Any]:
    """The cost table of a stage. A mock run costs nothing: every step is the mock provider or local work."""
    d = d or definition()
    head = {"stage": stage, "providers": dict(providers), "media_store": backend,
            "usd_per_microcredit": str(USD_PER_MICROCREDIT) + " (PROPOSED)",
            "label": "ESTIMATED: a plan, never an authorization"}
    if live_scope:
        p = benchmark_plan(stage, prices=prices, increment_s=increment_s, without=without)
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


__all__ = ["MAX_REPAIRS", "PRICES", "PROVIDERS", "USD_PER_MICROCREDIT", "benchmark_plan", "finals_of", "orders_of", "stage_plan",
           "store_uploads", "usd", "whole_test"]
