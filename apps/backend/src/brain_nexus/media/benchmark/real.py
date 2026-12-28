"""A real benchmark stage: check the maximum, make each piece the way the product makes it (Mission 44, OP-11/OP-13, beyond
RC4).

1. ``check``: the fixed maximum of every piece of the stage (``media.piece_limits``) as gateway requests, never sent, against
   every activation record, limit, consent and the Cloudinary GO (``live.preflight``), and the facts of the brand against
   those the owner confirmed. One problem refuses the whole stage with the full list. The brand's provider selection is
   never overridden: another picture, speech or presenter provider refuses the stage.
2. ``request``: the ordinary production run in real mode for a piece. The language model writes its script, the creative
   engine plans the scenes, ``media.generation`` buys them, the engine composes and measures the file. A missing, refused or
   failed asset ends the piece BLOCKED with the asset, the provider and the reason; there is no stand-in.
3. ``outcome``: what became of a piece, read from the run. ``uncertain``: a charge nobody can confirm stops the stage for the
   billing approver.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from brain_nexus.media import generation as gen
from brain_nexus.media.benchmark import live as L
from brain_nexus.media.benchmark import pieces as P
from brain_nexus.media.benchmark.costs import MAX_REPAIRS, PADDING_S, PRICES, orders_of
from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.piece_limits import SCRIPTS

WANTED = {"text": "openai", "narration": "elevenlabs", "presenter": "heygen"}
SCRIPT_BYTES = 26_800  # the longest script request: instructions, 8,000 characters of facts, the answer's schema, a repair
FRAME = {"1:1": (1080, 1080), "4:5": (1080, 1350), "9:16": (1080, 1920), "16:9": (1920, 1080)}
FACTS = "benchmark_facts"  # the provider file's list of confirmed facts: its hash is part of the owner's authorization
_LATER = {"en": "These words stand for a text that is written later. ",
          "hi": "ये शब्द उस पाठ की जगह हैं जो बाद में लिखा जाएगा। "}


def confirmed_prices(gw: Any) -> tuple[dict[str, int], int]:
    """The prices the owner verified in the provider config, by engine, and the seconds HeyGen bills at once. An engine
    without one is missing here and planned at its upper bound. Configuration only: no request."""
    out: dict[str, int] = {}
    for engine, p in PRICES.items():
        r = gw.rates.get((P.PROVIDER[engine], p["model_id"]))
        if engine == "openai_text":
            if (n := script_price(r)) is not None:
                out[engine] = n
            continue
        if r is None or r.source != "OWNER_VERIFIED" or r.unit != p["unit"]:
            continue
        v = r.input_microcredits_per_unit if r.unit == "character" else r.output_microcredits_per_unit
        if v:
            out[engine] = int(v)
    if "avatar_6" not in out:
        return out, 1  # nothing confirmed yet: the plan counts seconds as seconds, at the upper bound
    from brain_nexus.media.render.presenter_video import _increment

    return out, _increment()


def script_price(rate: Any) -> int | None:
    """The most one script request can cost with this price a token."""
    from brain_nexus.connectors.gateway_policy import estimate_cost

    if rate is None or rate.source != "OWNER_VERIFIED":
        return None
    return estimate_cost(script_request("t", "b", "price", 0), rate)


def script_request(tenant: str, brand: str, piece: str, n: int) -> Any:
    from brain_nexus.agents.central_brain.intelligence.script_task import PURPOSE, SCRIPT_WRITING
    from brain_nexus.connectors.provider_types import ContentPart, Message, ProviderRequest

    return ProviderRequest(
        idempotency_key=f"maximum-script-{piece.lower()}-{n}", correlation_id="benchmark-maximum", tenant_id=tenant,
        brand_id=brand, provider_id="openai", operation=SCRIPT_WRITING.operation, complexity=SCRIPT_WRITING.complexity,
        messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="x" * SCRIPT_BYTES),)),),
        json_schema={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        schema_name="maximum", max_output_units=SCRIPT_WRITING.max_output_units, run_id=f"maximum-{piece}",
        options={"purpose": PURPOSE})


def _filler(language: str, n: int) -> str:
    line = _LATER[language]
    return (line * (n // len(line) + 1))[:n].strip().ljust(n, ".")


def maximum_needs(p: P.Piece) -> list[Any]:
    """Orders as large as the piece may ever ask for. They are checked, never sent."""
    from brain_nexus.media.clip_tasks import ClipNeed, MotionScene, MotionStory

    m, lang, (w, h) = p.most, p.language or "en", FRAME[p.aspect]
    out: list[Any] = [AssetNeed(need_id=f"art:max{i}", role="artwork", purpose="scene", text=_LATER["en"], width=w, height=h)
                      for i in range(m.pictures)]
    each = m.speech_characters // m.speeches if m.speeches else 0
    out += [AssetNeed(need_id=f"say:max{i}", role="narration", purpose="voice_over", text=_filler(lang, each - m.clips - i),
                      language=lang)
            for i in range(m.speeches - m.clips)]
    rest = (m.clip_seconds - m.longest_clip) // max(1, m.clips - 1)
    out += [AssetNeed(need_id=f"pres:max{i}", role="presenter", purpose="presenter", text=_filler(lang, each - i),
                      language=lang, width=w, height=h, max_seconds=(m.longest_clip if i == 0 else rest) - PADDING_S)
            for i in range(m.clips)]
    out += [ClipNeed(need_id=f"roll:max{i}", role="b_roll", text=f"{_LATER['en']}{i}", seconds=m.scene_seconds // m.scenes - 1,
                     aspect_ratio=p.aspect) for i in range(m.scenes)]  # type: ignore[arg-type]
    if m.motion:
        out += [ClipNeed(need_id=f"motion:max{i}", role="motion", text=p.title, seconds=m.motion_seconds // m.motion - 1,
                         language=lang, story=MotionStory(title=f"{p.title[:70]} {'ABCDEF'[i]}", scenes=(
                             MotionScene(heading="Later", text="Written later."), MotionScene(heading="Then", text="Written later."))))
                for i in range(m.motion)]
    return out


def maximum(gw: Any, selection: Any, choices: gen.Choices, made: Iterable[P.Piece], *, tenant: str, brand: str,
            correlation_id: str) -> tuple[dict[str, L.PreparedSample], dict[str, str]]:
    """``(requests, provider each belongs to)`` of the fixed maximum of these pieces and of the Hindi speech."""
    sel = selection.model_copy(update={"presenter_audio": "external_audio_lipsync", "broll": "video_1", "motion": "hyperframes"})
    out: dict[str, L.PreparedSample] = {}
    want: dict[str, str] = {}
    for p in made:
        for n in range(SCRIPTS):
            key = f"{p.piece_id} script {n + 1}"
            out[key] = L.PreparedSample(key, sel.text, script_request(tenant, brand, p.piece_id, n), "PREPARED", "maximum")
            want[key] = "openai"
        got = gen.prepare(maximum_needs(p), tenant=tenant, brand=brand, brief_id=f"bf-max-{p.piece_id.lower()}",
                          correlation_id=correlation_id, choices=choices, gw=gw,
                          selection=sel.model_copy(update={"presenter_engine": p.presenter_engine}), long_form=p.format.startswith("longform"), content_type=p.format)
        for k, x in got.items():
            out[f"{p.piece_id} {k}"] = x
            want[f"{p.piece_id} {k}"] = {"art": "openai", "say": "elevenlabs"}.get(k.split(":")[0], "heygen") \
                if not k.endswith("+voice") else "elevenlabs"
    said = gen.prepare((P.SAMPLE,), tenant=tenant, brand=brand, brief_id=P.SAMPLE_BRIEF, correlation_id=correlation_id,
                       selection=sel, choices=choices, gw=gw)[P.SAMPLE.need_id]
    out[P.SAMPLE_ID], want[P.SAMPLE_ID] = said, "elevenlabs"
    return out, want


def deployed() -> bool:
    import os

    from brain_nexus.config.environment import DEPLOYED, canonical_env

    return canonical_env(os.environ.get("BN_ENV")) in DEPLOYED


def confirmed_facts(environ: Any = None) -> dict[str, str] | None:
    """``{item id: hash of its text}`` as the owner confirmed them (part of the provider file the authorization names)."""
    from brain_nexus.connectors.staging_eval import load_provider_config

    data, _problem = load_provider_config(environ)
    got = ((data or {}).get("_generated") or {}).get(FACTS)
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, Mapping) and got else None


def check(gw: Any, op: Any, selection: Any, choices: gen.Choices, made: list[P.Piece], *, stage: str, correlation_id: str,
          **limits: Any) -> dict[str, Any]:
    """The preflight of the whole stage. ``limits``: confirm_spend, max_microcredits, media_backend, store_uploads."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.media.creative.language import approved, draft, for_brand

    sc = op.scope
    prepared, expected = maximum(gw, selection, choices, made, tenant=sc.tenant_id, brand=sc.brand_id,
                                 correlation_id=correlation_id)
    pre = L.preflight(gw, op, prepared, stage=stage, expected=expected, **limits)

    def miss(code: str, detail: str, provider: str | None = None) -> None:
        pre["problems"].append({"code": code, "provider_id": provider, "sample_id": None, "detail": detail})

    if any(p.most.clips for p in made) and selection.avatar != choices.avatar_id:
        miss("PRESENTER_NOT_THE_CHOSEN_ONE", f"the order names the presenter {choices.avatar_id}; the brand's settings choose "
                                             f"{selection.avatar or 'nobody'}")
    for code, why in people_problems(gw.db, getattr(gw, "settings", None), op, made, choices):
        miss(code, why)
    for lang, voice in sorted(choices.voices.items()):
        if selection.voices.get(lang) != voice:
            miss("VOICE_NOT_THE_CHOSEN_ONE", f"the order names the voice {voice} for {lang}; the brand's settings choose "
                                             f"{selection.voices.get(lang) or 'none'}")
    for role, want in WANTED.items():
        have = getattr(selection, role)
        if have != want and "PIPELINE_PROVIDER_MISMATCH" not in pre["codes"]:
            miss("PIPELINE_PROVIDER_MISMATCH", f"the benchmark tests {want}; the brand's provider settings choose {have}", have)
    if (why := P.facts_problem(confirmed_facts(getattr(gw, "environ", None)), P.facts_of(gw.db, op, sc.brand_id))) is not None:
        miss("FACTS_NOT_CONFIRMED", why)
    with for_brand(sc.tenant_id, sc.brand_id):
        no_hindi = approved("hi", FINANCE_DISCLAIMER) is None and (draft("hi", FINANCE_DISCLAIMER) is None or deployed())
    if no_hindi and any(p.language == "hi" for p in made):
        miss("HINDI_WORDING_NOT_APPROVED", "the Hindi notice needs a named person's approval; its draft is for tests only")
    pre["codes"] = sorted({p["code"] for p in pre["problems"]})
    if pre["problems"]:
        pre |= {"ok": False, "reserved": 0, "reservation_microcredits": {}, "handle_ceilings_microcredits": {}}
    return pre


def people_problems(db: Any, settings: Any, op: Any, made: Iterable[P.Piece], choices: gen.Choices) -> list[tuple[str, str]]:
    """Pieces whose presenter or voice the run could not choose from the brand's settings, rights and the stored catalogue, or
    would choose otherwise than the order names."""
    from brain_nexus.core.clients import ClientError
    from brain_nexus.media.provider_pipeline import PipelineOverride
    from brain_nexus.media.studio_choice import Ask, Studio

    out: list[tuple[str, str]] = []
    for key, p in {(p.pipeline, p.language or "en", bool(p.most.clips), p.presenter_engine): p for p in made if p.most.speeches}.items():
        try:
            got = Studio(db, settings).propose(op, tenant_id=None, brand_id=op.scope.brand_id, ask=Ask(
                content_format=key[0], language=key[1], simulated=False), steps=PipelineOverride(**p.steps) if p.steps else None)
        except ClientError as e:
            out.append(("NOBODY_CAN_BE_CHOSEN", f"{p.piece_id}: {e.message}"))
            continue
        for kind in ("voice", *(("avatar",) if p.most.clips else ())):
            if got.get(kind) is None:
                no = "; ".join(f"{x['name'] or x['person_id']}: {x['reason']}" for x in got["passed_over"] if x["kind"] == kind)
                out.append(("NOBODY_CAN_BE_CHOSEN", f"{p.piece_id}: no {'presenter' if kind == 'avatar' else 'voice'} "
                                                    f"({no or 'none is open to this brand'})"))
            elif (want := choices.avatar_id if kind == "avatar" else choices.voices.get(key[1])) and \
                    got[kind]["person_id"] != want:
                out.append(("PRESENTER_NOT_THE_CHOSEN_ONE" if kind == "avatar" else "VOICE_NOT_THE_CHOSEN_ONE",
                            f"{p.piece_id}: the order names {want}; the settings of the brand would take {got[kind]['name']}"))
    return out


def retake_problem(retakes: Mapping[str, int], stage: str) -> str | None:
    """A person may ask for a piece again. The whole piece is made anew and paid again, inside the same limits."""
    known = {p.piece_id for p in P.pieces_of(stage)}
    for pid, n in retakes.items():
        if pid not in known or not 1 <= n <= max(MAX_REPAIRS.values()):
            return f"{pid}: name a piece of this stage and how often it has been made again (1 or more)"
    return None


def request(p: P.Piece, *, brand: str, property_id: str | None, planned_date: str, prices: Mapping[str, int],
            increment_s: int) -> dict[str, Any]:
    """The body of ``POST /sandbox/v1/production/runs`` for one piece. Providers, presenter and voices are the brand's own
    settings, as for every run; ``check`` has compared them with what the order names."""
    return {"brand_id": brand, **({"property_id": property_id} if property_id else {}), "pipeline": p.pipeline, "topic": p.topic,
            "planned_date": planned_date, "ai_mode": "real", "ai_scope": "script", "design": {"format": p.format, **p.calc},
            **({"language": p.language} if p.language else {}), **({"studio": {"preferences": p.steps}} if p.steps else {}),
            "max_microcredits": sum(o["total"] for o in orders_of(p, prices, increment_s))}


def waits_for_a_person_only(piece: Mapping[str, Any]) -> bool:
    """A real piece that was made and passed every measured check. Open is what no check can answer: whether its pictures
    are cleared, and a wording that is still a draft."""
    open_checks = {str(h).split(":")[0] for h in piece.get("mandatory_holds") or []}
    return piece.get("status") == "PRODUCED" and piece.get("synthetic") is False and open_checks <= {
        "R-MANIFEST", "R-ARTWORK", "C-WORDING"}


def outcome(run: Mapping[str, Any]) -> dict[str, Any]:
    """What became of a piece: PRODUCED with its file and quality report, or BLOCKED with what is missing."""
    from brain_nexus.core.content_lifecycle import nothing_stored  # an empty memory search holds nothing back

    stages = {s.get("key"): s for s in run.get("stages") or []}
    s6, s14 = stages.get("script_generation") or {}, stages.get("video_composition") or {}
    ev = s14.get("evidence") or {}
    design, script = ev.get("design") or {}, (s6.get("evidence") or {}).get("script") or {}
    real = design.get("real_media") or ev.get("real_media") or {}
    files = [f for b in ev.get("bundles") or [] for f in b.get("files") or []]
    out: dict[str, Any] = {
        "script": {k: script.get(k) for k in ("title", "sha256", "model_id", "sources", "language")} if script else None,
        "orders": [{k: i.get(k) for k in ("need_id", "role", "unit_id", "status", "reason", "provider_id", "model_id",
                                          "asset_sha256", "replayed")} for i in real.get("items") or []],
        "brief": {"brief_id": design.get("brief_id") or ev.get("brief_id"), "layout_family": design.get("layout")},
        "assets": [{**{k: f.get(k) for k in ("role", "sha256", "synthetic", "mime_type", "duration_ms")},
                    "byte_size": f.get("bytes")} for f in files]}
    if design.get("status") == "MADE" and design.get("main_sha256") and not any(f["synthetic"] for f in files):
        return {**out, "status": "PRODUCED", "verdict": design.get("verdict"), "score": design.get("score"),
                "report_id": design.get("report_id"), "primary_sha256": design["main_sha256"][0], "synthetic": False,
                "mandatory_holds": design.get("holds") or [], "repair": design.get("repair")}
    stopped = [s for s in run.get("stages") or [] if s.get("status") in ("BLOCKED", "FAILED", "HELD")]
    stop = next((s for s in stopped if str(s.get("reason") or "").startswith(("REAL_", "NO_APPROVED_FACTS", "WORDING_"))), None) \
        or next((s for s in stopped if not nothing_stored(s)), {})
    return {**out, "status": "BLOCKED", "stage": stop.get("key"), "error_code": str(stop.get("reason") or "NOT_FINISHED").split(
        ":")[0][:80], "message": str(stop.get("reason") or "the run did not finish")[:600], "synthetic": False,
        "missing_assets": (stop.get("evidence") or {}).get("missing_assets") or []}


def uncertain(db: Any, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Requests whose charge nobody can confirm yet: no further order until a person has looked at them."""
    from sqlalchemy import text

    with db.scoped(tenant, brand) as conn:
        return [dict(r) for r in conn.execute(text(
            "SELECT provider_id, idempotency_key AS request_key FROM provider_requests WHERE tenant_id=:t AND NOT synthetic"
            " AND state IN ('UNCERTAIN', 'SENT') ORDER BY created_at"), {"t": tenant}).mappings()]


def spent(db: Any, tenant: str, since: Any) -> dict[str, dict[str, int]]:
    """Requests and money by provider since this stage began, as the usage record counts them."""
    from sqlalchemy import text

    with db.scoped(tenant) as conn:
        rows = conn.execute(text(
            "SELECT provider_id, count(DISTINCT request_key), coalesce(sum(cost_microcredits), 0) FROM (SELECT DISTINCT ON"
            " (request_key) request_key, provider_id, cost_microcredits FROM staging_usage_records WHERE tenant_id=:t AND NOT"
            " synthetic AND created_at >= :s AND kind <> 'RELEASED' ORDER BY request_key, seq DESC) x GROUP BY provider_id"),
            {"t": tenant, "s": since}).all()
    return {p: {"requests": int(n), "microcredits": math.ceil(c)} for p, n, c in rows}


__all__ = ["FACTS", "WANTED", "check", "confirmed_facts", "confirmed_prices", "maximum", "maximum_needs", "outcome", "request",
           "retake_problem", "script_price", "script_request", "spent", "uncertain", "waits_for_a_person_only"]
