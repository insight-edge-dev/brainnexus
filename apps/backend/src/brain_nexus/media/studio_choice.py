"""Who presents and who speaks in one piece (Avatar & Voice Studio, beyond RC4). Plain rules; no model decides anything.

``mode`` of the preferences decides who picks:

* ``manual``: exactly the avatar and voice named in the preferences. Is none named, the piece gets proposals and nobody is
  taken silently.
* ``automatic``: the best match among what is open to this client (its collections, its own approved ones, what the
  preferences name, what has a right on record). The points come only from what the provider itself states (name words,
  engines, orientation, languages, its own gender label), the settings, and real approved results of earlier pieces. Two
  clients with the same catalogue get different presenters when nothing else decides.

Every choice is stored with its candidates and reasons, and with the run it is for. Until something was ordered for the run
a person may replace it. Plan, rights and account are only needed for real generation: a simulated run says what would be
missing and goes on with the simulated presenter and voice.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import speech_credits as sc
from brain_nexus.connectors import speech_models as sm
from brain_nexus.core.authz import Principal, why_not_property
from brain_nexus.core.clients import ClientError, claim, is_platform_admin, row
from brain_nexus.core.taxonomy import audit_both, uuid_or_422
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import provider_routing as pr
from brain_nexus.media import studio_library as sl
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_direction as vd
from brain_nexus.media.benchmark.costs import PRICES
from brain_nexus.media.studio_catalogue import MOCK

# format -> (shape of the picture, usual seconds, does somebody speak)
FORMS: dict[str, tuple[str, int, bool]] = {
    **{k: ("portrait", 45, True) for k in ("shorts", "youtube_short", "faceless_short", "presenter_short", "hybrid_short")},
    **{k: ("landscape", 360, True) for k in ("longform", "youtube_longform", "longform_education")},
    "presenter_video": ("landscape", 120, True),
    **{k: ("square", 0, False) for k in ("static", "carousel", "whatsapp", "whatsapp_text", "whatsapp_image",
                                         "whatsapp_carousel", "static_graphic")}}
# word in the category, the audience or the brand's tone -> words of the provider that fit it (``studio_catalogue.WORDS``)
FITS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("money and business", r"financ|forex|trad|invest|market|bank|business|econom|risk|tax|insur|crypto",
     ("professional", "business", "formal", "business casual", "suit", "blazer", "office", "studio", "desk")),
    ("news", r"news|update|report", ("news", "professional", "studio", "desk")),
    ("teaching", r"educat|teach|learn|beginner|student|course|lesson|basics", ("teaching", "professional", "classroom", "library")),
    ("health", r"health|medic|clinic|doctor", ("medical", "professional", "lab coat")),
    ("fitness", r"fitness|sport|workout|yoga", ("fitness", "gym")),
    ("a relaxed tone", r"friendly|conversational|casual|relaxed|warm|lifestyle|travel|food|fashion",
     ("casual", "business casual", "lifestyle", "home", "sofa", "cafe")),
    ("a serious tone", r"professional|authoritative|formal|serious|executive", ("professional", "business", "formal", "suit")))
VOICE_FITS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("explaining", r"financ|forex|trad|invest|market|educat|teach|learn|beginner|risk|business|news",
     ("informative educational", "narration", "news", "professional", "clear", "confident", "calm")),
    ("a relaxed tone", r"friendly|conversational|casual|relaxed|warm|lifestyle", ("conversational", "warm", "friendly", "casual")))
NEUTRAL = "the settings and the provider's own words do not prefer another one"
WRITERS = frozenset({"tenant_admin", "publisher", "brand_editor", "platform_admin"})
TOP = 8


@dataclass(frozen=True)
class Ask:
    """What the piece needs. Everything is optional except the language."""

    content_format: str = ""
    category: str | None = None
    language: str = "en"
    audience: str | None = None
    seconds: int | None = None
    max_microcredits: int | None = None
    account_id: str | None = None
    automation_id: str | None = None
    presenter: bool | None = None       # None: the settings and the format decide
    test: bool | None = None            # a test of a workflow: not a use of anybody
    simulated: bool = True              # a simulated run needs no plan, right or account

    def form(self) -> tuple[str, int, bool]:
        return FORMS.get(self.content_format, ("landscape", 60, True))

    def view(self) -> dict[str, Any]:
        return {k: v for k in self.__dataclass_fields__ if (v := getattr(self, k)) not in (None, "")}


def _points(x: Mapping[str, Any], fits: tuple[tuple[str, str, tuple[str, ...]], ...], about: str) -> tuple[int, list[str]]:
    words = {str(w).replace("_", " ").lower() for k in ("styles", "clothing", "backgrounds") for w in x.get(k) or ()}
    n, why = 0, []
    for label, pattern, good in fits:
        hit = [w for w in good if w in words]
        if hit and re.search(pattern, about):
            n += min(6, 3 * len(hit))
            why.append(f"the provider calls it {', '.join(hit[:3])}, which fits {label}")
    return n, why


def _tie(tenant: str, brand: str | None, pid: str) -> str:
    return hashlib.sha256(f"{tenant}|{brand}|{pid}".encode()).hexdigest()


def results_so_far(conn: Connection, tenant: str, brand: str) -> dict[tuple[str, str], tuple[int, float]]:
    """(kind, id) -> (pieces, average seconds watched) of approved, really published pieces. Simulated figures never count."""
    out: dict[tuple[str, str], tuple[int, float]] = {}
    for kind, col in (("avatar", "avatar_id"), ("voice", "voice_id")):
        for r in conn.execute(text(f"""
            SELECT who, count(*), avg(secs) FROM (
              SELECT DISTINCT ON (j.platform_ref) s.{col} AS who, (y.metrics->>'average_view_duration_seconds')::float AS secs
              FROM studio_selections s
              JOIN brain_executions x ON x.execution_id::text = s.execution_id AND x.tenant_id = s.tenant_id
              JOIN approvals a ON a.tenant_id = s.tenant_id AND a.approval_id::text = x.result->'state'->>'approval_id'
                AND a.decision = 'GO' AND NOT a.synthetic
              JOIN publication_jobs j ON j.tenant_id = s.tenant_id AND j.approval_id = a.approval_id
                AND j.state = 'PUBLISHED' AND NOT j.synthetic
              JOIN youtube_analytics_snapshots y ON y.tenant_id = s.tenant_id AND y.level = 'video'
                AND y.video_id = j.platform_ref AND NOT y.synthetic
              WHERE s.tenant_id = :t AND s.brand_id = :b AND NOT s.simulated AND s.{col} IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM studio_selections n WHERE n.supersedes = s.selection_id)
                AND y.metrics->>'average_view_duration_seconds' IS NOT NULL
              ORDER BY j.platform_ref, y.period_end DESC, y.created_at DESC) q GROUP BY who"""), {"t": tenant, "b": brand}):
            out[(kind, r[0])] = (int(r[1]), float(r[2]))
    return out


@dataclass
class Studio:
    db: Any
    settings: Any

    @property
    def library(self) -> sl.Library:
        return sl.Library(self.db, self.settings)

    # -- what is known about the brand --
    def _about(self, t: str, b: str, ask: Ask) -> tuple[str, dict[tuple[str, str], tuple[int, float]]]:
        with self.db.scoped(t, b) as conn:
            r = conn.execute(text("SELECT b.settings, t.settings FROM brands b JOIN tenants t ON t.tenant_id=b.tenant_id WHERE"
                                  " b.brand_id=:b AND b.tenant_id=:t"), {"t": t, "b": b}).first()
            c = conn.execute(text("SELECT target_audience, content_categories FROM social_accounts WHERE account_id=:a AND"
                                  " tenant_id=:t AND brand_id=:b"), {"a": ask.account_id or "", "t": t, "b": b}).first()
            done = results_so_far(conn, t, b)
        own, client = (r[0] or {}, r[1] or {}) if r else ({}, {})
        parts = [ask.category, ask.audience, own.get("tone"), own.get("audience"), own.get("brand_voice") or
                 client.get("brand_voice"), client.get("industry"), *(own.get("content_pillars") or ()),
                 *((c[0], *(c[1] or ())) if c else ())]
        return " ".join(str(x) for x in parts if x).lower(), done

    def _people(self, p: Principal, st: sl.Standing, sel: pp.ProviderPipeline, language: str) -> list[dict[str, Any]]:
        """Everyone open to this client, with what the provider states; never the whole catalogue."""
        keys = {(x[0], x[1], x[2]) for x in st.offered}
        keys |= {("heygen", "avatar", i) for i, c in st.avatars.items() if st.brand_id in c.brands}
        keys |= {("elevenlabs", "voice", i) for i, c in st.voices.items() if st.brand_id in c.brands}
        if sel.avatar:
            keys.add(("heygen", "avatar", sel.avatar))
        if v := sel.voices.get(language):
            keys.add(("elevenlabs", "voice", v))
        with self.db.scoped(st.tenant_id, st.brand_id) as conn:
            claim(conn, st.tenant_id, st.brand_id, platform=is_platform_admin(p))
            rows = [dict(r) for r in conn.execute(text(
                "SELECT * FROM provider_people WHERE (provider_id || ':' || kind || ':' || person_id) = ANY(:k)"),
                {"k": [":".join(k) for k in keys]}).mappings()]
        have = {(r["provider_id"], r["kind"], r["person_id"]) for r in rows}
        return rows + [{"provider_id": a, "kind": k, "person_id": i, "name": "", "available": True, "facts": {}}
                       for a, k, i in sorted(keys - have)]  # a right without a catalogue entry: nothing else is known

    # -- the choice --
    def propose(self, p: Principal, *, tenant_id: str | None, brand_id: str | None, ask: Ask,
                steps: pp.PipelineOverride | None = None, request: pp.PipelineOverride | None = None) -> dict[str, Any]:
        """Candidates, choice and reasons for one piece. Reads only."""
        t, b = self.library.scope(p, tenant_id, brand_id)
        if b is None:
            raise ClientError(422, "BRAND_REQUIRED", "a presenter is chosen for a brand")
        shape, usual, speaks = ask.form()
        about = {"tenant_id": t, "db": self.db, "account_id": ask.account_id, "language": ask.language,
                 "content_type": ask.content_format or None, "seconds": ask.seconds or usual or None, "steps": steps,
                 "request": request}
        full, admin = pp.collect(b, ask.automation_id, **about)
        try:
            sel = pp.merge(full)
        except ValueError:
            sel, full = pp.merge(admin), admin
        origin = {k: v[-1][0] for k, v in pp.trace(full).items()}
        notes: list[str] = []
        if steps is not None:  # a step's choice that the Super Admin has not opened has no effect: say so
            wished = pp.trace([("steps", steps)])
            closed = [k for k in wished if not any(n.endswith(":steps") for n, _v in pp.trace(full).get(k, ()))]
            notes += [f"The workflow sets {k.replace('_', ' ')}, but this is not open to the client; the inherited value counts."
                      for k in closed]
        st = replace(sl.standing(self.db, p, t, b), all_open=True)
        words, results = self._about(t, b, ask)
        people = self._people(p, st, sel, ask.language)
        out: dict[str, Any] = {"mode": sel.mode, "simulated": ask.simulated, "passed_over": [], "candidates": {}}
        voice = avatar = None
        said: str | None = None
        # Nobody set who narrates: an ElevenLabs voice chosen here brings its provider with it, else OpenAI speaks as before.
        free = sel.narration == "openai" and "narration" not in origin
        wants_voice = speaks and (free or sel.narration in ("elevenlabs", "mock"))
        narrator = sel.narration
        wants_face = speaks and sel.presenter != "none" if ask.presenter is None else ask.presenter
        engines = {sel.presenter_engine} if sel.presenter_engine != "auto" else {"avatar_6", "avatar_3"}
        ctx = _Ctx(t, b, ask, shape, words, results, st, engines, out["passed_over"])
        first = "avatar" if sel.avatar and not sel.voices.get(ask.language) else "voice"
        for kind in (first, "voice" if first == "avatar" else "avatar"):
            if not (wants_voice if kind == "voice" else wants_face):
                notes.append("No voice is chosen here: " + ("this format is silent." if not speaks else _OWN_VOICE[sel.narration])
                             if kind == "voice" else "No presenter is needed: " + (
                                 "nobody appears in this format." if not speaks else "the settings or the workflow use none."))
                out[kind] = None
                continue
            named = sel.voices.get(ask.language) if kind == "voice" else sel.avatar
            where = _level(origin.get(f"voice_{ask.language}" if kind == "voice" else "avatar"))
            got = ctx.pick(kind, [x for x in people if x["kind"] == kind], sel.mode, named, where, said)
            out[kind], out["candidates"][kind] = got["choice"], got["candidates"]
            if got["choice"]:
                said = got["choice"]["gender"] or said
            if kind == "voice":
                voice = got["choice"]
            else:
                avatar = got["choice"]
        if voice and avatar and _alike(voice["gender"], avatar["gender"]) is False:
            notes.append("The providers label the voice and the presenter differently; nothing better matched the settings and what "
                         "is open to this client.")
        if voice and voice["provider_id"] == "elevenlabs":
            narrator = "elevenlabs"
        elif free and wants_voice and voice is None and not ask.simulated and not (
                sel.mode == "manual" and out["candidates"]["voice"]):
            wants_voice = False
            notes.append("No ElevenLabs voice can be used for real generation now, so OpenAI's voice narrates.")
        if ask.simulated:  # nobody open yet: the placeholder keeps the whole workflow usable
            for kind, need in (("voice", wants_voice), ("avatar", wants_face)):
                if need and out[kind] is None and not (sel.mode == "manual" and out["candidates"][kind]):
                    out[kind] = _placeholder(kind)
        ready = {"avatar": avatar, "voice": voice}
        missing = [k for k, need in (("voice", wants_voice), ("avatar", wants_face)) if need and out[k] is None]
        out["status"] = "PROPOSED" if missing else "CHOSEN"
        if missing:
            notes.append("Nobody is chosen yet for: " + ", ".join({"avatar": "presenter"}.get(k, k) for k in missing) + ". " + (
                "The selection is manual: a person picks one of the proposals." if sel.mode == "manual"
                else "Nothing open to this client can be used for real generation now."))
        out["engine"] = self._engine(ask, sel, avatar, usual) if wants_face else None
        model = self._model(t, b, ask, sel, usual) if speaks and narrator == "elevenlabs" else None
        how = vd.direction(self.db, t, b, ask.language, sel) if speaks else None
        if how:
            notes += how.notes(model.model_id if model else None, narrator)
        if model and model.model_id is None:
            notes.append("No speech model fits this piece now: " + "; ".join(
                f"{x['model_id']}: {x['reason']}" for x in model.passed_over) + ".")
        out |= {"direction": how.model_dump(mode="json") if how else None,
                "narration": narrator, "presenter": sel.presenter, "model": model.record() if model else None,
                "speech_model": model.model_id if model else sel.speech_model,
                "quality": sel.quality, "notes": notes, "ask": ask.view(), "tenant_id": t, "brand_id": b,
                "needed_for_real": list({(n["code"]): n for x in ready.values() if x for n in x["needed_for_real"]}.values()),
                "uses_simulated": ask.simulated}
        return out

    @staticmethod
    def _engine(ask: Ask, sel: pp.ProviderPipeline, avatar: Mapping[str, Any] | None, usual: int) -> dict[str, Any]:
        secs = ask.seconds or usual

        def ready(e: Any) -> str | None:
            return None if avatar is None or not avatar["engines"] or e.key in avatar["engines"] else \
                "the chosen presenter does not support it"

        return pr.choose(pr.Ask("presenter", ask.content_format, ask.language, None, left_microcredits=ask.max_microcredits),
                         sel, ready=ready, cost=lambda e: secs * PRICES[e.key]["upper"]).record()

    def _model(self, t: str, b: str, ask: Ask, sel: pp.ProviderPipeline, usual: int) -> sm.ModelChoice:
        """Which speech model speaks: the named one, or by language, length, quality, price and credits."""
        from brain_nexus.media import provider_accounts as pa
        from brain_nexus.media.studio_estimate import CHARACTERS_PER_SECOND, verified_rates
        from brain_nexus.media.voice_tasks import _config

        cfg = _config()
        with self.db.scoped(t, b) as conn:
            models = sm.catalogue(sm.stored(conn))
            have = None if ask.simulated else sc.balance(conn, pa.load())
        return sm.choose(sel.speech_model, language=ask.language, quality=sel.quality, models=models, simulated=ask.simulated,
                         characters=(ask.seconds or usual) * CHARACTERS_PER_SECOND, left_microcredits=ask.max_microcredits,
                         left_credits=have.left if have else None, paced=sel.pace != "normal", default=cfg.model_id if cfg else sm.DEFAULT,
                         priced=None if ask.simulated else {m for p, m in verified_rates(self.db, self.settings, t, b)
                                                            if p == "elevenlabs"})

    # -- kept with the run --
    def store(self, p: Principal, plan: Mapping[str, Any], *, execution_id: str | None = None, status: str | None = None,
              supersedes: str | None = None, based_on: str | None = None) -> dict[str, Any]:
        t, b, ask = plan["tenant_id"], plan["brand_id"], dict(plan["ask"])
        if based_on:
            ask["based_on"] = based_on
        sid = str(uuid.uuid4())
        a, v = plan.get("avatar") or {}, plan.get("voice") or {}
        with self.db.scoped(t, b) as conn:
            new = conn.execute(text(
                "INSERT INTO studio_selections (selection_id, tenant_id, brand_id, execution_id, automation_id, account_id, mode,"
                " status, simulated, avatar_provider, avatar_id, voice_provider, voice_id, presenter_engine, ask, result,"
                " supersedes, made_by, made_by_human) VALUES (CAST(:i AS uuid), :t, :b, :e, :au, :ac, :m, :s, :sim, :ap, :a, :vp,"
                " :v, :en, CAST(:ask AS jsonb), CAST(:res AS jsonb), CAST(:sup AS uuid), :w, :h) ON CONFLICT DO NOTHING"
                " RETURNING selection_id"),
                {"i": sid, "t": t, "b": b, "e": execution_id, "au": ask.get("automation_id"), "ac": ask.get("account_id"),
                 "m": plan["mode"], "s": status or plan["status"], "sim": bool(plan["simulated"]), "ap": a.get("provider_id"),
                 "a": a.get("person_id"), "vp": v.get("provider_id"), "v": v.get("person_id"),
                 "en": (plan.get("engine") or {}).get("engine"), "ask": sl.dumps(ask), "sup": supersedes,
                 "res": sl.dumps({k: x for k, x in plan.items() if k not in ("ask", "tenant_id", "brand_id")}),
                 "w": p.actor_id[:200], "h": bool(p.human)}).first()
            if new is None:  # somebody else was first
                if supersedes:
                    raise ClientError(409, "VERSION_CONFLICT", "this choice was replaced since you opened it")
                return self.of_run(t, b, str(execution_id)) or {}
            audit_both(conn, self.settings, p, t, "studio.selection_" + (status or plan["status"]).lower(), sid,
                       {"execution_id": execution_id, "avatar_id": a.get("person_id"), "voice_id": v.get("person_id"),
                        "mode": plan["mode"], "supersedes": supersedes}, brand=b)
        return self.get(t, b, sid)

    def get(self, t: str, b: str | None, selection_id: str) -> dict[str, Any]:
        with self.db.scoped(t, b) as conn:
            r = conn.execute(text("SELECT * FROM studio_selections WHERE selection_id=CAST(:i AS uuid) AND tenant_id=:t"),
                             {"i": uuid_or_422(selection_id, "selection_id"), "t": t}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "selection not found")
        return _view(r)

    def of_run(self, t: str, b: str, execution_id: str) -> dict[str, Any] | None:
        """The choice in force for a run: the first one or the last replacement."""
        with self.db.scoped(t, b) as conn:
            return selection_of(conn, t, b, execution_id)

    def history(self, p: Principal, *, tenant_id: str | None, brand_id: str | None, execution_id: str | None = None,
                limit: int = 50, offset: int = 0) -> dict[str, Any]:
        t, b = self.library.scope(p, tenant_id, brand_id)
        with self.db.scoped(t, b) as conn:
            rows = conn.execute(text(
                "SELECT *, count(*) OVER () AS total FROM studio_selections WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
                " brand_id=:b) AND (CAST(:e AS text) IS NULL OR execution_id=:e) ORDER BY created_at DESC LIMIT :n OFFSET :o"),
                {"t": t, "b": b, "e": execution_id, "n": limit, "o": offset}).mappings().all()
        return {"tenant_id": t, "brand_id": b, "total": rows[0]["total"] if rows else 0, "limit": limit, "offset": offset,
                "items": [_view(r) for r in rows]}

    def for_run(self, p: Principal, *, brand_id: str, execution_id: str, ask: Ask, steps: pp.PipelineOverride | None = None,
                selection_id: str | None = None) -> dict[str, Any]:
        """The choice of a run, made once. ``selection_id``: a choice a person prepared before starting it."""
        t = p.scope.tenant_id
        if (have := self.of_run(t, brand_id, execution_id)) is not None:
            return have
        plan = self.propose(p, tenant_id=None, brand_id=brand_id, ask=ask, steps=steps)
        if selection_id:
            old = self.get(t, brand_id, selection_id)
            if old["brand_id"] != brand_id:
                raise ClientError(404, "NOT_FOUND", "selection not found")
            keep = ("mode", "status", "avatar", "voice", "engine", "candidates", "passed_over", "notes", "needed_for_real",
                    "speech_model", "narration", "model", "direction")
            plan |= {k: old["result"].get(k, plan.get(k)) for k in keep}
            plan["status"] = "CHOSEN" if old["status"] == "OVERRIDDEN" else old["status"]
        return self.store(p, plan, execution_id=execution_id, based_on=selection_id)

    def override(self, p: Principal, selection_id: str, *, tenant_id: str | None, brand_id: str | None, reason: str,
                 avatar_id: str | None = None, voice_id: str | None = None, presenter_engine: str | None = None,
                 speech_model: str | None = None) -> dict[str, Any]:
        """A person replaces the choice. Not after something was ordered for the run, and not once the run has ended."""
        t, b = self.library.scope(p, tenant_id, brand_id)
        if not p.human or not p.roles & WRITERS:
            raise ClientError(403, "FORBIDDEN", "a person who may edit this brand's content changes the choice")
        old = self.get(t, b, selection_id)
        b = old["brand_id"]
        if (why := self._not_theirs(p, old)) is not None:  # Mission 46
            raise ClientError(403, "SCOPE_DENIED", why)
        if not (avatar_id or voice_id or presenter_engine or speech_model):
            raise ClientError(422, "VALIDATION_FAILED", "name another presenter, voice, speech model or engine")
        if old["execution_id"]:
            self._open(t, b, old["execution_id"])
        res, lang = dict(old["result"]), old["ask"].get("language", "en")
        st = sl.standing(self.db, p, t, b)
        for kind, pid in (("avatar", avatar_id), ("voice", voice_id)):
            if pid is None:
                continue
            prov = "mock" if pid in (vt.MOCK_AVATAR, vt.MOCK_VOICE) else "heygen" if kind == "avatar" else "elevenlabs"
            x = self.library.person(p, t, b, kind, prov, pid) if prov != "mock" else next(m for m in MOCK if m["kind"] == kind)
            j = sl.judge(st, x, language=lang if kind == "voice" else None)
            if not j["selectable"]:
                raise ClientError(403, "NOT_SELECTABLE", j["blocked_by"][0]["message"], {"blocked_by": j["blocked_by"]})
            res[kind] = _entry(x, j, 0, [f"chosen by a person: {reason}"])
            if prov == "elevenlabs":
                res["narration"] = "elevenlabs"
        if speech_model:
            self._may(p, t, b, "speech_model", speech_model, old["result"].get("speech_model"))
            with self.db.scoped(t, b) as conn:
                m = sm.choose(speech_model, language=lang, models=sm.catalogue(sm.stored(conn)))
            if speech_model == sm.AUTOMATIC or m.passed_over:
                raise ClientError(422, "VALIDATION_FAILED", m.passed_over[0]["reason"] if m.passed_over else
                                  "name one speech model")
            res |= {"speech_model": speech_model, "model": {"model_id": speech_model, "automatic": False, "passed_over": [],
                                                           "reasons": [f"chosen by a person: {reason}"]}}
        engine = presenter_engine or (res.get("engine") or {}).get("engine")
        face = res.get("avatar") or {}
        if presenter_engine:
            if presenter_engine not in pp.OPTIONS["presenter_engine"][1:]:
                raise ClientError(422, "VALIDATION_FAILED", "this engine does not exist")
            self._may(p, t, b, "presenter_engine", presenter_engine, old["presenter_engine"])
            res["engine"] = {"engine": engine, "provider_id": "heygen", "reasons": [f"chosen by a person: {reason}"],
                             "passed_over": []}
        if engine and face.get("engines") and engine not in face["engines"]:
            if presenter_engine:
                raise ClientError(422, "ENGINE_NOT_SUPPORTED", "this presenter does not support the engine",
                                  {"engines": face["engines"]})
            res["engine"] = {"engine": face["engines"][0], "provider_id": "heygen", "passed_over": [
                {"engine": engine, "reason": "the chosen presenter does not support it"}], "reasons": ["the presenter's engine"]}
        res["needed_for_real"] = list({n["code"]: n for k in ("avatar", "voice") for n in (res.get(k) or {}).get(
            "needed_for_real", ())}.values())
        return self.store(p, {**res, "mode": "manual", "simulated": old["simulated"], "status": "OVERRIDDEN",
                              "ask": {**old["ask"], "override_reason": reason}, "tenant_id": t, "brand_id": b},
                          execution_id=old["execution_id"], status="OVERRIDDEN", supersedes=selection_id)

    def _may(self, p: Principal, t: str, b: str, setting: str, value: str, now: str | None) -> None:
        """A client chooses only what the Super Admin opened."""
        if is_platform_admin(p) or value == now:
            return
        with self.db.scoped(t, b) as conn:
            sel = pp.resolve_safe(b, tenant_id=t, db=self.db)[0]
            may = sl_open(conn, t, pp.in_reach(sel.client_may, sel.avatar, sel.voices))
        if value not in may.get(setting, ()):
            raise ClientError(403, "OPTION_NOT_ALLOWED", "this option is not open to your organisation", {"settings": [setting]})

    def _not_theirs(self, p: Principal, old: Mapping[str, Any]) -> str | None:
        """A choice belongs to the property of its run; before there is one, to that of the person who made it."""
        if p.scope.property_id is None or (not old["execution_id"] and old["made_by"] == p.actor_id):
            return None
        with self.db.scoped(p.scope.tenant_id, old["brand_id"]) as conn:
            return why_not_property(p, conn.execute(text(
                "SELECT property_id FROM brain_executions WHERE CAST(execution_id AS text)=:e AND tenant_id=:t"),
                {"e": old["execution_id"], "t": p.scope.tenant_id}).scalar())

    def _open(self, t: str, b: str, execution_id: str) -> None:
        with self.db.scoped(t, b) as conn:
            st = conn.execute(text("SELECT status FROM brain_executions WHERE CAST(execution_id AS text)=:e AND tenant_id=:t"),
                              {"e": execution_id, "t": t}).scalar()
            sent = conn.execute(text("SELECT 1 FROM provider_request_links WHERE tenant_id=:t AND brand_id=:b AND"
                                     " execution_id=:e LIMIT 1"), {"t": t, "b": b, "e": execution_id}).first()
        if sent:
            raise ClientError(409, "ALREADY_ORDERED", "media were already ordered for this run; start a new one")
        if st not in (None, "PLANNED", "RUNNING", "RECEIVED"):
            raise ClientError(409, "RUN_FINISHED", f"the run is {str(st).lower()}; start a new one")


def selection_of(conn: Connection, t: str, b: str, execution_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT * FROM studio_selections s WHERE tenant_id=:t AND brand_id=:b AND execution_id=:e AND NOT EXISTS (SELECT 1"
        " FROM studio_selections n WHERE n.supersedes=s.selection_id) ORDER BY created_at DESC LIMIT 1"),
        {"t": t, "b": b, "e": execution_id}).mappings().first()
    return _view(r) if r else None


def sl_open(conn: Connection, t: str, may: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    from brain_nexus.media.provider_selection import open_options

    return open_options(conn, t, may)


def _level(layer: str | None) -> str:
    from brain_nexus.media.studio_preferences import _where

    return _where(layer)[0] if layer else "platform"


def _entry(x: Mapping[str, Any], j: Mapping[str, Any], points: int, why: list[str]) -> dict[str, Any]:
    return {"provider_id": x["provider_id"], "person_id": x["person_id"], "name": x.get("name") or x["person_id"],
            "gender": x.get("gender"), "engines": sl.engines(x), "points": points, "reasons": why,
            "warning": end.note if (end := sl.voice_end(x)) else None,
            "rights": j["rights"]["status"], "needed_for_real": list(j["needed_for_real"])}


_OWN_VOICE = {"none": "narration is switched off.",
              "openai": "the settings say that OpenAI narrates, with its own voice.",
              "heygen": "the settings say that HeyGen narrates, with the voice recorded with the right to the presenter."}
_SAME_LABEL = {"woman": "female", "man": "male"}  # HeyGen's words beside ElevenLabs'


def _alike(a: str | None, b: str | None) -> bool | None:
    """Do two providers' own gender labels say the same? ``None``: one of them says nothing."""
    return None if not a or not b else _SAME_LABEL.get(a, a) == _SAME_LABEL.get(b, b)


def _placeholder(kind: str) -> dict[str, Any]:
    x = next(m for m in MOCK if m["kind"] == kind)
    return {"provider_id": "mock", "person_id": x["person_id"], "name": x["name"], "gender": None, "engines": [], "points": 0,
            "reasons": ["nobody is open to this client yet, so the simulated one stands in"], "rights": "NOT_NEEDED",
            "needed_for_real": [sl.needs("SIMULATED_ONLY")]}


def _view(r: Mapping[str, Any]) -> dict[str, Any]:
    out = row(r)
    keep = ("selection_id", "tenant_id", "brand_id", "execution_id", "automation_id", "account_id", "mode", "status", "simulated",
            "avatar_provider", "avatar_id", "voice_provider", "voice_id", "presenter_engine", "supersedes", "made_by",
            "made_by_human", "created_at")
    return {**{k: out.get(k) for k in keep}, **{k: json.loads(v) if isinstance(v := r[k], str) else dict(v)
                                                for k in ("ask", "result")}}


@dataclass
class _Ctx:
    tenant: str
    brand: str
    ask: Ask
    shape: str
    words: str
    results: Mapping[tuple[str, str], tuple[int, float]]
    st: sl.Standing
    engines: set[str]
    passed_over: list[dict[str, Any]]

    def _score(self, kind: str, x: Mapping[str, Any], named: str | None, where: str, said: str | None) -> tuple[int, list[str]]:
        n, why = 0, []
        if x["person_id"] == named:
            n, why = 30, [f"named in the {where} settings"]
        fit, reasons = _points(x, FITS if kind == "avatar" else VOICE_FITS, self.words)
        n, why = n + fit, why + reasons
        if kind == "avatar":
            if x.get("orientation") and x["orientation"] == self.shape:
                n, why = n + 6, [*why, f"made for {self.shape} pictures"]
            if self.engines & set(sl.engines(x)):
                n += 4
        elif self.ask.language in (x.get("languages") or ()):
            n, why = n + 6, [*why, f"the provider lists it for {self.ask.language}"]
        if (same := _alike(said, x.get("gender"))) is not None:
            n += 8 if same else -8
            if same:
                why.append(f"voice and presenter carry the same label of their providers ({x['gender']})")
        if (x["provider_id"], kind, x["person_id"]) in self.st.favourites:
            n, why = n + 3, [*why, "a favourite of this client"]
        if got := self.results.get((kind, x["person_id"])):
            best = max(s for (k, _i), (_c, s) in self.results.items() if k == kind) or 1.0
            n, why = n + round(10 * got[1] / best), [*why, f"{got[0]} approved published piece(s) with it were watched "
                                                           f"{got[1]:.0f} seconds on average"]
        return n, why or [NEUTRAL]

    def pick(self, kind: str, people: list[dict[str, Any]], mode: str, named: str | None, where: str, said: str | None
             ) -> dict[str, Any]:
        ranked, out = [], []
        for x in people:
            j = sl.judge(self.st, x, language=self.ask.language if kind == "voice" else None)
            no = "; ".join(b["message"] for b in j["blocked_by"])
            if not no and kind == "voice" and x.get("languages") and self.ask.language not in x["languages"] \
                    and x["person_id"] != named:
                no = f"The provider does not list it for {self.ask.language}."
            if not no and kind == "avatar" and sl.engines(x) and not self.engines & set(sl.engines(x)):
                no = "It does not support the engine in the settings."
            if not no and not self.ask.simulated and j["needed_for_real"]:
                no = "Needed for real generation: " + " ".join(q["message"] for q in j["needed_for_real"])
            n, why = self._score(kind, x, named, where, said)
            e = _entry(x, j, n, why)
            if no:
                out.append({"kind": kind, "provider_id": x["provider_id"], "person_id": x["person_id"], "name": e["name"],
                            "reason": no})
            ranked.append((bool(no), -n, _tie(self.tenant, self.brand, x["person_id"]), e))
        ranked.sort(key=lambda r: r[:3])
        fine = [e for bad, _n, _t, e in ranked if not bad]
        self.passed_over += out[:30]
        if mode == "manual":
            choice = next((e for e in fine if e["person_id"] == named), None) if named else None
        else:
            choice = fine[0] if fine else None
            if choice and choice["warning"]:  # a voice that is going to end is only taken when no lasting one fits
                lasting = {x["person_id"] for x in people if x["provider_id"] != "mock" and self.ask.language in (
                    x.get("languages") or ())}
                choice = next((e for e in fine if not e["warning"] and e["person_id"] in lasting), choice)
        return {"choice": choice, "candidates": (fine or [e for *_x, e in ranked])[:TOP]}


# ---- for the order ---------------------------------------------------------------------------------------------------
def choices_for(db: Any, settings: Any, tenant: str, brand: str, execution_id: str) -> dict[str, Any] | None:
    """What the run's choice says about the order: avatar, voice per language and engine; only providers' own ids."""
    s = Studio(db, settings).of_run(tenant, brand, execution_id)
    if s is None:
        return None
    lang = str(s["ask"].get("language") or "en")
    return {"status": s["status"], "avatar_id": s["avatar_id"] if s["avatar_provider"] == "heygen" else None,
            "voices": {lang: s["voice_id"]} if s["voice_provider"] == "elevenlabs" else {},
            "engine": s["presenter_engine"], "selection_id": s["selection_id"], "narration": s["result"].get("narration"),
            "speech_model": s["result"].get("speech_model") if s["result"].get("narration") == "elevenlabs" else None,
            "direction": vd.of_record(s["result"].get("direction"))}


def narrated(sel: pp.ProviderPipeline, narration: str | None) -> pp.ProviderPipeline:
    """The settings with the narrator the run's choice brought along."""
    return sel.model_copy(update={"narration": "elevenlabs"}) if narration == "elevenlabs" and sel.narration == "openai" else sel


__all__ = ["Ask", "FORMS", "Studio", "choices_for", "narrated", "results_so_far", "selection_of"]
