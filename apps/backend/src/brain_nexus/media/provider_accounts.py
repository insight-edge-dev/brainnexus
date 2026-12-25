"""What the provider accounts themselves say: plan, voices and prices (Mission 44, operator OP-11, beyond RC4).

Read ONLY by a person (``./dev.sh activate-benchmark --read-accounts``: free reads, ``human_guard``) into the git-ignored
``.local/provider_accounts.json``. The backend reads that file and never the accounts. It keeps no key, account id, name
or e-mail address. The avatar list goes to ``presenter_catalog``'s own file.

Usage rights (public terms, read 2026-12-25):

* ElevenLabs terms 1(c): commercial use needs a paid plan. A Voice Library voice can be withdrawn; what was made before
  the end of its notice period stays usable. Use policy 11: no personalised financial advice without a qualified
  professional and an AI disclosure.
* HeyGen: stock avatars are cleared for commercial use on eligible paid plans, free-plan output is not commercial; terms
  section 2: say that the output was made with AI. Whether bought API credit counts as a paid plan is not stated: the
  owner confirms it.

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

from brain_nexus.connectors.provider_types import ProviderError

ENV = "BN_PROVIDER_ACCOUNTS"
MAX_AGE = timedelta(days=7)
UNPAID = frozenset({"free", "trial"})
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


class SpeechAccount(_M):
    plan: str | None = None
    status: str | None = None
    voices: dict[str, VoiceFacts] = Field(default_factory=dict)  # language -> the configured voice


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


class AccountFacts(_M):
    schema_: str = Field(default="bn.provider_accounts.v1", alias="schema", pattern=r"^bn\.provider_accounts\.v1$")
    read_at: datetime
    elevenlabs: SpeechAccount | None = None
    heygen: VideoAccount | None = None
    estimates: tuple[Estimate, ...] = ()
    not_read: dict[str, str] = Field(default_factory=dict)  # part -> why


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
def read(speech: Any, video: Any, *, voices: Mapping[str, str], clips: Sequence[tuple[str, int, str]] = (),
         reference_image: str | None = None, now: datetime | None = None) -> AccountFacts:
    """Free reads with the two clients. A part that fails is named in ``not_read``; the others are kept.
    ``clips``: (engine, seconds, frame) of the planned HeyGen requests, priced as far as HeyGen prices them."""
    out: dict[str, Any] = {"read_at": now or datetime.now(timezone.utc)}
    failed: dict[str, str] = {}

    def part(name: str, fn: Any) -> Any:
        try:
            return fn()
        except ProviderError as e:
            failed[name] = f"{e.kind.value}: {e.message}"[:200]
            return None

    plan = part("elevenlabs plan", speech.subscription)
    got = {}
    for lang, vid in voices.items():
        if (v := part(f"elevenlabs voice {lang}", lambda vid=vid: speech.get_voice(vid))) is not None:
            got[lang] = VoiceFacts(voice_id=v.voice_id, name=v.name, category=v.category, shared=v.shared,
                                   notice_days=v.notice_days, ends_at_unix=v.ends_at_unix, tiers=v.tiers,
                                   preview_url=v.preview_url)
    if plan is not None or got:
        out["elevenlabs"] = SpeechAccount(plan=(plan or (None, None))[0], status=(plan or (None, None))[1], voices=got)
    if (w := part("heygen balance", video.wallet)) is not None:
        out["heygen"] = VideoAccount(billing=w.billing_type, plan=w.plan, balance=w.remaining_balance, currency=w.currency)
    estimates = []
    for engine, seconds, frame in sorted(set(clips)):
        call = _estimate_call(engine, seconds, frame, reference_image)
        if call is None:
            continue
        r = part(f"heygen price {engine}", lambda call=call: video.price_estimate(*call))
        if r is None:
            continue
        if r[1] == "plan_credit":
            failed[f"heygen price {engine}"] = "answered in web plan credits, not in dollars"
            continue
        estimates.append(Estimate(engine=engine, seconds=seconds, usd=r[0], same_call=engine == "video_1"))
    return AccountFacts(**out, estimates=tuple(estimates), not_read=failed)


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


def problems(facts: AccountFacts | None, providers: Sequence[str], *, voice_ids: Sequence[str] = (),
             now: datetime | None = None) -> list[tuple[str, str, str]]:
    """(code, provider, plain reason) for speech and presenter requests of commercial pieces. Empty: nothing against it."""
    now = now or datetime.now(timezone.utc)
    want = [p for p in ("elevenlabs", "heygen") if p in providers]
    if not want:
        return []
    if facts is None:
        return [("ACCOUNT_NOT_READ", p, "nobody has read the account yet (./dev.sh activate-benchmark --read-accounts), so "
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
            if v is None:
                out.append(("VOICE_NOT_READ", "elevenlabs", "this voice was not found in the account when it was read"))
            elif v.ends_at_unix is not None and v.ends_at_unix <= now.timestamp():
                out.append(("VOICE_WITHDRAWN", "elevenlabs", f"the voice {v.name or vid!r} was withdrawn by its owner"))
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


__all__ = ["AccountFacts", "Estimate", "SpeechAccount", "VideoAccount", "VoiceFacts", "load", "names_ai", "path_of",
           "per_second", "problems", "read", "save"]
