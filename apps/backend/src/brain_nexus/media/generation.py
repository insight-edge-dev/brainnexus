"""Real pictures, speech and presenter clips for one creative piece (Mission 44, operator OP-11, beyond RC4; sandbox).

``generate`` takes what a brief needs (``creative.asset_need.AssetNeed``), asks the providers the Super Admin selected
for the brand, stores every answer with its provenance and returns the verified inputs a production uses
(``creative.provider_media.ProviderInput``). It authorizes nothing and calls no provider itself: every request goes
through the sole provider gateway, which checks activation, budget, consent, kill switch and idempotency again.

* **All or nothing before the spend.** Every need is prepared and checked first (``benchmark.live.check``): one missing
  record, consent, rate or limit refuses the whole piece with the full list and nothing is sent. There is no mock here.
* **Never bought twice.** A request key follows from the brief, the need and the words, so a repeated call replays the
  recorded answer. A clip lives in ``video_jobs``: a render that is still running is read by its id, not ordered again.
* **An uncertain charge stops the piece.** It waits for the billing approver and is never retried.
* **Who makes a part is a rule, not a model** (``provider_routing``): the reason is stored with the request, together with
  the execution, the brief and the asset that came back (``provider_request_links``).
* **A short budget costs the optional needs first.** If the required ones do not fit, nothing is sent.

Each piece is one gateway run (``run_id``), so its requests, their cost and their state can be read back (``usage``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

from brain_nexus.media.clip_tasks import ClipNeed, MotionScene, MotionStory
from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.provider_accounts import names_ai

QUALITY = "high"
MAX_IMAGES = 12            # per piece
MAX_RETAKES = 2            # paid replacements per need (a retake is a new purchase, chosen by a person)
OTHER_TRIES = 20           # tries of the same piece whose order failed, for example while the provider was down
ASSET_ROLE = {"artwork": "provider_artwork_image", "narration": "provider_narration",
              "presenter": "provider_presenter_video", "b_roll": "provider_scene_video",
              "motion": "provider_motion_video"}
Need = AssetNeed | ClipNeed


class GenerationRefused(Exception):
    """Nothing was sent. ``problems``: every reason, each with a stable code."""

    def __init__(self, code: str, message: str, problems: Sequence[Mapping[str, Any]] = ()):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message[:600]
        self.problems = [dict(p) for p in problems]


@dataclass(frozen=True)
class Choices:
    """Who speaks and appears. Empty: the brand's selected voice and avatar, else the first avatar whose
    recorded consent covers the brand."""

    avatar_id: str | None = None
    presenter_voice_id: str | None = None
    voices: Mapping[str, str] = field(default_factory=dict)  # language -> narration voice
    avatar_consents: Mapping[str, Any] | None = None         # None: ``prepare`` asks ``studio_library.in_force`` itself
    voice_consents: Mapping[str, Any] | None = None
    as_of: date | None = None
    direction: Any = None  # ``voice_direction.Direction`` of the run's choice; None: as the voice speaks by itself


@dataclass
class Item:
    need_id: str
    role: str
    unit_id: str | None
    required: bool
    provider_id: str
    status: Literal["READY", "DROPPED", "FAILED", "UNCERTAIN", "RENDERING", "NOT_SENT"]
    reason: str = ""
    model_id: str | None = None
    asset_sha256: str | None = None
    duration_ms: int | None = None
    max_microcredits: int | None = None
    replayed: bool = False
    request_key: str | None = None
    route: dict[str, Any] | None = None  # which engine and why (``provider_routing.Choice.record``)

    def view(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class Generation:
    run_id: str
    status: Literal["COMPLETE", "INCOMPLETE"]
    items: list[Item]
    inputs: list[Any]           # creative.provider_media.ProviderInput
    max_microcredits: int       # the most the requests of this call could cost
    selection: dict[str, str]
    stopped_by: str | None = None

    def view(self) -> dict[str, Any]:
        return {"run_id": self.run_id, "status": self.status, "items": [i.view() for i in self.items],
                "clips": [{"need_id": i.need_id, "role": i.role, "unit_id": i.unit_id, "asset_sha256": i.asset_sha256}
                          for i in self.items if i.role in ("b_roll", "motion") and i.status == "READY"],
                "provider_media": provider_media_body(self.inputs), "max_microcredits": self.max_microcredits,
                "selection": self.selection, "stopped_by": self.stopped_by}


def run_id_for(brief_id: str) -> str:
    return f"gen-{brief_id}"


def needs_of(brief: Any, *, max_images: int) -> tuple[AssetNeed, ...]:
    """What the creative engine wants for this brief (``creative.asset_plan``)."""
    try:
        from brain_nexus.media.creative.asset_plan import plan_assets
    except ImportError:
        raise GenerationRefused("ASSET_PLAN_MISSING", "this build cannot say which media a brief needs") from None
    return tuple(plan_assets(brief, max_images=max(0, min(max_images, MAX_IMAGES))))


def moving_needs(brief: Any, sel: Any) -> tuple[ClipNeed, ...]:
    """Moving scenes and motion graphics, only where the settings of the run name their engine: generated scenes between the
    presenter's parts of a hybrid piece, and two points of a motion graphic. The piece shows exactly the script's words."""
    if sel is None:
        return ()
    out: list[ClipNeed] = []
    aspect = brief.visual.primary_aspect
    if brief.format_key == "hybrid_short" and sel.broll in ("video_1", "elevenlabs_clip"):
        from brain_nexus.media.creative.asset_plan import plan_assets

        for n in plan_assets(brief, max_images=0, max_clips=2):
            if n.role == "b_roll":
                out.append(ClipNeed(need_id=n.need_id, role="b_roll", unit_id=n.unit_id, text=n.text[:2000], seconds=n.max_seconds,
                                    aspect_ratio=aspect))
    if brief.format_key == "motion_graphic" and sel.motion == "hyperframes":
        p = brief.visual.palette
        for u in brief.units[1:-1][:2]:
            whole = " ".join(x for x in (u.body, *u.points) if x)
            said = whole if len(whole) <= 160 else whole[:160].rsplit(" ", 1)[0]
            t = brief.timing.scenes_ms[u.index] if brief.timing is not None else 6000
            words = [u.headline, said, brief.units[0].headline]  # the script passed the claim check: nothing else is shown
            out.append(ClipNeed(
                need_id=f"motion:{u.unit_id}", role="motion", unit_id=u.unit_id, text=f"Motion graphic of {u.unit_id}",
                seconds=min(9, max(4, -(-t // 1000))), aspect_ratio=aspect, language=brief.audience.language, accent=p.accent,
                look=(p.background, p.ink, p.ink_muted),
                story=MotionStory(title=brief.units[0].headline[:80], evidence=tuple(words), scenes=(
                    MotionScene(heading=u.headline[:60], text=said),))))
    return tuple(out)


def filmed_wide(db: Any, provider: str, avatar: str) -> bool:
    """The provider's own catalogue says that this presenter was filmed wider than tall (read like ``studio_minors``)."""
    from sqlalchemy import text

    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.media.provider_selection import claim

    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        return conn.execute(text("SELECT 1 FROM provider_people WHERE kind='avatar' AND provider_id=:p AND person_id=:a"
                                 " AND orientation='landscape' LIMIT 1"), {"p": provider, "a": avatar}).first() is not None


# ---- who makes what -----------------------------------------------------------------------------------------------
def select(db: Any, tenant: str, brand: str, *, automation_id: str | None = None, language: str | None = None,
           content_type: str | None = None, account_id: str | None = None, steps: Any = None) -> Any:
    """The configured providers. An unreadable selection refuses: another paid provider is never chosen instead."""
    from brain_nexus.media import provider_pipeline as pp

    sel, problem = pp.resolve_safe(brand, automation_id, tenant_id=tenant, db=db, language=language,
                                   content_type=content_type, account_id=account_id, steps=steps)
    if problem:
        raise GenerationRefused("PROVIDER_SELECTION_UNREADABLE", problem[:300])
    return sel.for_mode("real")


def _pick(gw: Any, n: Need, sel: Any, content_type: str, left: int | None, build: Any) -> tuple[Any, Any]:
    """The engine for this part and its prepared request. ``build(engine)`` prepares the request for one engine."""
    from brain_nexus.connectors.provider_gateway import estimate_request
    from brain_nexus.media import provider_routing as pr
    from brain_nexus.media.benchmark import live as L

    made: dict[str, Any] = {}

    def task(e: Any) -> Any:
        if e.key not in made:
            made[e.key] = build(e)
        return made[e.key]

    def ready(e: Any) -> str | None:
        p = task(e)
        if gw is None or p.request is None:  # a missing consent is not the engine's fault: the check names it
            return None
        routed, why = L._route(gw, p.request)
        if routed is None:
            return why or "no verified route"
        return None if estimate_request(gw, routed) is not None else "its price is not verified"

    def cost(e: Any) -> int | None:
        p = task(e)
        return estimate_request(gw, p.request) if gw is not None and p.request is not None else None

    story = getattr(n, "story", None)
    c = pr.choose(pr.Ask(n.role, content_type, n.language, getattr(n, "seconds", None) or getattr(n, "max_seconds", None),
                         figures=bool(story and any(s.figure for s in story.scenes)), left_microcredits=left),
                  sel, ready=ready, cost=cost)
    return c, task(c.engine) if c.engine is not None and c.engine.provider_id != "local" else None


def _avatar(choices: Choices, consents: Mapping[str, Any], brand: str, use: str, *, own_voice: bool
            ) -> tuple[str | None, str | None]:
    if choices.avatar_id:
        c = consents.get(choices.avatar_id)
        return choices.avatar_id, choices.presenter_voice_id or (sorted(c.voice_ids)[0] if c and own_voice else None)
    today = choices.as_of or date.today()
    for aid in sorted(consents):
        c = consents[aid]
        if brand in c.brands and use in c.allowed_uses and c.expires_on >= today:
            return aid, choices.presenter_voice_id or sorted(c.voice_ids)[0]
    return None, None


def prepare(needs: Iterable[Need], *, tenant: str, brand: str, brief_id: str, selection: Any, choices: Choices,
            correlation_id: str, retakes: Mapping[str, int] | None = None, long_form: bool = False,
            gw: Any = None, content_type: str = "", max_microcredits: int | None = None, same: str | None = None
            ) -> dict[str, Any]:
    """One prepared request per need (``benchmark.live.PreparedSample``), or the reason it cannot be prepared. ``same``: the
    name of the piece by its words (``piece_name``), so that another try of it asks for its pictures under the same order."""
    from brain_nexus.connectors.provider_gateway import estimate_request
    from brain_nexus.media import clip_tasks as ct
    from brain_nexus.media import provider_routing as pr
    from brain_nexus.media import studio_minors as minors
    from brain_nexus.media import provider_tasks as pt
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media import voice_tasks as vo
    from brain_nexus.media.benchmark import live as L
    from brain_nexus.media.benchmark.live import PreparedSample
    from brain_nexus.media.render import presenter_video as pv
    from brain_nexus.media.studio_library import in_force

    run = run_id_for(brief_id)
    about = {"tenant_id": tenant, "brand_id": brand, "correlation_id": correlation_id}
    voices, avatars = choices.voice_consents, choices.avatar_consents
    if voices is None or avatars is None:  # nobody handed them over: ask; where nobody can be asked, no consent stands
        faces, sounds = in_force(gw.db, tenant, brand) if gw is not None else ({}, {})
        voices, avatars = sounds if voices is None else voices, faces if avatars is None else avatars
    out: dict[str, Any] = {}

    def left() -> int | None:
        if gw is None or max_microcredits is None:
            return None
        return max_microcredits - sum(estimate_request(gw, p.request) or 0 for p in out.values() if p.request)

    def held(n: Need, prov: str, why: str) -> None:
        out[n.need_id] = PreparedSample(n.need_id, prov, None, "HELD", why)

    def before(p: Any) -> str:
        return str(L._priors(gw, tenant, brand, {"x": PreparedSample("x", p.request.provider_id, p.request, "PREPARED", "")}).get("x", ""))

    def bought(p: Any) -> bool:
        return gw is not None and p.request is not None and before(p) == "SUCCEEDED"

    def failed_before(p: Any) -> bool:
        """The same order failed for another try of the piece. The gateway never sends it again, so this try asks for it as
        the next replacement; its own failure stays a failure."""
        if gw is None or p.request is None:
            return False
        was = before(p)
        return was.startswith(("FAILED", "RECONCILED")) and \
            p.request.idempotency_key not in {x["request_key"] for x in links(gw.db, tenant, brand, brief_ids=[brief_id])}

    def first_open(variant: int, make: Any) -> Any:
        """``make(variant)`` for the first variant that did not fail for another try of the piece."""
        v = variant
        while failed_before(p := make(v)) and v < variant + OTHER_TRIES:
            v += 1
        return p

    def narration(n: AssetNeed, use: str, variant: int) -> list[Any]:
        lang = n.language or "en"
        return vo.prepare_narration(
            vo.NarrationTask(task_id=_task(brief_id, n), script=n.text, language=lang,
                             voice_id=choices.voices.get(lang), use=use, variant=variant,
                             **({"direction": choices.direction} if choices.direction is not None else {})),
            consents=voices, brand_voices=selection.voices, as_of=choices.as_of, run_id=run,
            model_id=getattr(selection, "speech_model", None), **about)

    for n in needs:
        variant = int((retakes or {}).get(n.need_id, 0))
        if not 0 <= variant <= MAX_RETAKES:
            raise GenerationRefused("TOO_MANY_RETAKES", f"{n.need_id}: at most {MAX_RETAKES} paid replacements")
        if n.need_id in out:
            raise GenerationRefused("NEED_REPEATED", f"{n.need_id} is asked for twice")
        if isinstance(n, ClipNeed):
            inc = pv._increment()

            def clip(e: Any, n: ClipNeed = n, variant: int = variant) -> Any:
                # the step is how HeyGen bills; the second engine is paid by the second
                p, comp = ct.prepare_clip(n, increment=inc if e.provider_id == "heygen" else 1, variant=variant, run_id=run, provider_id=e.provider_id, **about)
                return PreparedSample(n.need_id, e.provider_id, p.request, p.status, p.reason, p.spec_sha256,
                                      {"project": comp.data if comp else None})

            def moving(v: int, n: ClipNeed = n, clip: Any = clip) -> Any:
                sel = selection
                for e in pr.ENGINES if n.role == "b_roll" and selection.broll in ("video_1", "elevenlabs_clip") else ():
                    if e.role == "b_roll" and e.provider_id != "local" and e.key != selection.broll and bought(clip(e, variant=v)):
                        sel = selection.model_copy(update={"broll": e.key})  # made before another engine was chosen: it stays
                c, p = _pick(gw, n, sel, content_type, left(), lambda e: clip(e, variant=v))
                if p is None:
                    p = PreparedSample(n.need_id, "local", None, "NOT_APPLICABLE", "OWN_ENGINE: " + "; ".join(c.reasons))
                p.detail["route"] = c.record()
                return p

            out[n.need_id] = first_open(variant, moving)
            continue
        prov = {"artwork": selection.artwork, "narration": selection.narration, "presenter": selection.presenter}[n.role]
        if prov in ("none", "mock"):
            held(n, prov, f"PROVIDER_NOT_SELECTED: no real provider is selected for {n.role}")
            continue
        if n.role == "artwork":
            if len(n.text) > pt.MAX_IMAGE_PROMPT:
                held(n, prov, "PROMPT_TOO_LONG")
                continue
            w, h = pt.provider_image_size(n.width or 1024, n.height or 1024)

            def picture(name: str, n: AssetNeed = n, w: int = w, h: int = h, prov: str = prov) -> Any:
                return pt.prepare_image(pt.ImageTask(
                    task_id=name + (f"-v{variant}" if variant else ""), brief=n.text, width=w, height=h,
                    quality=QUALITY, purpose="thumbnail" if n.purpose == "thumbnail" else
                    "scene_still" if n.purpose in ("scene", "b_roll") else "feed_visual"), provider_id=prov, run_id=run,
                    **about)

            # like speech and clips (``billable_key``): a picture of the same piece is one order, whichever try asks for it;
            # where that order failed for another try, this one asks in its own name (its own failure stays a failure)
            p, sel = picture(_task(same or brief_id, n)), selection
            if same and failed_before(p):
                p = picture(_task(brief_id, n))
            for e in pr.ENGINES if same else ():  # made before another engine was chosen: it stays
                if e.role == "artwork" and e.provider_id != prov and bought(paid := picture(_task(same, n), prov=e.provider_id)):
                    p, sel = paid, selection.model_copy(update={"pictures": e.key})
            out[n.need_id] = PreparedSample(n.need_id, sel.artwork, p.request, p.status, p.reason, p.spec_sha256, {
                "route": pr.choose(pr.Ask("artwork", content_type), sel).record()})
        elif n.role == "narration":
            why = {"route": pr.choose(pr.Ask("narration", content_type, n.language), selection).record()}
            if prov == "heygen":
                p = first_open(variant, lambda v, n=n: ct.heygen_speech(
                    task_id=_task(brief_id, n), text=n.text, language=n.language or "en",
                    voice_id=choices.voices.get(n.language or "en"), avatars=avatars, run_id=run, variant=v,
                    as_of=choices.as_of, **about))
                out[n.need_id] = PreparedSample(n.need_id, prov, p.request, p.status, p.reason, p.spec_sha256, why)
                continue
            if prov != "elevenlabs":
                held(n, prov, f"NARRATOR_NOT_SUPPORTED: {prov} speech has no approved voice; select ElevenLabs")
                continue
            use = "narration" if long_form else "short_narration"
            if len(narration(n, use, variant)) != 1:
                held(n, prov, "SEGMENTED: the text is longer than one speech request")
                continue
            p = first_open(variant, lambda v, n=n, use=use: narration(n, use, v)[0])
            out[n.need_id] = PreparedSample(n.need_id, prov, p.request, p.status, p.reason, p.spec_sha256, why)
        else:
            use = "presenter_segment" if long_form else "short_presenter"
            lip = selection.presenter_audio == "external_audio_lipsync"
            avatar, voice = _avatar(choices if choices.avatar_id else replace(choices, avatar_id=selection.avatar),
                                    avatars, brand, use, own_voice=not lip)
            if avatar and gw is not None and minors.among(gw.db, (avatar,)):  # before its speech is ordered
                held(n, prov, f"{minors.CODE}: {minors.SAY}")
                continue
            if lip:  # the narrator speaks, the avatar moves its lips: the speech is made (and paid) first
                tasks = narration(n, "presenter_audio", variant)
                if len(tasks) != 1 or tasks[0].request is None:
                    why_not = tasks[0].reason if len(tasks) == 1 else "SEGMENTED: the text is too long"
                    probe = vt.AvatarVideoTask(task_id=_task(brief_id, n), script=n.text, avatar_id=avatar or "none",
                                               voice_id="pending", language=n.language or "en", use=use)
                    no = vt.consent_problem(probe, brand, avatars, as_of=choices.as_of)
                    if no is not None and not no[0].startswith("VOICE_NOT_APPROVED"):  # both are missing: name both
                        out[n.need_id + "+voice"] = PreparedSample(n.need_id + "+voice", "elevenlabs", None, "HELD", why_not)
                        why_not = no[0]
                    held(n, prov, why_not)
                    continue
                said = first_open(variant, lambda v, n=n: narration(n, "presenter_audio", v)[0])
                voice = said.request.options["voice_id"]
                out[n.need_id + "+voice"] = PreparedSample(n.need_id + "+voice", "elevenlabs", said.request, "PREPARED",
                                                           said.reason, said.spec_sha256)
            if not avatar or not voice:
                held(n, prov, "AVATAR_OR_VOICE_PENDING_OWNER: no recorded consent covers an avatar for this brand")
                continue
            ratio = (n.width or 9) / (n.height or 16)
            if ratio < 1.2 and gw is not None and filmed_wide(gw.db, prov, avatar):
                ratio = 16 / 9  # in a tall order this presenter would stand small between two empty fields; the edit frames them
            task = vt.AvatarVideoTask(task_id=_task(brief_id, n), script=n.text, avatar_id=avatar, voice_id=voice,
                                      aspect_ratio="9:16" if ratio < 0.9 else "1:1" if ratio < 1.2 else "16:9", use=use,
                                      language=n.language or "en", variant=variant)
            # with supplied speech its real length is known later; until then the text's bound is the cost
            # the piece says how long the clip may be; the finished speech is measured against it before the clip is paid
            secs = n.max_seconds or vt.duration_bound_s(n.text, billing_increment_s=1) - vt.PADDING_S

            def presenter(e: Any, v: int, task: Any = task, lip: bool = lip, secs: int = secs, n: AssetNeed = n) -> Any:
                t = task.model_copy(update={"engine": e.purpose, "variant": v})
                planned = t if not lip else t.model_copy(update={
                    "audio_sha256": "0" * 64, "audio_provider": "elevenlabs", "audio_duration_ms": 1000 * secs})
                p = vt.prepare_avatar_video(planned, provider_id=prov, consents=avatars, voice_consents=voices,
                                            billing_increment_s=pv._increment(), as_of=choices.as_of, run_id=run, **about)
                return PreparedSample(n.need_id, prov, p.request, p.status, p.reason, p.spec_sha256,
                                      {"task": t, "lip_sync": lip})

            def filmed(v: int, n: AssetNeed = n, prov: str = prov, presenter: Any = presenter) -> Any:
                c, p = _pick(gw, n, selection, content_type, left(), lambda e: presenter(e, v))
                if p is None:
                    p = PreparedSample(n.need_id, prov, None, "HELD", "NO_PRESENTER_FITS: " + "; ".join(
                        x["engine"] + " " + x["reason"] for x in c.passed_over))
                p.detail["route"] = c.record()
                return _with_speech(gw, tenant, brand, p, out.get(n.need_id + "+voice"), again=lambda t: (
                    vt.prepare_avatar_video(t, provider_id=prov, consents=avatars, voice_consents=voices,
                                            billing_increment_s=pv._increment(), as_of=choices.as_of, run_id=run, **about)))

            out[n.need_id] = first_open(variant, filmed)
    return out


def _with_speech(gw: Any, tenant: str, brand: str, clip: Any, said: Any, *, again: Any) -> Any:
    """A clip whose speech was bought before: its real request, so a clip that is already paid counts as paid and a new
    one is counted at its real length instead of the longest allowed."""
    from sqlalchemy import text

    from brain_nexus.media.benchmark.live import PreparedSample

    if gw is None or said is None or said.request is None or clip.request is None:
        return clip
    with gw.db.scoped(tenant, brand) as conn:
        r = conn.execute(text(
            "SELECT a.sha256, a.duration_ms FROM provider_request_links l JOIN media_assets a ON a.tenant_id=l.tenant_id"
            " AND a.brand_id=l.brand_id AND a.sha256=l.asset_sha256 WHERE l.tenant_id=:t AND l.brand_id=:b"
            " AND l.request_key=:k AND a.duration_ms IS NOT NULL LIMIT 1"),
            {"t": tenant, "b": brand, "k": said.request.idempotency_key}).first()
    if r is None:
        return clip
    p = again(clip.detail["task"].model_copy(update={"audio_sha256": r[0], "audio_duration_ms": int(r[1]),
                                                     "audio_provider": "elevenlabs"}))
    if p.request is None or p.request.max_output_units > clip.request.max_output_units:
        return clip  # longer than planned: ``_clip`` refuses it before anything is paid
    return PreparedSample(clip.sample_id, clip.provider_id, p.request, p.status, p.reason, p.spec_sha256, clip.detail)


def piece_name(needs: Iterable[Need], brand: str) -> str:
    """The piece by everything it orders: the same words, voices and picture ideas are the same piece."""
    said = sorted((n.need_id, n.role, n.text) for n in needs)
    return f"piece-{hashlib.sha256(json.dumps([brand, said], ensure_ascii=False).encode()).hexdigest()[:24]}"


def _task(brief_id: str, n: Need) -> str:
    return f"{brief_id}-{n.need_id.replace(':', '-')}"[:58]


# ---- fit into the budget --------------------------------------------------------------------------------------------
def _estimates(gw: Any, prepared: Mapping[str, Any], prior: Mapping[str, str]) -> dict[str, int | None]:
    """The most each request can still cost: 0 when its answer is already recorded, ``None`` when it is not known."""
    from brain_nexus.connectors.provider_gateway import estimate_request

    return {k: 0 if prior.get(k) == "SUCCEEDED" else estimate_request(gw, p.request) if p.request is not None else None
            for k, p in prepared.items()}


def _fit(needs: Sequence[Need], prepared: Mapping[str, Any], est: Mapping[str, int | None], ceiling: int,
         prior: Mapping[str, str]) -> tuple[list[Need], list[Item]]:
    """Required needs first, then the optional ones in the engine's order while they fit."""
    def cost(n: Need) -> int:
        return (est.get(n.need_id) or 0) + (est.get(n.need_id + "+voice") or 0)

    own = [n for n in needs if prepared[n.need_id].provider_id == "local"]  # our own engine makes it: no request
    dropped = [Item(n.need_id, n.role, n.unit_id, False, "local", "DROPPED", prepared[n.need_id].reason,
                    route=prepared[n.need_id].detail.get("route")) for n in own]
    keep = [n for n in needs if n.required and n not in own]
    left = ceiling - sum(cost(n) for n in keep)
    for n in needs:
        if n.required or n in own:
            continue
        p, why = prepared[n.need_id], ""
        if p.request is None:
            why = p.reason
        elif prior.get(n.need_id, "").startswith(("FAILED", "RECONCILED")):  # the gateway never sends the same request again
            why = f"EARLIER_REQUEST_{prior[n.need_id]}: a person may order a replacement (retake)"
        elif cost(n) > left:
            why = f"BUDGET: up to {cost(n)} microcredits, {max(0, left)} left for this piece"
        if why:
            dropped.append(Item(n.need_id, n.role, n.unit_id, False, p.provider_id, "DROPPED", why,
                                max_microcredits=est.get(n.need_id)))
        else:
            keep.append(n)
            left -= cost(n)
    return [n for n in needs if n in keep], dropped


# ---- the purchase ---------------------------------------------------------------------------------------------------
@dataclass
class Plan:
    """What would be sent for one piece, and every reason it cannot be."""

    needs: list[Need]
    dropped: list[Item]
    prepared: dict[str, Any]
    estimates: dict[str, int | None]
    selection: Any
    check: dict[str, Any]

    @property
    def max_microcredits(self) -> int:
        return sum(self.estimates.get(k) or 0 for k in self.prepared)

    def view(self) -> dict[str, Any]:
        return {"ok": self.check["ok"], "problems": self.check["problems"], "max_microcredits": self.max_microcredits,
                "requests": [{"need_id": k, "provider_id": p.provider_id, "max_microcredits": self.estimates.get(k),
                              "prepared": p.status == "PREPARED", "reason": p.reason, "route": p.detail.get("route")}
                             for k, p in self.prepared.items()],
                "dropped": [i.view() for i in self.dropped],
                "selection": {"artwork": self.selection.artwork, "narration": self.selection.narration,
                              "presenter": self.selection.presenter, "presenter_audio": self.selection.presenter_audio}}


def plan(gw: Any, principal: Any, needs: Sequence[Need], *, brief_id: str, max_microcredits: int,
         confirm_spend: bool, choices: Choices = Choices(), automation_id: str | None = None,
         content_type: str | None = None, correlation_id: str = "generation",
         retakes: Mapping[str, int] | None = None, selection: Any = None, disclosure: str | None = None,
         most: Any = None) -> Plan:
    """Prepare and check a piece. Read-only: no reservation, no adapter, no request. ``disclosure``: the notes the piece
    shows to its audience; a voice or a presenter is made only for a piece that says it was made with AI. ``most``: the
    fixed maximum of this kind of piece (``piece_limits``); a larger order is refused as a whole."""
    from brain_nexus.media import piece_limits
    from brain_nexus.media.benchmark import live as L

    if not needs:
        raise GenerationRefused("NOTHING_NEEDED", "this piece needs no provider media")
    t, b = principal.scope.tenant_id, principal.scope.brand_id
    lang = next((n.language for n in needs if n.language), None)
    sel = selection or select(gw.db, t, b, automation_id=automation_id, language=lang, content_type=content_type)
    prepared = prepare(needs, tenant=t, brand=b, brief_id=brief_id, selection=sel, choices=choices,
                       correlation_id=correlation_id, retakes=retakes,
                       long_form=str(content_type or "").startswith("longform"), gw=gw,
                       content_type=str(content_type or ""), max_microcredits=max_microcredits, same=piece_name(needs, b))
    prior = L._priors(gw, t, b, prepared)
    est = _estimates(gw, prepared, prior)
    kept, dropped = _fit(needs, prepared, est, max_microcredits, prior)
    ids = {x for n in kept for x in (n.need_id, n.need_id + "+voice")}
    prepared = {k: p for k, p in prepared.items() if k in ids}
    miss = L._Problems()
    if any(n.role in ("narration", "presenter") for n in kept) and not names_ai(disclosure or ""):
        miss("AI_DISCLOSURE_MISSING", "this piece has an artificial voice or presenter and its notes do not say that it was "
             "made with AI")
    if most is not None and (why := piece_limits.over(needs, most)):
        miss("PIECE_ABOVE_MAXIMUM", "; ".join(why))
    return Plan(kept, dropped, prepared, est, sel, L.check(
        gw, principal, prepared, confirm_spend=confirm_spend, max_microcredits=max_microcredits, miss=miss))


def generate(gw: Any, principal: Any, store: Any, plan: Plan, *, brief_id: str, correlation_id: str = "generation",
             choices: Choices = Choices(), execution_id: str = "") -> Generation:
    """Send a checked plan. Raises ``GenerationRefused`` when the plan does not hold; nothing was sent then."""
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media.creative import provider_media as pm

    if not plan.check["ok"]:
        raise GenerationRefused("GENERATION_NOT_AUTHORIZED", "real media cannot be made now; nothing was sent",
                                plan.check["problems"])
    t, b, db = principal.scope.tenant_id, principal.scope.brand_id, gw.db
    items: list[Item] = []
    stopped: str | None = None
    for n in plan.needs:
        p = plan.prepared[n.need_id]
        it = Item(n.need_id, n.role, n.unit_id, n.required, p.provider_id, "NOT_SENT",
                  max_microcredits=plan.estimates.get(n.need_id), request_key=p.request.idempotency_key,
                  route=p.detail.get("route"))
        items.append(it)
        if stopped:
            it.reason = f"STOPPED: {stopped}"
            continue
        origin = {"execution_id": execution_id, "brief_id": brief_id, "ordered_by": principal.actor_id[:200]}
        if n.role != "presenter":  # a clip's own key follows from the measured speech: linked when it is known
            link(db, t, b, it, **origin)
        if n.role == "presenter":
            _clip(gw, principal, store, plan, n, it, choices=choices, correlation_id=correlation_id, origin=origin)
        else:
            if p.detail.get("project"):  # the page HyperFrames renders is kept with the piece
                store.put(t, b, p.detail["project"], _own_work(), label="motion graphic project")
            _one(gw, principal, store, p, it, n.role)
        if it.asset_sha256:
            link(db, t, b, it, **origin)
            mj.register_outputs(db, store, t, b, [it.asset_sha256], actor_id=principal.actor_id, actor_human=True,
                                roles={it.asset_sha256: ASSET_ROLE[n.role]}, run=execution_id)
        # a charge nobody can confirm, or a required part that is missing: no more money goes into this piece
        if it.status == "UNCERTAIN" or (n.required and it.status in ("FAILED", "NOT_SENT")):
            stopped = f"{n.need_id} {it.status}"
    ready = [i for i in items if i.status == "READY"]
    inputs: list[Any] = []
    for i in ready:
        if i.role not in pm.MIME:  # scenes and motion graphics are returned as ``clips`` (see ``view``)
            continue
        try:
            inputs += pm.authorize(db, store, t, b, [(i.role, i.unit_id, i.asset_sha256)])
        except pm.ProviderMediaRefused as e:
            i.status, i.reason = "FAILED", f"{e.code}: {e.message}"[:300]
    done = all(i.status == "READY" for i in items if i.required)
    s = plan.selection
    return Generation(run_id_for(brief_id), "COMPLETE" if done else "INCOMPLETE", items + plan.dropped, inputs,
                      plan.max_microcredits, {"artwork": s.artwork, "narration": s.narration, "presenter": s.presenter,
                                              "presenter_audio": s.presenter_audio}, stopped)


def _own_work() -> Any:
    """The page of a motion graphic: made here, not bought. Its licence is cleared by a person like any other asset."""
    from brain_nexus.media.rights import Provenance

    return Provenance(source="sandbox_rendered", recorded_by="generation-service")


def link(db: Any, tenant: str, brand: str, it: Item, *, execution_id: str, brief_id: str, ordered_by: str) -> None:
    """Which execution, brief and need this request belongs to and why its engine was chosen (append-only)."""
    from sqlalchemy import text

    if not it.request_key:
        return
    with db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id, brief_id,"
            " need_id, role, route, asset_sha256, ordered_by) VALUES (:t, :b, :k, :kind, :p, :e, :br, :n, :r,"
            " CAST(:route AS jsonb), :sha, :who) ON CONFLICT DO NOTHING"),
            {"t": tenant, "b": brand, "k": it.request_key, "kind": "STORED" if it.asset_sha256 else "ORDERED",
             "p": it.provider_id, "e": execution_id, "br": brief_id, "n": it.need_id, "r": it.role,
             "route": json.dumps(it.route or {}, sort_keys=True), "sha": it.asset_sha256, "who": ordered_by})


def _one(gw: Any, principal: Any, store: Any, p: Any, it: Item, role: str) -> None:
    from brain_nexus.media.benchmark.live import _outcome_status

    try:
        out = gw.execute(principal, principal.scope, p.request)
    except Exception as e:  # noqa: BLE001 - recorded; the gateway's own ledger says whether anything was sent
        it.status, it.reason = "UNCERTAIN", f"{type(e).__name__}: the outcome of this request is in the usage records"
        return
    status, it.reason = _outcome_status(out)
    it.replayed = bool(out.duplicate)
    if status != "SUCCEEDED":
        it.status = "UNCERTAIN" if status == "UNCERTAIN" else "FAILED"
        return
    asset = out.response.asset if out.response is not None else None
    if asset is None or out.response.synthetic:
        it.status, it.reason = "FAILED", "NO_PROVIDER_ASSET: the recorded answer carries no real file"
        return
    it.model_id = asset.model_id
    _keep(gw, principal, store, asset, it, role)


def _keep(gw: Any, principal: Any, store: Any, asset: Any, it: Item, role: str) -> None:
    """The answer's file in the brand's store: already there after a repeat, else read from the adapter once."""
    from brain_nexus.core.contracts import format_utc, utc_now_ms
    from brain_nexus.media import provider_assets as pa
    from brain_nexus.media.voice_tasks import gateway_reader

    t, b = principal.scope.tenant_id, principal.scope.brand_id
    try:
        have = store.head(t, b, asset.sha256)
    except Exception:  # noqa: BLE001 - not stored yet
        have = None
    if have is not None and not have.provenance.synthetic:
        it.status, it.asset_sha256, it.duration_ms = "READY", have.sha256, have.info.duration_ms
        return
    reader = gateway_reader(gw, it.provider_id)
    try:
        if reader is None:
            raise LookupError("no reader")
        ing = pa.ingest_gateway_asset(store, t, b, asset, reader, as_of=format_utc(utc_now_ms()), role=ASSET_ROLE[role])
    except Exception as e:  # noqa: BLE001 - whatever refuses the file, the order is paid: it is said, never raised
        it.status = "FAILED"
        it.reason = (f"PAID_BUT_NOT_STORED: {getattr(e, 'code', type(e).__name__)}; the file {asset.sha256[:12]} is kept with the "
                     "paid files if it arrived; the same order reads it again and pays nothing")
        return
    it.status, it.asset_sha256, it.duration_ms = "READY", ing.sha256, ing.duration_ms


def _clip(gw: Any, principal: Any, store: Any, plan: Plan, n: AssetNeed, it: Item, *, choices: Choices,
          correlation_id: str, origin: Mapping[str, str]) -> None:
    """One avatar clip through the durable ``video_jobs`` record: claimed once, then read by the provider's id."""
    from brain_nexus.core.contracts import format_utc, utc_now_ms
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media.render import presenter_video as pv
    from brain_nexus.media.render.pipelines import RenderContext

    t, b = principal.scope.tenant_id, principal.scope.brand_id
    detail = plan.prepared[n.need_id].detail
    task, run = detail["task"], plan.prepared[n.need_id].request.run_id
    if detail["lip_sync"]:
        said = plan.prepared[n.need_id + "+voice"]
        speech = Item(n.need_id + "+voice", "narration", n.unit_id, True, "elevenlabs", "NOT_SENT",
                      request_key=said.request.idempotency_key, route={"reasons": ["the narrator speaks for the presenter"]})
        link(gw.db, t, b, speech, **origin)
        _one(gw, principal, store, said, speech, "narration")
        if speech.asset_sha256:
            link(gw.db, t, b, speech, **origin)
            mj.register_outputs(gw.db, store, t, b, [speech.asset_sha256], actor_id=principal.actor_id, actor_human=True,
                                roles={speech.asset_sha256: ASSET_ROLE["narration"]}, run=origin.get("execution_id"))
        if speech.status != "READY" or not speech.duration_ms:
            it.status = "UNCERTAIN" if speech.status == "UNCERTAIN" else "FAILED"
            it.reason = "SPEECH_LENGTH_UNKNOWN: the finished speech is stored, but its length could not be measured" \
                if speech.status == "READY" else f"SPEECH_{speech.status}: {speech.reason}"
            return
        if vt.audio_duration_bound_s(speech.duration_ms, billing_increment_s=pv._increment()) > \
                plan.prepared[n.need_id].request.max_output_units:
            it.status, it.reason = "FAILED", "SPEECH_LONGER_THAN_PLANNED: the clip would cost more than was checked"
            return
        task = task.model_copy(update={"audio_sha256": speech.asset_sha256, "audio_duration_ms": speech.duration_ms,
                                       "audio_provider": "elevenlabs"})
    ctx = RenderContext(store=store, tenant_id=t, brand_id=b, as_of=format_utc(utc_now_ms()), gateway=gw,
                        recorded_by=principal.actor_id[:120], principal=principal, correlation_id=correlation_id, db=gw.db)
    from brain_nexus.media.studio_library import in_force

    vc = choices.voice_consents if choices.voice_consents is not None else in_force(gw.db, t, b)[1]
    it.request_key = vt.billable_key(t, b, it.provider_id, task)
    link(gw.db, t, b, it, **origin)
    r = pv.generate_presenter_video(ctx, task, provider_id=it.provider_id, consents=choices.avatar_consents, db=gw.db,
                                    actor_id=principal.actor_id, run_id=run, voice_consents=vc)
    job = r.get("job") or {}
    state = job.get("state")
    it.replayed = bool(r.get("duplicate"))
    it.reason = " ".join(str(x) for x in (r.get("reason"), job.get("failure_code"), job.get("hold_reason")) if x)[:300]
    it.model_id = (r.get("asset") or {}).get("model_id")
    if state == "COMPLETED" and not job.get("synthetic", True) and job.get("asset_sha256"):
        it.status, it.asset_sha256, it.duration_ms = "READY", job["asset_sha256"], job.get("duration_ms")
    elif state in ("SUBMITTED", "PROCESSING", "PREPARED"):
        it.status = "RENDERING"  # paid for; the presenter jobs page reads it by its id, it is never ordered again
    else:
        it.status = "UNCERTAIN" if state == "UNCERTAIN" else "FAILED"


# ---- for the production ---------------------------------------------------------------------------------------------
def provider_media_body(inputs: Iterable[Any]) -> dict[str, Any]:
    """The inputs in the shape ``POST /creative/lab/productions`` takes as ``provider_media``."""
    from brain_nexus.sandbox.creative_lab_router import CreativeLabProviderMedia

    out: dict[str, Any] = {}
    for i in inputs:
        if i.role != "artwork":
            out.setdefault(i.role, {})[i.unit_id] = i.asset_sha256
        elif i.unit_id is None:
            out["artwork_sha256"] = i.asset_sha256
        else:
            out.setdefault("artwork", {})[i.unit_id] = i.asset_sha256
    per_unit = out.get("artwork")
    if per_unit and "artwork" not in CreativeLabProviderMedia.model_fields:  # an engine with one picture per piece
        out.pop("artwork")
        out.setdefault("artwork_sha256", per_unit[min(per_unit)])
    return out


def usage(db: Any, tenant: str, brand: str, brief_ids: Sequence[str]) -> dict[str, Any]:
    """What the pictures, voices and clips of these briefs used and cost, from the append-only usage records."""
    from sqlalchemy import text

    runs = [run_id_for(x) for x in brief_ids]
    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT request_key, provider_id, model_id, run_id, kind, estimate_microcredits, input_units, output_units,"
            " cost_microcredits, cost_status, created_at FROM staging_usage_records WHERE tenant_id=:t AND brand_id=:b"
            " AND run_id = ANY(:r) AND NOT synthetic ORDER BY seq"), {"t": tenant, "b": brand, "r": runs}).mappings()
        by: dict[str, dict[str, Any]] = {}
        for r in rows:
            x = by.setdefault(r["request_key"], {
                "kind": {"image": "picture", "speech": "voice", "video": "clip"}.get(
                    str(r["request_key"]).split(":")[1] if ":" in str(r["request_key"]) else "", "request"),
                "provider_id": r["provider_id"], "model_id": r["model_id"], "brief_id": r["run_id"][4:],
                "reserved_microcredits": None, "cost_microcredits": None, "cost_status": None, "units": None,
                "created_at": r["created_at"], "status": "RESERVED"})
            x["status"] = r["kind"]
            x["reserved_microcredits"] = r["estimate_microcredits"] if r["kind"] == "RESERVED" else \
                x["reserved_microcredits"]
            if r["kind"] in ("SETTLED", "RECONCILED", "CORRECTION", "UNCERTAIN"):
                x["cost_microcredits"], x["cost_status"] = r["cost_microcredits"], r["cost_status"]
                x["units"] = r["output_units"] or r["input_units"] or x["units"]
            elif r["kind"] == "RELEASED":
                x["cost_microcredits"], x["cost_status"] = 0, "KNOWN"
    where = {r["request_key"]: r for r in links(db, tenant, brand, brief_ids=brief_ids)}
    for k, x in by.items():
        x |= {f: (where.get(k) or {}).get(f) or None for f in ("need_id", "role", "execution_id", "asset_sha256", "route")}
    items = list(by.values())
    known = [x["cost_microcredits"] for x in items if x["cost_microcredits"] is not None]
    totals: dict[str, int] = {}
    for x in items:
        totals[x["provider_id"]] = totals.get(x["provider_id"], 0) + int(x["cost_microcredits"] or 0)
    return {"items": items, "by_provider": [{"provider_id": k, "cost_microcredits": v} for k, v in sorted(totals.items())],
            "cost_microcredits": sum(known) if items else None, "unsettled": len(items) - len(known),
            "note": "pictures and clips are recorded at their approved maximum until the billing approver enters the "
                    "provider's own figure"}


def links(db: Any, tenant: str, brand: str, *, brief_ids: Sequence[str] | None = None, execution_id: str | None = None,
          asset_sha256: str | None = None) -> list[dict[str, Any]]:
    """Requests with their execution, brief, engine choice and stored asset, oldest first; one row per request."""
    from sqlalchemy import text

    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT request_key, provider_id, execution_id, brief_id, need_id, role, ordered_by,"
            " (array_agg(route ORDER BY seq))[1] AS route, min(created_at) AS ordered_at,"
            " max(asset_sha256) AS asset_sha256 FROM provider_request_links"
            " WHERE tenant_id=:t AND brand_id=:b AND (CAST(:br AS text[]) IS NULL OR brief_id = ANY(:br))"
            " AND (CAST(:e AS text) IS NULL OR execution_id = :e)"
            " GROUP BY request_key, provider_id, execution_id, brief_id, need_id, role, ordered_by"
            " HAVING CAST(:s AS text) IS NULL OR max(asset_sha256) = :s ORDER BY min(seq) LIMIT 1000"),
            {"t": tenant, "b": brand, "br": list(brief_ids) if brief_ids is not None else None, "e": execution_id,
             "s": asset_sha256}).mappings()
        return [dict(r) for r in rows]


def briefs_of_run(db: Any, tenant: str, brand: str, run_id: str) -> list[str]:
    """The creative briefs a production run ordered (its script reference names the run)."""
    from sqlalchemy import text

    with db.scoped(tenant, brand) as conn:
        return [str(x) for x in conn.execute(text(
            "SELECT brief_id FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b"
            " AND brief->'messaging'->>'copy_ref' = :c ORDER BY brief_id"),
            {"t": tenant, "b": brand, "c": f"script:production-run:{run_id}"}).scalars()]


# ---- one order, for the route and for a worker --------------------------------------------------------------------------
def open_order(db: Any, settings: Any, principal: Any, *, brief_id: str, max_images: int, max_microcredits: int,
               confirm_spend: bool, choices: Choices = Choices(), automation_id: str | None = None,
               retakes: Mapping[str, int] | None = None, correlation_id: str = "generation", gateway: Any = None,
               store: Any = None) -> tuple[Any, Plan]:
    """``(gateway, checked plan)`` for a stored brief of the principal's brand. Read-only: nothing is sent or reserved."""
    from sqlalchemy import text

    from brain_nexus.media.creative.brief import StructuredCreativeBrief, brief_digest
    from brain_nexus.media.creative.language import label
    from brain_nexus.media.creative.produce import CreativeProductionError, draft_wording
    from brain_nexus.media.piece_limits import MOST

    t, b = principal.scope.tenant_id, principal.scope.brand_id
    with db.scoped(t, b) as conn:
        row = conn.execute(text("SELECT brief, brief_sha256 FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b AND"
                                " brief_id=:i"), {"t": t, "b": b, "i": brief_id}).first()
    if row is None:
        raise GenerationRefused("NOT_FOUND", "creative brief not found")
    brief = StructuredCreativeBrief.model_validate(row[0])
    if brief_digest(brief) != row[1] or (brief.tenant_id, brief.brand_id) != (t, b):
        raise GenerationRefused("BRIEF_INTEGRITY_FAILED", "the stored brief's digest or scope does not match")
    try:  # a server refuses such a piece when it is drawn: then nothing may have been bought for it
        draft_wording(brief)
    except CreativeProductionError as e:
        raise GenerationRefused(e.code, e.message) from e
    gw = gateway if gateway is not None else _gateway(db, settings, t, b, store)
    needs = needs_of(brief, max_images=max_images)
    choices, sel = _studio(db, settings, t, b, brief, choices, automation_id, any(n.role == "presenter" for n in needs))
    needs = (*needs, *moving_needs(brief, sel))
    run = str(brief.messaging.copy_ref or "").startswith("script:production-run:")
    return gw, plan(gw, principal, needs, brief_id=brief_id, selection=sel, most=MOST.get(brief.format_key) if run else None,
                    max_microcredits=max_microcredits, confirm_spend=confirm_spend, choices=choices,
                    automation_id=automation_id, content_type=brief.format_key, correlation_id=correlation_id,
                    retakes=retakes, disclosure=" ".join([  # the engine adds its own line wherever a voice is generated
                        *(x.text for x in brief.disclaimers), label(brief.audience.language, "tell_ai_voice")]))


def _studio(db: Any, settings: Any, tenant: str, brand: str, brief: Any, choices: Choices, automation_id: str | None,
            presenter: bool) -> tuple[Choices, Any]:
    """The order with the run's stored choice (``studio_choice``), the client's approved rights beside the owner's files, and
    the channel's and workflow's preferences. What the order itself names comes first."""
    from sqlalchemy import text

    from brain_nexus.media import provider_pipeline as pp
    from brain_nexus.media import studio_choice as sc
    from brain_nexus.media import voice_direction as vd
    from brain_nexus.media.studio_library import in_force

    if choices.avatar_consents is None or choices.voice_consents is None:
        faces, sounds = in_force(db, tenant, brand)
        choices = replace(choices, avatar_consents=choices.avatar_consents if choices.avatar_consents is not None else faces,
                          voice_consents=choices.voice_consents if choices.voice_consents is not None else sounds)
    ref = str(getattr(brief.messaging, "copy_ref", None) or "")
    run = ref.removeprefix("script:production-run:")
    if run == ref:
        return choices, None
    with db.scoped(tenant, brand) as conn:
        ob = conn.execute(text("SELECT objective FROM brain_executions WHERE CAST(execution_id AS text)=:e AND tenant_id=:t"),
                          {"e": run, "t": tenant}).scalar() or {}
    s = ob.get("studio") or {}
    sel = select(db, tenant, brand, automation_id=automation_id or ob.get("automation_id"), language=brief.audience.language,
                 content_type=brief.format_key, account_id=s.get("account_id"),
                 steps=pp.PipelineOverride.model_validate(s["preferences"]) if s.get("preferences") else None)
    who = sc.choices_for(db, settings, tenant, brand, run)
    if who is None:
        return replace(choices, direction=choices.direction or vd.direction(db, tenant, brand, brief.audience.language, sel)), sel
    sel = sc.narrated(sel, who["narration"])
    if presenter and sel.presenter != "none" and not (choices.avatar_id or who["avatar_id"]):
        raise GenerationRefused("PRESENTER_NOT_CHOSEN", "nobody is chosen to present this piece yet; choose one of the "
                                "proposals stored with the run (nothing was sent)")
    if who["speech_model"]:
        sel = sel.model_copy(update={"speech_model": who["speech_model"]})
    if who["engine"] in ("avatar_6", "avatar_3"):
        sel = sel.model_copy(update={"presenter_engine": who["engine"]})
    return replace(choices, avatar_id=choices.avatar_id or who["avatar_id"], voices={**who["voices"], **choices.voices},
                   direction=choices.direction or who["direction"]), sel


def _gateway(db: Any, settings: Any, tenant: str, brand: str, store: Any) -> Any:
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.connectors.provider_setup import configure_gateway

    def speech(sha: str) -> tuple[bytes, str]:
        st = store or open_store(db)
        return st.get(tenant, brand, sha), st.head(tenant, brand, sha).info.mime_type

    return configure_gateway(ProviderGateway(db, settings), audio_source=speech)


def open_store(db: Any) -> Any:
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media.store import MediaStoreError

    try:
        st = mj.job_store(db=db)
    except (MediaStoreError, ValueError) as e:
        raise GenerationRefused(getattr(e, "code", None) or "MEDIA_STORE_NOT_CONFIGURED", str(e)[:300]) from e
    if st is None:
        raise GenerationRefused("MEDIA_STORE_NOT_CONFIGURED", "the media store is not configured")
    return st


def order(db: Any, settings: Any, principal: Any, *, brief_id: str, execution_id: str = "",
          choices: Choices = Choices(), correlation_id: str = "generation", store: Any = None, credits: Any = None,
          **ask: Any) -> dict[str, Any]:
    """Plan, check and make the real media of one stored brief (``ask``: the other arguments of ``open_order``). ``credits``: the
    client's credits for an order that no piece has paid for (``commercial.work_credits``), held before anything is sent."""
    from brain_nexus.connectors.development_mode import started_by

    with started_by(principal.actor_id, bool(getattr(principal, "human", False))):
        gw, pl = open_order(db, settings, principal, brief_id=brief_id, choices=choices, correlation_id=correlation_id,
                            store=store, **ask)
        if not pl.check["ok"]:  # before the store is opened
            raise GenerationRefused("GENERATION_NOT_AUTHORIZED", "real media cannot be made now; nothing was sent",
                                    pl.check["problems"])
        files = store or open_store(db)
        if credits is not None:
            credits.hold(pl)
        try:
            res = generate(gw, principal, files, pl, brief_id=brief_id, correlation_id=correlation_id, choices=choices, execution_id=execution_id)
        except GenerationRefused:  # nothing was sent
            if credits is not None:
                credits.let_go()
            raise
        if credits is not None:
            credits.close(res.items)
    return {"brief_id": brief_id, **res.view()}


def starter_of_run(db: Any, settings: Any, tenant: str, brand: str, run_id: str) -> Any:
    """The person who answers for a running production run in ``real`` mode, read from the records; the caller names nobody:
    who started it, or, for an automation, who gave the standing approval it runs under (Mission 45). A run of a schedule, an
    event or a workload without such an approval has no such person and is refused."""
    from brain_nexus.agents.central_brain.production_b9c import KIND
    from brain_nexus.agents.central_brain.store import BrainStore
    from brain_nexus.connectors import client_spend as cs
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    row = BrainStore(db, settings).get(tenant, brand, run_id)
    ob = (row or {}).get("objective") or {}
    if row is None or ob.get("kind") != KIND:
        raise GenerationRefused("NOT_FOUND", "production run not found")
    given = (((row.get("result") or {}).get("state")) or {}).get("delegation") or {}
    roles = frozenset(given.get("roles") or ()) & {"publisher", "brand_editor"}
    with db.scoped(tenant, brand) as conn:
        paid = cs.paid_run(conn, run_id)
    if row["status"] != "RUNNING" or ob.get("ai_mode") != "real" or not (paid or given.get("human") is True) or not roles:
        raise GenerationRefused("HUMAN_OPERATOR_REQUIRED", "real media are made only for a running production run that a "
                                "named person started in real mode")
    return Principal(actor_id=paid["started_by"] if paid else row["actor_id"], roles=roles, human=True,
                     scope=Scope(tenant_id=tenant, brand_id=brand, property_id=row.get("property_id")))


def order_for_run(db: Any, settings: Any, *, tenant_id: str, brand_id: str, run_id: str, brief_id: str, max_images: int,
                  max_microcredits: int, automation_id: str | None = None, correlation_id: str = "generation",
                  gateway: Any = None, store: Any = None) -> dict[str, Any]:
    """The order of a production run that a worker carries out, in the name of the person who started the run. Calling it
    again after a crash buys nothing twice: finished orders are replayed from the record, a clip that is still rendering
    is read by its id, and an order whose outcome is unknown refuses the call until a person has looked at it. The orders
    of a client's paid run are bound to it (``connectors.client_spend``): only its own money pays for them."""
    from brain_nexus.connectors import client_spend as cs

    who = starter_of_run(db, settings, tenant_id, brand_id, run_id)
    with db.scoped(tenant_id, brand_id) as conn:
        paid = cs.paid_run(conn, run_id) is not None
    if paid:
        gateway = cs.for_run(gateway if gateway is not None else _gateway(db, settings, tenant_id, brand_id, store), run_id)
    return order(db, settings, who, brief_id=brief_id, execution_id=run_id, correlation_id=correlation_id, store=store,
                 max_images=max_images, max_microcredits=max_microcredits, confirm_spend=True, automation_id=automation_id,
                 gateway=gateway)


__all__ = ["ASSET_ROLE", "Choices", "Generation", "GenerationRefused", "Item", "MAX_IMAGES", "MAX_RETAKES", "Plan",
           "briefs_of_run", "generate", "link", "links", "needs_of",
           "open_order", "order", "order_for_run", "plan", "prepare", "provider_media_body", "run_id_for", "select",
           "starter_of_run", "usage"]
