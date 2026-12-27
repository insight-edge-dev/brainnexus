"""Which provider and engine makes one part of a piece (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00). Pure.

Plain rules, no model decides anything here. The Super Admin's selection (with the client's own choice inside what is
allowed) comes first: a named engine is used or the part is held with the reason; another paid engine is never put in its
place. Only ``auto`` lets the rules choose, in this order: what the format and language need, the wanted quality, then
what is ready and still fits the budget. The answer carries every reason and every option that was passed over, and is
stored with the request (``provider_request_links.route``). Choosing authorizes nothing: the gateway still decides.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Engine:
    key: str
    role: str
    provider_id: str           # "local": our own engine, no request
    purpose: str | None        # routing purpose of the request (``model_routing.CLIP_PURPOSES``)
    languages: tuple[str, ...] | None = None   # None: no words are spoken or drawn by it
    seconds: tuple[int, int] = (1, 300)
    label: str = ""


ENGINES: tuple[Engine, ...] = (
    Engine("openai_text", "script", "openai", "script_writing", ("en", "hi"), label="OpenAI script"),
    Engine("own_script", "script", "local", None, ("en", "hi"), label="our own script rules"),
    Engine("openai_image", "artwork", "openai", None, label="OpenAI picture"),
    Engine("elevenlabs_image", "artwork", "elevenlabs", None, label="ElevenLabs picture"),
    Engine("elevenlabs", "narration", "elevenlabs", None, ("en", "hi"), label="ElevenLabs voice"),
    Engine("heygen", "narration", "heygen", None, ("en", "hi"), label="HeyGen voice"),
    Engine("avatar_6", "presenter", "heygen", "presenter_premium", ("en", "hi"), label="Avatar 6"),
    Engine("avatar_3", "presenter", "heygen", "presenter_economy", ("en", "hi"), label="Avatar 3"),
    Engine("video_1", "b_roll", "heygen", "generated_clip", seconds=(5, 15), label="HeyGen Video 1"),
    Engine("elevenlabs_clip", "b_roll", "elevenlabs", "generated_clip", seconds=(5, 15), label="ElevenLabs clip"),
    Engine("picture", "b_roll", "local", None, label="animated picture"),
    Engine("hyperframes", "motion", "heygen", "motion_graphics", seconds=(3, 120), label="HyperFrames"),
    Engine("own", "motion", "local", None, label="our own motion engine"),
)
BY_KEY = {(e.role, e.key): e for e in ENGINES}
PREMIUM_PIECES = frozenset({"longform_education", "longform", "presenter_short", "hybrid_short"})  # the speaker carries it


@dataclass(frozen=True)
class Ask:
    role: str
    content_format: str = ""
    language: str | None = None
    seconds: int | None = None
    figures: bool = False          # shows financial figures
    left_microcredits: int | None = None


@dataclass
class Choice:
    engine: Engine | None
    reasons: list[str] = field(default_factory=list)
    passed_over: list[dict[str, str]] = field(default_factory=list)

    def record(self) -> dict[str, Any]:
        return {"engine": self.engine.key if self.engine else None,
                "provider_id": self.engine.provider_id if self.engine else None, "reasons": self.reasons,
                "passed_over": self.passed_over}


def _wanted(ask: Ask, sel: Any) -> tuple[list[str], bool, str]:
    """(engines in order, is it a named choice, why)."""
    if ask.role == "script":
        return [sel.script], True, "the writer of the script is chosen in the settings"
    if ask.role == "artwork":
        return [sel.pictures], True, "pictures come from the selected picture provider"
    if ask.role == "narration":
        return [sel.narration], True, f"the selected narrator is {sel.narration}"
    if ask.role == "presenter":
        if sel.presenter == "none":
            return [], True, "no presenter is selected"
        if sel.presenter_engine != "auto":
            return [sel.presenter_engine], True, "the presenter engine is chosen in the settings"
        if sel.quality == "economy":
            return ["avatar_3", "avatar_6"], False, "economy quality: the cheaper presenter first"
        if sel.quality == "standard" and ask.content_format not in PREMIUM_PIECES:
            return ["avatar_3", "avatar_6"], False, "standard quality: the speaker is not the centre of this format"
        return ["avatar_6", "avatar_3"], False, f"{sel.quality} quality: the premium presenter first"
    if ask.role == "b_roll":
        if sel.broll != "auto":
            return [sel.broll], True, "background scenes are chosen in the settings"
        if sel.quality == "economy":
            return ["picture"], False, "economy quality: animated pictures"
        return ["video_1", "picture"], False, f"{sel.quality} quality: moving scenes first"
    if sel.motion != "auto":
        return [sel.motion], True, "motion graphics are chosen in the settings"
    if ask.figures:
        return ["own"], False, "the piece shows financial figures: our own chart engine draws and checks them"
    return ["hyperframes", "own"] if sel.quality == "premium" else ["own"], False, f"{sel.quality} quality"


def choose(ask: Ask, selection: Any, *, ready: Callable[[Engine], str | None] = lambda e: None,
           cost: Callable[[Engine], int | None] = lambda e: None) -> Choice:
    """``ready``: why an engine cannot be used now (None: it can). ``cost``: the most this part would cost with it."""
    keys, named, why = _wanted(ask, selection)
    out = Choice(None, [why])
    for k in keys:
        e = BY_KEY.get((ask.role, k))
        if e is None:
            no: str | None = "this provider cannot make this part"
        elif e.languages is not None and ask.language and ask.language[:2] not in e.languages:
            no = f"does not speak {ask.language}"
        elif ask.seconds is not None and not e.seconds[0] <= ask.seconds <= e.seconds[1]:
            no = f"makes clips of {e.seconds[0]} to {e.seconds[1]} seconds, not {ask.seconds}"
        elif e.provider_id == "local":
            no = None
        else:
            no = ready(e)
            if no is None and not named and ask.left_microcredits is not None:
                c = cost(e)
                if c is not None and c > ask.left_microcredits:
                    no = f"costs up to {c} microcredits, {max(0, ask.left_microcredits)} are left"
        if no is None:
            out.engine = e
            out.reasons.append(f"{e.label} fits")  # type: ignore[union-attr]
            return out
        out.passed_over.append({"engine": k, "reason": no})
        if named:  # kept, so that the check names what is missing for the engine that was asked for
            out.engine = e
            return out
    return out


__all__ = ["Ask", "Choice", "ENGINES", "Engine", "choose"]
