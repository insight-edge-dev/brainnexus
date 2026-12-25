"""A real benchmark stage: check everything, buy once, finish the pieces (Mission 44, operator OP-11/OP-13, beyond RC4).

1. ``prepare``: every order of the stage as a gateway request for the brand's selected providers. The brand's selection
   is never overridden: another picture, speech or presenter provider refuses the stage.
2. ``check``: all requests together against every activation record, limit, consent and the Cloudinary GO
   (``live.preflight``). One problem refuses the whole stage with the full list; nothing is sent. Only the orders named in
   ``orders.MAY_BE_LEFT_OUT`` are given up when the approved money is short, and the run says so.
3. ``buy``: one order after the other through ``media.generation`` in the order of priority. What an earlier run or the
   smoke stage bought is replayed from the record. An uncertain charge stops the run for the billing approver.
4. ``video_request``: the composer request of a video from the bought files. A piece whose own speech, clip or picture is
   missing is not made: there is no stand-in in a real run.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.media import generation as gen
from brain_nexus.media.benchmark import live as L
from brain_nexus.media.benchmark import orders as O
from brain_nexus.media.benchmark.costs import PRICES
from brain_nexus.media.provider_accounts import names_ai

WANTED = {"text": "openai", "narration": "elevenlabs", "presenter": "heygen"}
SHORT_OF_MONEY = frozenset({"TOTAL_BUDGET_EXHAUSTED", "STAGE_ABOVE_PER_RUN_LIMIT", "DAILY_BUDGET_EXHAUSTED",
                            "STAGE_CEILING_BELOW_ESTIMATE", "GO_REQUESTS_INSUFFICIENT", "GO_BUDGET_EXHAUSTED",
                            "GO_EXHAUSTED"})
OPTIONAL_IN_VIDEO = frozenset({"openai_image", "video_1"})  # a section reads well on the brand's own background


@dataclass
class Stage:
    """One stage for one brand, ready to be checked and bought."""

    selection: Any
    choices: gen.Choices
    economy_avatar_id: str | None
    orders: list[O.BenchmarkOrder]
    retakes: dict[str, int]
    left_out: list[str] = field(default_factory=list)

    def about(self, o: O.BenchmarkOrder) -> dict[str, Any]:
        ch = self.choices
        if o.engine == "avatar_3" and self.economy_avatar_id:
            ch = gen.Choices(**{**ch.__dict__, "avatar_id": self.economy_avatar_id})
        n = self.retakes.get(o.order_id, 0)
        return {"choices": ch, "selection": O.selection_for(o, self.selection),
                "retakes": {o.need.need_id: n} if n else None}


def confirmed_prices(gw: Any) -> tuple[dict[str, int], int]:
    """The prices the owner verified in the provider config, by engine, and the seconds HeyGen bills at once. An engine
    without one is missing here and planned at its upper bound. Configuration only: no request."""
    out: dict[str, int] = {}
    for engine, p in PRICES.items():
        r = gw.rates.get((O.PROVIDER[engine], p["model_id"]))
        if r is None or r.source != "OWNER_VERIFIED" or r.unit != p["unit"]:
            continue
        v = r.input_microcredits_per_unit if r.unit == "character" else r.output_microcredits_per_unit
        if v:
            out[engine] = int(v)
    if "avatar_6" not in out:
        return out, 1  # nothing confirmed yet: the plan counts seconds as seconds, at the upper bound
    from brain_nexus.media.render.presenter_video import _increment

    return out, _increment()


def long_form(o: O.BenchmarkOrder) -> bool:
    return o.deliverable_id in (None, "D12")


def disclosure_of(o: O.BenchmarkOrder) -> str:
    """The note on the video this file is for. The comparison clip is never shown to an audience."""
    if o.deliverable_id is None:
        return "Internal comparison of two AI presenters."
    return " ".join(str(s["text"]) for s in O.SCRIPTS.get(o.deliverable_id, {}).get("sections", ()) if s["kind"] == "disclosure")


def retake_problem(retakes: Mapping[str, int]) -> str | None:
    used: dict[str, int] = {}
    for oid, n in retakes.items():
        if oid not in O.BY_ID or not 1 <= n <= gen.MAX_RETAKES:
            return f"{oid}: name an order of the plan and 1..{gen.MAX_RETAKES} replacements"
        p = O.BY_ID[oid].provider_id
        used[p] = used.get(p, 0) + n
    over = [p for p, n in used.items() if n > O.MAX_REPAIRS[p]]
    return f"{over[0]}: the benchmark allows {O.MAX_REPAIRS[over[0]]} paid replacements" if over else None


def open_stage(db: Any, tenant: str, brand: str, stage: str, *, choices: gen.Choices, retakes: Mapping[str, int],
               economy_avatar_id: str | None = None) -> Stage:
    return Stage(gen.select(db, tenant, brand), choices, economy_avatar_id, list(O.orders_of(stage)), dict(retakes))


def prepare(gw: Any, st: Stage, tenant: str, brand: str, correlation_id: str) -> dict[str, L.PreparedSample]:
    out: dict[str, L.PreparedSample] = {}
    keys: set[str] = set()
    for o in st.orders:
        a = st.about(o)
        got = gen.prepare((o.need,), tenant=tenant, brand=brand, brief_id=O.BRIEF_ID, correlation_id=correlation_id,
                          long_form=long_form(o), gw=gw, **a)
        for need_id, p in got.items():
            k = p.request.idempotency_key if p.request is not None else ""
            if k and k in keys:  # the same words in the same voice: one request serves both clips
                continue
            keys.add(k)
            out[o.order_id + need_id.removeprefix(o.need.need_id)] = p
    return out


def check(gw: Any, op: Any, st: Stage, *, stage: str, correlation_id: str, **limits: Any
          ) -> tuple[dict[str, Any], dict[str, L.PreparedSample]]:
    """The preflight of the whole stage. ``limits``: confirm_spend, max_microcredits, media_backend, store_uploads."""
    sc = op.scope
    waiting = [oid for oid in O.MAY_BE_LEFT_OUT if any(o.order_id == oid for o in st.orders)]
    while True:
        prepared = prepare(gw, st, sc.tenant_id, sc.brand_id, correlation_id)
        expected = {k: O.BY_ID[k.split("+")[0]].provider_id if "+" not in k else "elevenlabs" for k in prepared}
        pre = L.preflight(gw, op, prepared, stage=stage, expected=expected, **limits)
        if not (pre["codes"] and waiting):
            break
        own = all((x.get("sample_id") or "").split("+")[0] == waiting[0] for x in pre["problems"])
        if not own and not set(pre["codes"]) <= SHORT_OF_MONEY:
            break
        oid = waiting.pop(0)  # the money is short, or this order alone is not activated (its price is not confirmed)
        st.orders = [o for o in st.orders if o.order_id != oid]
        st.left_out.append(oid)
    for role, want in WANTED.items():
        have = getattr(st.selection, role)
        if have != want and "PIPELINE_PROVIDER_MISMATCH" not in pre["codes"]:
            pre["problems"].append({"code": "PIPELINE_PROVIDER_MISMATCH", "provider_id": have, "sample_id": None,
                                    "detail": f"the benchmark tests {want}; the brand's provider settings choose {have}"})
            pre["codes"] = sorted({*pre["codes"], "PIPELINE_PROVIDER_MISMATCH"})
            pre["ok"], pre["reserved"] = False, 0
    silent = sorted({o.deliverable_id for o in st.orders if o.need.role in ("narration", "presenter")
                     and not names_ai(disclosure_of(o))} - {None})
    if silent:
        pre["problems"].append({"code": "AI_DISCLOSURE_MISSING", "provider_id": None, "sample_id": None,
                                "detail": f"{', '.join(map(str, silent))}: the video does not say that it was made with AI"})
        pre["codes"], pre["ok"], pre["reserved"] = sorted({*pre["codes"], "AI_DISCLOSURE_MISSING"}), False, 0
    pre["left_out"] = list(st.left_out)
    return pre, prepared


def buy(gw: Any, op: Any, store: Any, st: Stage, *, execution_id: str, correlation_id: str, max_microcredits: int,
        record: Any) -> dict[str, Any]:
    """Buy the orders. ``record(order, view)`` is called after each one, so a stopped process loses no answer."""
    before = dict(gw.real_calls)
    got: dict[str, dict[str, Any]] = {}
    halted: dict[str, Any] | None = None
    left = int(max_microcredits)
    for o in st.orders:
        a = st.about(o)
        view: dict[str, Any] = {"order_id": o.order_id, "engine": o.engine, "status": "NOT_SENT", "assets": []}
        if halted is None:
            try:
                pl = gen.plan(gw, op, (o.need,), brief_id=O.BRIEF_ID, max_microcredits=max(1, left), confirm_spend=True,
                              content_type="longform" if long_form(o) else "", correlation_id=correlation_id,
                              disclosure=disclosure_of(o), **a)
                res = gen.generate(gw, op, store, pl, brief_id=O.BRIEF_ID, correlation_id=correlation_id,
                                   choices=a["choices"], execution_id=execution_id)
                it = res.items[0]
                left -= pl.max_microcredits
                view |= {**it.view(), "assets": [] if it.asset_sha256 is None else [
                    {"role": gen.ASSET_ROLE[it.role], "sha256": it.asset_sha256, "synthetic": False,
                     "duration_ms": it.duration_ms}]}
                if it.status == "UNCERTAIN":
                    halted = {"code": "RECONCILIATION_REQUIRED", "sample_id": o.order_id}
            except gen.GenerationRefused as e:
                codes = sorted({str(p.get("code")) for p in e.problems}) or [e.code]
                view["reason"] = ", ".join(codes)[:300]
                halted = {"code": codes[0], "sample_id": o.order_id}
        else:
            view["reason"] = f"RUN_HALTED: {halted['code']}"
        got[o.order_id] = view
        record(o, view)
    calls = {k: v - before.get(k, 0) for k, v in gw.real_calls.items() if v - before.get(k, 0)}
    return {"orders": got, "halted": halted, "network_calls": sum(calls.values()), "calls_by_provider": calls}


def missing(did: str, got: Mapping[str, Mapping[str, Any]], *, video: bool) -> list[str]:
    """The orders of a deliverable that came back without a file and that it cannot do without."""
    return [f"{o.order_id} {(got.get(o.order_id) or {}).get('status', 'NOT_ORDERED')}" for o in O.ORDERS
            if o.deliverable_id == did and not (got.get(o.order_id) or {}).get("asset_sha256")
            and not (video and o.engine in OPTIONAL_IN_VIDEO)]


def picture(did: str, got: Mapping[str, Mapping[str, Any]]) -> str | None:
    return next((str(got[o.order_id]["asset_sha256"]) for o in O.ORDERS if o.deliverable_id == did and o.engine ==
                 "openai_image" and (got.get(o.order_id) or {}).get("asset_sha256")), None)


def video_request(did: str, got: Mapping[str, Mapping[str, Any]], *, script_id: str, brand_name: str, scale: int,
                  prepared: Mapping[str, L.PreparedSample]) -> dict[str, Any]:
    s = O.SCRIPTS[did]
    req: dict[str, Any] = {
        "format": s["format"], "presenter_route": "external_audio_lipsync", "scale": scale,
        "burn_in": s["language"] == "en",  # the brand fonts have no Devanagari letters: Hindi words come as subtitles
        "script": {"script_id": script_id, "title": s["title"], "brand_name": brand_name, "language": s["language"],
                   "cta": s["cta"], "sections": s["sections"]}, "narration": [], "presenter_clips": [], "scene_media": []}
    for o in O.ORDERS:
        sha = (got.get(o.order_id) or {}).get("asset_sha256")
        if o.deliverable_id != did or o.section_index is None or not sha:
            continue
        ref = {"section_index": o.section_index, "asset_sha256": sha, "provider_id": o.provider_id}
        p = prepared.get(o.order_id)
        opts = p.request.options if p is not None and p.request is not None else {}
        if o.need.role == "presenter":
            req["presenter_clips"].append({**ref, **({"avatar_id": opts["avatar_id"]} if opts.get("avatar_id") else {})})
        elif o.need.role == "narration":
            req["narration"].append({**ref, **({"voice_id": opts["voice_id"]} if opts.get("voice_id") else {})})
        else:
            req["scene_media"].append(ref)
    return req


__all__ = ["Stage", "WANTED", "buy", "check", "confirmed_prices", "long_form", "missing", "open_stage", "picture", "prepare",
           "retake_problem", "video_request"]
