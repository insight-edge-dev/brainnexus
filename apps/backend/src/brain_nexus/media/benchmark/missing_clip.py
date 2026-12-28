"""One missing presenter clip for a finished film (Mission 45, operator-approved beyond RC4, PROPOSED).

A presenter film that shows its presenter too little gets one more clip: for a scene that has a voice and no presenter. The
clip speaks exactly the stored speech of that scene (lip-sync), with the presenter and the voice of the film's other clips.
Script, voice and pictures stay as they are, and the film is composed again from stored files.

``offer`` reads and calculates; it sends nothing. ``order`` buys at most this one clip: a clip that is already there is used
again, an open or unclear order refuses the call, and the authorization of the owner allows one request. ``media_of`` is what
the engine needs to compose the film again.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text

MOST_EVER = 1_000_000  # microcredits: no clip of this kind costs more, whatever a person types
MOST_USUAL = 900_000  # the limit when the person names none
PROVIDER = "heygen"
OPEN = frozenset({"PREPARED", "SUBMITTED", "PROCESSING", "UNCERTAIN"})


class ClipRefused(Exception):
    """Nothing was sent."""

    def __init__(self, code: str, message: str, problems: list[dict[str, Any]] | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.problems = code, message, problems or []


@dataclass(frozen=True)
class Offer:
    brief_id: str
    unit_id: str
    format_key: str
    run_id: str  # the production run the film belongs to, "" when there is none
    scene_no: int
    headline: str
    speech_sha256: str
    speech_ms: int
    scene_ms: int
    film_ms: int
    seen_ms: int
    share_needed: float
    aspect: str
    task: Any  # video_tasks.AvatarVideoTask
    price: int  # microcredits a second
    step_s: int
    reserved_s: int
    inputs: tuple[tuple[str, str | None, str], ...] = field(repr=False, default=())
    have: str | None = None  # the clip that was bought before and is not in the film yet

    @property
    def share_now(self) -> float:
        return self.seen_ms / self.film_ms

    @property
    def share_after(self) -> float:
        return (self.seen_ms + self.scene_ms) / self.film_ms

    @property
    def likely_s(self) -> int:
        """Both clips measured so far came back as long as their speech."""
        return math.ceil(math.ceil(self.speech_ms / 1000) / self.step_s) * self.step_s

    @property
    def reserved(self) -> int:
        """What is reserved and booked: the most the order can cost by the rule of every lip-synced clip."""
        return 0 if self.have else self.reserved_s * self.price

    @property
    def likely(self) -> int:
        return 0 if self.have else self.likely_s * self.price


def film_of(db: Any, tenant: str, brand: str, brief_id: str) -> tuple[Any, dict[str, Any]]:
    """The stored brief and the newest real production of it."""
    from brain_nexus.media.creative.brief import StructuredCreativeBrief, brief_digest

    at = {"t": tenant, "b": brand, "i": brief_id}
    with db.scoped(tenant, brand) as conn:
        row = conn.execute(text("SELECT brief, brief_sha256 FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b AND"
                                " brief_id=:i"), at).first()
        made = conn.execute(text(
            "SELECT report->'production' FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b AND brief_id=:i AND NOT"
            " synthetic AND report->'production'->'video' IS NOT NULL ORDER BY created_at DESC, report_id DESC LIMIT 1"), at).scalar()
    if row is None or not isinstance(made, dict):
        raise ClipRefused("FILM_NOT_FOUND", "this brand has no finished real film with this name")
    brief = StructuredCreativeBrief.model_validate(row[0])
    if brief_digest(brief) != row[1]:
        raise ClipRefused("BRIEF_INTEGRITY_FAILED", "the stored plan of the film does not match its digest")
    return brief, made


def share_of(made: Mapping[str, Any]) -> float:
    """How much of the film shows the presenter."""
    from brain_nexus.media.creative import qc

    length = int((made.get("video") or {}).get("duration_ms") or 0)
    return round(sum(b - a for a, b in qc.presenter_seen(dict(made))) / length, 4) if length else 0.0


def prices_in_force() -> tuple[dict[str, int], int]:
    """The prices a second of the two presenters and the billing step, as the owner recorded them on this computer."""
    from brain_nexus.connectors import model_routing as mr
    from brain_nexus.connectors.provider_setup import provider_config_path
    from brain_nexus.media.render import presenter_video as pv

    path = provider_config_path(None)
    rates = mr.rates_from(mr.load_config(path)) if path.is_file() else {}
    return {e: r.output_microcredits_per_unit for e, m in (("avatar_6", "heygen-avatar-6"), ("avatar_3", "avatar_iii"))
            if (r := rates.get((PROVIDER, m))) is not None}, pv._increment()


def _clip_job(db: Any, tenant: str, brand: str, sha: str) -> dict[str, Any] | None:
    with db.scoped(tenant, brand) as conn:
        r = conn.execute(text("SELECT avatar_id, voice_id, settings, provider_id FROM video_jobs WHERE tenant_id=:t AND"
                              " brand_id=:b AND asset_sha256=:s AND state='COMPLETED' AND NOT synthetic ORDER BY created_at"
                              " DESC LIMIT 1"), {"t": tenant, "b": brand, "s": sha}).mappings().first()
    return dict(r) if r else None


def offer(db: Any, tenant: str, brand: str, *, brief_id: str, unit_id: str, prices: Mapping[str, int], step_s: int) -> Offer:
    """What the clip would be and cost. ``prices``: microcredits a second by engine, as the owner confirmed them."""
    from brain_nexus.media import piece_limits
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media.creative import qc
    from brain_nexus.media.creative.formats import FORMATS
    from brain_nexus.media.creative.produce import timed_text

    brief, made = film_of(db, tenant, brand, brief_id)
    fmt, video = FORMATS.get(brief.format_key), made.get("video") or {}
    units = {u.unit_id: (n, u) for n, u in enumerate(brief.units, 1)}
    if fmt is None or fmt.presenter != "full":
        raise ClipRefused("NOT_A_PRESENTER_FILM", f"{brief.format_key} is not led by a presenter")
    if unit_id not in units:
        raise ClipRefused("SCENE_NOT_FOUND", f"the film has the scenes {', '.join(units)}")
    given = tuple((i["role"], i.get("unit_id"), i["asset_sha256"]) for i in made.get("provider_inputs") or [])
    clips = {u: s for r, u, s in given if r == "presenter"}
    voices = {u: s for r, u, s in given if r == "narration"}
    if unit_id in clips:
        raise ClipRefused("CLIP_ALREADY_IN_THE_FILM", f"{unit_id} shows the presenter already; nothing is ordered")
    if not clips or unit_id not in voices:
        raise ClipRefused("NOTHING_TO_SPEAK_FROM", f"{unit_id} has no stored voice of its own, or the film has no presenter yet")
    most = piece_limits.MOST.get(brief.format_key)
    if most is not None and len(clips) >= most.clips:
        raise ClipRefused("PIECE_ABOVE_MAXIMUM", f"this kind of film has at most {most.clips} presenter clips")
    like = _clip_job(db, tenant, brand, clips[min(clips)])
    if like is None or like["provider_id"] != PROVIDER:
        raise ClipRefused("PRESENTER_NOT_KNOWN", "the record of the film's first clip does not name its presenter")
    with db.scoped(tenant, brand) as conn:
        ms = conn.execute(text("SELECT duration_ms FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s AND NOT"
                               " synthetic"), {"t": tenant, "b": brand, "s": voices[unit_id]}).scalar()
    if not ms:
        raise ClipRefused("SPEECH_LENGTH_UNKNOWN", "the length of the stored voice is not known")
    s, engine = dict(like["settings"] or {}), "avatar_3" if (like["settings"] or {}).get("engine") == "presenter_economy" else "avatar_6"
    if not prices.get(engine):
        raise ClipRefused("PRICE_NOT_CONFIRMED", "nobody has confirmed a price a second for this presenter")
    n, unit = units[unit_id]
    task = vt.AvatarVideoTask(
        task_id=f"{brief_id}-pres-{unit_id}"[:58], script=timed_text(unit, True), avatar_id=like["avatar_id"], voice_id=like["voice_id"],
        aspect_ratio=s.get("aspect_ratio") or "16:9", use=s.get("use") or "short_presenter", language=s.get("language") or "en",
        engine="presenter_economy" if engine == "avatar_3" else "presenter_premium", audio_sha256=voices[unit_id],
        audio_duration_ms=int(ms), audio_provider="elevenlabs")
    bound = vt.audio_duration_bound_s(int(ms), billing_increment_s=step_s)
    if most is not None and bound > most.longest_clip:
        raise ClipRefused("PIECE_ABOVE_MAXIMUM", f"a clip of this kind of film has at most {most.longest_clip} s, this one could have {bound} s")
    scene = next((x for x in video.get("scenes") or [] if x.get("unit_id") == unit_id), None)
    if scene is None or not video.get("duration_ms"):
        raise ClipRefused("FILM_NOT_MEASURED", "the stored film does not say how long its scenes are")
    ref = str(brief.messaging.copy_ref or "")
    run = ref.removeprefix("script:production-run:")
    return Offer(brief_id=brief_id, unit_id=unit_id, format_key=brief.format_key, run_id=run if run != ref else "", scene_no=n,
                 headline=unit.headline, speech_sha256=voices[unit_id], speech_ms=int(ms), scene_ms=int(scene["duration_ms"]),
                 film_ms=int(video["duration_ms"]), seen_ms=sum(b - a for a, b in qc.presenter_seen(made)),
                 share_needed=qc.PRESENTER_MIN_SHARE,
                 aspect=str(video.get("aspect") or s.get("aspect_ratio") or "9:16"), task=task, price=int(prices[engine]), step_s=step_s,
                 reserved_s=bound, inputs=given,
                 have=_bought(db, tenant, brand, task))


def _bought(db: Any, tenant: str, brand: str, task: Any) -> str | None:
    """The file of the same order when it was made before. An order that is still open, or unclear, refuses."""
    from brain_nexus.media import video_tasks as vt

    with db.scoped(tenant, brand) as conn:
        r = conn.execute(text("SELECT state, asset_sha256 FROM video_jobs WHERE tenant_id=:t AND idempotency_key=:k"),
                         {"t": tenant, "k": vt.billable_key(tenant, brand, PROVIDER, task)}).first()
    if r is None or r[0] in ("REFUSED", "HELD"):  # nothing was sent
        return None
    if r[0] == "COMPLETED":
        return str(r[1])
    raise ClipRefused("CLIP_ALREADY_ORDERED", f"this clip was ordered before and is {r[0]}: "
                      + ("the presenter jobs in the dashboard read it by its number" if r[0] in OPEN else
                         "a second order is a decision of its own") + "; nothing is ordered")


def why_not(o: Offer, most: int) -> tuple[str, str] | None:
    """The reason this clip is not ordered under the limit a person has given."""
    from brain_nexus.media.benchmark.costs import usd

    if not 0 < most <= MOST_EVER:
        return "LIMIT_NOT_ALLOWED", f"the limit is more than 0 and at most USD {usd(MOST_EVER)} for one clip"
    if o.share_after < o.share_needed:
        return "CLIP_NOT_ENOUGH", (f"with scene {o.scene_no} the presenter is visible for {o.share_after:.1%} of the film; "
                                   f"{o.share_needed:.0%} are needed")
    if o.reserved > most:
        return "CLIP_ABOVE_LIMIT", (
            f"{o.reserved_s} s have to be reserved (the voice of {o.speech_ms / 1000:.3f} s, rounded up, and 3 s that a clip may run "
            f"longer), USD {usd(o.reserved)}; the limit is USD {usd(most)}. HeyGen will probably bill {o.likely_s} s, USD {usd(o.likely)}")
    return None


def lines(o: Offer, most: int) -> list[str]:
    """What the person reads before the decision."""
    from brain_nexus.media.benchmark.costs import usd

    out = [f"ONE presenter clip for the film {o.brief_id}, scene {o.scene_no} ({o.unit_id}): \"{o.headline}\".",
           f"  It speaks the stored voice of this scene ({o.speech_ms / 1000:.3f} s): \"{o.task.script}\"",
           f"  The same presenter ({o.task.avatar_id}) and the same voice ({o.task.voice_id}) as in the film's other clips.",
           f"  The presenter is visible for {o.seen_ms / 1000:.1f} of {o.film_ms / 1000:.1f} s now ({o.share_now:.1%}). With this scene "
           f"({o.scene_ms / 1000:.1f} s) it is {(o.seen_ms + o.scene_ms) / 1000:.1f} s ({o.share_after:.1%}; needed: {o.share_needed:.0%})."]
    if o.have:
        return [*out, "  The clip was paid for before and is stored. Nothing is ordered; the film is only composed again."]
    return [*out, f"  Price: USD {usd(o.price)} a second, billed in steps of {o.step_s} s.",
            f"  Reserved and booked: {o.reserved_s} s = USD {usd(o.reserved)}. This is the most it can cost.",
            f"  Probably billed by HeyGen: {o.likely_s} s = USD {usd(o.likely)} (the two clips measured so far were as long as their voice).",
            f"  Your limit for this order: USD {usd(most)}."]


def order(db: Any, settings: Any, principal: Any, o: Offer, *, most: int, gateway: Any = None, store: Any = None) -> dict[str, Any]:
    """Buy the clip, once. Raises ``ClipRefused`` when anything speaks against it; nothing was sent then."""
    from brain_nexus.connectors.development_mode import started_by
    from brain_nexus.core.contracts import format_utc, utc_now_ms
    from brain_nexus.media import generation as gen
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media import studio_minors as minors
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media.benchmark import live as L
    from brain_nexus.media.render import presenter_video as pv
    from brain_nexus.media.render.pipelines import RenderContext
    from brain_nexus.media.studio_library import in_force

    if (no := why_not(o, most)) is not None:
        raise ClipRefused(*no)
    if o.have:
        return {"asset_sha256": o.have, "ordered": False}
    t, b, corr = principal.scope.tenant_id, principal.scope.brand_id, f"missing-clip-{o.brief_id}"
    if minors.among(db, (o.task.avatar_id,)):
        raise ClipRefused(minors.CODE, minors.SAY)
    faces, sounds = in_force(db, t, b)
    run = f"clip-{o.brief_id}-{o.unit_id}"
    need = f"pres:{o.unit_id}"
    with started_by(principal.actor_id, bool(getattr(principal, "human", False))):
        gw = gateway if gateway is not None else gen._gateway(db, settings, t, b, store)
        p = vt.prepare_avatar_video(o.task, tenant_id=t, brand_id=b, correlation_id=corr, provider_id=PROVIDER, consents=faces,
                                    voice_consents=sounds, billing_increment_s=pv._increment(), run_id=run)
        seen = L.check(gw, principal, {need: L.PreparedSample(need, PROVIDER, p.request, p.status, p.reason, p.spec_sha256)},
                       confirm_spend=True, max_microcredits=most)
        if not seen["ok"]:
            raise ClipRefused(seen["codes"][0], "; ".join(x["detail"] for x in seen["problems"])[:900], seen["problems"])
        st = store if store is not None else gen.open_store(db)
        it = gen.Item(need, "presenter", o.unit_id, True, PROVIDER, "NOT_SENT", request_key=vt.billable_key(t, b, PROVIDER, o.task),
                      route={"reasons": ["one missing clip, ordered by a person"]})
        origin = {"execution_id": o.run_id, "brief_id": o.brief_id, "ordered_by": principal.actor_id[:200]}
        gen.link(db, t, b, it, **origin)
        ctx = RenderContext(store=st, tenant_id=t, brand_id=b, as_of=format_utc(utc_now_ms()), gateway=gw, db=db,
                            recorded_by=principal.actor_id[:120], principal=principal, correlation_id=corr)
        r = pv.generate_presenter_video(ctx, o.task, provider_id=PROVIDER, consents=faces, db=db, actor_id=principal.actor_id,
                                        run_id=run, voice_consents=sounds)
        job = r.get("job") or {}
        if job.get("state") != "COMPLETED" or job.get("synthetic", True) or not job.get("asset_sha256"):
            raise ClipRefused("CLIP_NOT_READY", f"the order is {job.get('state') or 'not made'}: " + " ".join(
                str(x) for x in (r.get("reason"), job.get("failure_code"), job.get("hold_reason")) if x)[:300]
                + ". It is not repeated; the presenter jobs in the dashboard show what became of it")
        it.status, it.asset_sha256 = "READY", job["asset_sha256"]
        gen.link(db, t, b, it, **origin)
        mj.register_outputs(db, st, t, b, [it.asset_sha256], actor_id=principal.actor_id, actor_human=True,
                            roles={it.asset_sha256: gen.ASSET_ROLE["presenter"]}, run=origin.get("execution_id"))
    return {"asset_sha256": it.asset_sha256, "ordered": not r.get("duplicate")}


def media_of(o: Offer, clip: str) -> dict[str, Any]:
    """The film's own files and the new clip, as ``POST /creative/lab/productions`` takes them."""
    return as_media((*o.inputs, ("presenter", o.unit_id, clip)))


def stored_media(made: Mapping[str, Any]) -> dict[str, Any]:
    """The files a finished film was made from, in the same form."""
    return as_media((i["role"], i.get("unit_id"), i["asset_sha256"]) for i in made.get("provider_inputs") or [])


def as_media(files: Iterable[tuple[str, str | None, str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for role, unit, sha in files:
        if unit is None:
            out["artwork_sha256"] = sha
        else:
            out.setdefault(role, {})[unit] = sha
    return out


__all__ = ["ClipRefused", "MOST_EVER", "MOST_USUAL", "Offer", "film_of", "lines", "media_of", "offer", "order", "prices_in_force",
           "share_of", "stored_media", "why_not"]
