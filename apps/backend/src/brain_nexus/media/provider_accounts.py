"""What the provider accounts themselves say: plan, voices and prices (Mission 44, operator OP-11, beyond RC4).

Read by a person (``./dev.sh activate-benchmark --read-accounts``: free reads, ``human_guard``) into the git-ignored
``.local/provider_accounts.json``, and once a day by the generation worker of a server that two people opened
(``account_reading``). Every other program reads that file and never the accounts. It keeps no key, account id, name
or e-mail address. The avatar list goes to ``presenter_catalog``'s own file.

Usage rights (public terms, read 2026-12-25):

* ElevenLabs terms 1(c): commercial use needs a paid plan. A Voice Library voice can be withdrawn; what was made before
  the end of its notice period stays usable. Use policy 11: no personalised financial advice without a qualified
  professional and an AI disclosure.
* HeyGen: stock avatars are cleared for commercial use on eligible paid plans, free-plan output is not commercial; terms
  section 2: say that the output was made with AI. HeyGen's help page of 2026-12-07 says that pay-as-you-go API output may
  be used commercially; the terms do not name the API balance, so the owner confirms it (docs/approvals/M44_RIGHTS_EVIDENCE.md).

``problems`` is asked before anything is paid. A plan that is free, unknown or read too long ago refuses real speech and
presenter requests, because the pieces are commercial.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.adapters.elevenlabs_adapter import Plan, model_check
from brain_nexus.connectors.provider_types import ErrorKind, ProviderError
from brain_nexus.media import voice_ends as ve

ENV = "BN_PROVIDER_ACCOUNTS"
MAX_AGE = timedelta(days=7)
UNPAID = frozenset({"free", "trial"})
NO_PICTURES = frozenset({"free", "trial", "starter", "creator"})  # ElevenLabs makes pictures and clips from the Pro plan on
NOT_IN_FORCE = frozenset({"free", "free_disabled", "trialing", "incomplete", "past_due"})
_ID = r"^[A-Za-z0-9_-]{1,128}$"


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class VoiceFacts(_M):
    voice_id: str = Field(pattern=_ID)
    name: str = Field(default="", max_length=200)
    category: str | None = None
    shared: bool = False
    notice_days: int | None = None
    ends_at_unix: int | None = None
    tiers: tuple[str, ...] = ()
    preview_url: str | None = None
    rate: float | None = Field(default=None, gt=0)    # factor on the usual price of speech, as the account named it


class SpeechAccount(_M):
    plan: str | None = None
    status: str | None = None
    voices: dict[str, VoiceFacts] = Field(default_factory=dict)  # language -> the configured voice
    credits_used: int | None = None      # as the account counted them at ``read_at``
    credits_allowed: int | None = None
    credits_reset_unix: int | None = None


class VideoAccount(_M):
    billing: str | None = None        # wallet | subscription | usage_based
    plan: str | None = None
    balance: float | None = None
    currency: str | None = None


class Estimate(_M):
    engine: str
    seconds: int
    usd: float
    same_call: bool                   # False: HeyGen prices another call for the same model


class Failure(_M):
    """Why one free read gave nothing: never the provider's own text, only its code."""

    part: str = Field(max_length=80)
    code: str = Field(pattern=r"^[A-Z_]{3,60}$")
    meaning: str = Field(max_length=600)
    http_status: int | None = None
    provider_code: str | None = Field(default=None, max_length=80)
    voice_id: str | None = Field(default=None, pattern=_ID)


class AskedVoice(_M):
    voice_id: str = Field(pattern=_ID)
    source: str = Field(default="", max_length=300)   # where this id was configured
    result: str = Field(max_length=60)                # FOUND, or the code of the failure


class ModelFacts(_M):
    model_id: str = Field(pattern=_ID)
    source: str = Field(default="", max_length=300)
    problems: tuple[str, ...] = ()                    # empty: listed, does text to speech, lists English and Hindi


class ModelRow(_M):
    """One speech model as the account lists it (the field names of ``elevenlabs_adapter.ModelInfo``)."""

    model_id: str = Field(pattern=_ID)
    can_do_text_to_speech: bool
    languages: tuple[str, ...] = ()
    maximum_text_length_per_request: int | None = None
    character_cost_multiplier: float | None = None
    name: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1000)
    needs_access: bool = False


class AccountFacts(_M):
    schema_: str = Field(default="bn.provider_accounts.v1", alias="schema", pattern=r"^bn\.provider_accounts\.v1$")
    read_at: datetime
    elevenlabs: SpeechAccount | None = None
    heygen: VideoAccount | None = None
    estimates: tuple[Estimate, ...] = ()
    not_read: dict[str, str] = Field(default_factory=dict)  # part -> why
    failures: tuple[Failure, ...] = ()                      # the same with its codes
    asked: dict[str, AskedVoice] = Field(default_factory=dict)  # language -> the voice id that was asked for
    model: ModelFacts | None = None
    models: tuple[ModelRow, ...] = ()                       # the account's own list of speech models
    account_voices: int | None = None                       # voices compared, only counted after voice_not_found
    not_estimable: tuple[str, ...] = ()                     # engines HeyGen cannot price in advance for this account


def path_of(environ: Mapping[str, str] | None = None) -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    raw = (os.environ if environ is None else environ).get(ENV)
    return Path(raw) if raw else REPO_ROOT / ".local" / "provider_accounts.json"


def load(path: Path | None = None) -> AccountFacts | None:
    """``None`` when nobody read the accounts yet or the file is damaged: nothing is assumed."""
    p = path or path_of()
    try:
        return AccountFacts.model_validate_json(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(facts: AccountFacts, path: Path | None = None) -> None:
    p = path or path_of()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".accounts-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(facts.model_dump(mode="json", by_alias=True), indent=2) + "\n")
    os.replace(tmp, p)


# ---- reading (a person runs it) --------------------------------------------------------------------------------------
_MEANING = {
    "VOICE_NOT_FOUND": "the provider knows no voice with this ID for the account this key belongs to",
    "VOICE_ACCESS_DENIED": "this voice exists, but this account may not use it",
    "KEY_LACKS_PERMISSION": "the key is valid but has no permission for this read; allow it in the settings of the key",
    "KEY_REJECTED": "the provider does not accept the key: it is wrong, disabled or deleted",
    "PLAN_DOES_NOT_ALLOW": "the plan of this account does not include this",
    "RATE_LIMITED": "too many requests at this moment; nothing is wrong with the settings, try again later",
}
_CODES = {"voice_not_found": "VOICE_NOT_FOUND", "voice_access_denied": "VOICE_ACCESS_DENIED",
          "insufficient_permissions": "KEY_LACKS_PERMISSION", "missing_permissions": "KEY_LACKS_PERMISSION",
          "invalid_api_key": "KEY_REJECTED", "missing_api_key": "KEY_REJECTED", "unauthorized": "KEY_REJECTED",
          "subscription_required": "PLAN_DOES_NOT_ALLOW"}


def explain(part: str, e: ProviderError, *, voice_id: str | None = None) -> Failure:
    """The provider's own code first; the HTTP status only decides when it sent none that is known here."""
    code = _CODES.get(e.provider_code or "") or ("RATE_LIMITED" if e.kind is ErrorKind.RATE_LIMITED else
                                                 "KEY_REJECTED" if e.http_status == 401 else e.kind.value.upper())
    return Failure(part=part, code=code, meaning=_MEANING.get(code) or e.message[:300], http_status=e.http_status,
                   provider_code=e.provider_code, voice_id=voice_id)


def line(f: Failure) -> str:
    """One line that names everything a person needs."""
    said = [x for x in (f"voice ID {f.voice_id}" if f.voice_id else "", f"HTTP {f.http_status}" if f.http_status else "",
                        f"provider code {f.provider_code}" if f.provider_code else "") if x]
    return f"{f.code}" + (f" ({', '.join(said)})" if said else "") + f": {f.meaning}"


def _search(speech: Any, failure: Failure, listed: dict[str, Any]) -> Failure:
    """After ``voice_not_found``: is the id among the account's own voices? The list is read once."""
    if not listed:
        try:
            listed["ids"], listed["all"] = speech.account_voices()
        except ProviderError as e:
            listed["ids"], listed["error"] = None, explain("elevenlabs voice list", e)
    ids = listed["ids"]
    if ids is None:
        more = f". The list of the account's voices could not be read ({line(listed['error'])})"
    elif failure.voice_id in ids:
        more = (". The account's voice list does contain this ID, so the settings are not the cause: read again, and ask "
                "ElevenLabs if it stays")
    else:
        more = ((f". This ID is not among the {len(ids)} voices of the account this key belongs to" if listed["all"] else
                 f". This ID is not among the first {len(ids)} voices of the account; the list goes on")
                + ". Check that the ID was saved in the settings file and that the key is from the same account. A voice from "
                  "the Voice Library may still have to be added to My Voices; ElevenLabs offers no search by ID, so this "
                  "was not checked")
    return failure.model_copy(update={"meaning": (failure.meaning + more)[:600]})


def read(speech: Any, video: Any, *, voices: Mapping[str, str], clips: Sequence[tuple[str, int, str]] = (),
         reference_image: str | None = None, now: datetime | None = None, sources: Mapping[str, str] | None = None,
         model_id: str | None = None) -> AccountFacts:
    """Free reads with the two clients. A part that fails is named in ``not_read``; the others are kept.
    ``clips``: (engine, seconds, frame) of the planned HeyGen requests, priced as far as HeyGen prices them.
    ``sources``: where each voice ("en", "hi") and the "model" was configured, kept with the result."""
    out: dict[str, Any] = {"read_at": now or datetime.now(timezone.utc)}
    failures: dict[str, Failure] = {}
    src = dict(sources or {})

    def part(name: str, fn: Any, voice_id: str | None = None) -> Any:
        try:
            return fn()
        except ProviderError as e:
            failures[name] = explain(name, e, voice_id=voice_id)
            return None

    plan = part("elevenlabs plan", speech.subscription)
    got, asked, listed = {}, {}, {}
    for lang, vid in voices.items():
        v = part(name := f"elevenlabs voice {lang}", lambda vid=vid: speech.get_voice(vid), vid)
        if name in failures and failures[name].code == "VOICE_NOT_FOUND":
            failures[name] = _search(speech, failures[name], listed)
        asked[lang] = AskedVoice(voice_id=vid, source=src.get(lang, ""),
                                 result=failures[name].code if name in failures else "FOUND")
        if v is not None:
            got[lang] = VoiceFacts(voice_id=v.voice_id, name=v.name, category=v.category, shared=v.shared,
                                   notice_days=v.notice_days, ends_at_unix=v.ends_at_unix, tiers=v.tiers,
                                   preview_url=v.preview_url, rate=getattr(v, "rate", None))
    out["asked"] = asked
    if listed.get("ids") is not None:
        out["account_voices"] = len(listed["ids"])
    if model_id and (models := part("elevenlabs models", speech.list_models)) is not None:
        out["model"] = ModelFacts(model_id=model_id, source=src.get("model", ""), problems=tuple(
            model_check(models, model_id=model_id, languages=["en", "hi"])))
        out["models"] = tuple(ModelRow(**{f: getattr(m, f) for f in ModelRow.model_fields}) for m in models)
    if plan is not None or got:
        p = plan or Plan(None, None)
        out["elevenlabs"] = SpeechAccount(plan=p.plan, status=p.status, voices=got, credits_used=p.used,
                                          credits_allowed=p.allowed, credits_reset_unix=p.resets_at_unix)
    if (w := part("heygen balance", video.wallet)) is not None:
        out["heygen"] = VideoAccount(billing=w.billing_type, plan=w.plan, balance=w.remaining_balance, currency=w.currency)
    estimates, unpriced = [], []
    for engine, seconds, frame in sorted(set(clips)):
        call = _estimate_call(engine, seconds, frame, reference_image)
        if call is None:
            continue
        if engine in unpriced:
            continue
        r = part(name := f"heygen price {engine}", lambda call=call: video.price_estimate(*call))
        if r is None:
            # documented: the request is valid, but this account's charge cannot be priced in advance. No failure of ours.
            if failures[name].provider_code == "not_estimable":
                del failures[name]
                unpriced.append(engine)
            continue
        if r[1] == "plan_credit":
            failures[name] = Failure(part=name, code="NOT_IN_DOLLARS", meaning="answered in web plan credits, not in dollars")
            continue
        estimates.append(Estimate(engine=engine, seconds=seconds, usd=r[0], same_call=engine == "video_1"))
    return AccountFacts(**out, estimates=tuple(estimates), not_estimable=tuple(unpriced), failures=tuple(failures.values()),
                        not_read={k: line(f)[:700] for k, f in failures.items()})


def _estimate_call(engine: str, seconds: int, frame: str, image: str | None) -> tuple[Any, ...] | None:
    """The documented request HeyGen can price. ``POST /v3/videos`` (our avatar call), Avatar 3 and HyperFrames cannot be
    priced; for Avatar 6 the model API's call for the same model, resolution and service tier is asked instead."""
    if engine == "video_1":
        return ("POST /v3/models/videos", {
            "model": "heygen-video-1", "mode": "text_to_video", "prompt": "A quiet desk near a window.",
            "prompt_enhancement": "quality", "resolution": "768p", "duration": seconds, "aspect_ratio": frame})
    if engine == "avatar_6" and image:
        return ("POST /v3/models/avatars", {
            "model": "heygen-avatar-6", "reference_images": [{"type": "url", "url": image}],
            "audio": {"type": "url", "url": "https://example.com/speech.wav"}, "resolution": "1080p",
            "service_tier": "default"}, seconds)
    return None


# ---- what follows from it --------------------------------------------------------------------------------------------
def per_second(facts: AccountFacts | None, engine: str) -> tuple[float, bool] | None:
    """(USD for the dearest second HeyGen calculated, whether two lengths showed that single seconds are billed)."""
    rows = [e for e in (facts.estimates if facts else ()) if e.engine == engine and e.usd > 0]
    if not rows:
        return None
    rates = [e.usd / e.seconds for e in rows]
    return max(rates), len(rows) > 1 and max(rates) - min(rates) <= 0.002 * max(rates)


def end_of(v: VoiceFacts, facts: AccountFacts | None) -> ve.End | None:
    """When this voice stops, as far as the account or an announcement says."""
    return ve.end_of("elevenlabs", v.category, v.ends_at_unix, seen_at=facts.read_at if facts else None)


def warnings(facts: AccountFacts | None, voice_ids: Sequence[str]) -> list[str]:
    """Voices of a plan that are going to end: said before anybody pays, no reason to refuse yet."""
    rows = {v.voice_id: v for v in (facts.elevenlabs.voices.values() if facts and facts.elevenlabs else ())}
    return [f"{rows[x].name or x}: {end.note}" for x in dict.fromkeys(voice_ids) if x in rows and (end := end_of(rows[x], facts))]


def too_small_for_pictures(facts: AccountFacts | None) -> tuple[str, str, str] | None:
    """Pictures and clips of ElevenLabs need a higher plan than speech; a plan nobody read is named by ``problems``."""
    plan = facts.elevenlabs.plan if facts and facts.elevenlabs else None
    return ("PLAN_WITHOUT_PICTURES", "elevenlabs", f"pictures and clips by ElevenLabs need its Pro plan or a higher one; this account is on {plan!r}"
            ) if plan in NO_PICTURES else None


def problems(facts: AccountFacts | None, providers: Sequence[str], *, voice_ids: Sequence[str] = (),
             now: datetime | None = None) -> list[tuple[str, str, str]]:
    """(code, provider, plain reason) for speech and presenter requests of commercial pieces. Empty: nothing against it."""
    now = now or datetime.now(timezone.utc)
    want = [p for p in ("elevenlabs", "heygen") if p in providers]
    if not want:
        return []
    if facts is None:
        return [("ACCOUNT_NOT_READ", p, "the account has not been read yet (a server does it by itself, on a computer: ./dev.sh activate-benchmark "
                 "--read-accounts), so "
                 "the plan and the right to commercial use are not known") for p in want]
    if not now - MAX_AGE <= facts.read_at <= now + timedelta(minutes=5):
        return [("ACCOUNT_READ_TOO_OLD", p, "the account was read more than 7 days ago; read it again") for p in want]
    out: list[tuple[str, str, str]] = []
    if "elevenlabs" in want:
        a = facts.elevenlabs
        if a is None or not a.plan:
            out.append(("PLAN_NOT_KNOWN", "elevenlabs", "the account did not name its plan"))
        elif a.plan in UNPAID or a.status in NOT_IN_FORCE:
            out.append(("PAID_PLAN_REQUIRED", "elevenlabs", "commercial use needs a paid ElevenLabs plan in good standing; "
                        f"this account is on {a.plan!r} ({a.status or 'status not named'})"))
        known = {v.voice_id: v for v in (a.voices.values() if a else ())}
        for vid in dict.fromkeys(voice_ids):
            v = known.get(vid)
            why = next((x for x in facts.failures if x.voice_id == vid), None)
            if why is not None:
                out.append((why.code, "elevenlabs", f"voice ID {vid}: {why.meaning}"))
            elif v is None:
                out.append(("VOICE_NOT_READ", "elevenlabs", f"the voice ID {vid} was not asked for when the account was last "
                            "read, so nothing is known about it; read the account again"))
            elif v.ends_at_unix is not None and v.ends_at_unix <= now.timestamp():
                out.append(("VOICE_WITHDRAWN", "elevenlabs", f"the voice {v.name or vid!r} was withdrawn by its owner"))
            elif ve.over(end := end_of(v, facts), now):
                out.append(("VOICE_ENDED", "elevenlabs", f"{v.name or vid!r}: {end.note} That day has passed; read the account "
                            "again to see whether the voice still exists, or choose another one"))
        if voice_ids and facts.model is not None and facts.model.problems:
            out.append(("SPEECH_MODEL_NOT_READY", "elevenlabs", "; ".join(facts.model.problems)))
    if "heygen" in want:
        h = facts.heygen
        if h is None or not (h.billing or h.plan):
            out.append(("PLAN_NOT_KNOWN", "heygen", "the account did not name its plan"))
        elif h.plan in UNPAID:
            out.append(("PAID_PLAN_REQUIRED", "heygen", "output of the free HeyGen plan is not for commercial use"))
        elif h.billing == "wallet" and h.balance is not None and h.balance <= 0:
            out.append(("PAID_PLAN_REQUIRED", "heygen", "the HeyGen account holds no bought credit"))
    return out


_AI = re.compile(r"\bAI\b|artificial intelligence|एआई|कृत्रिम", re.IGNORECASE)


def names_ai(text: str) -> bool:
    """Whether a disclosure says that the piece was made with AI."""
    return bool(_AI.search(text or ""))


__all__ = ["AccountFacts", "AskedVoice", "Estimate", "Failure", "ModelFacts", "SpeechAccount", "VideoAccount",
           "VoiceFacts", "end_of", "explain", "line", "load", "names_ai", "path_of",
           "per_second", "problems", "read", "save", "warnings"]
