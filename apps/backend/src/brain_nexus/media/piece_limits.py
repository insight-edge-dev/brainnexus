"""The most one real piece may order, by format (Mission 44, operator OP-11/OP-13, beyond RC4). Pure.

What a piece needs is only known when its script is written: how many scenes, how many words, how long the presenter
speaks. A person therefore approves a fixed maximum per kind of order instead of a list of texts. The same table is used
twice: ``media.benchmark.costs`` adds it up for the approval, and ``media.generation`` refuses the whole piece, before
anything is paid, when its order would be larger (``PIECE_ABOVE_MAXIMUM``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from brain_nexus.media.video_tasks import PADDING_S


@dataclass(frozen=True)
class Most:
    """PROPOSED upper bounds. Seconds are billed seconds: the longest a clip may run, its padding included."""

    pictures: int = 1
    speeches: int = 0              # speech requests, those a presenter clip is lip-synced to included
    speech_characters: int = 0     # of all of them together
    clips: int = 0                 # presenter clips
    clip_seconds: int = 0          # of all of them together
    longest_clip: int = 0
    scenes: int = 0                # generated background scenes
    scene_seconds: int = 0
    motion: int = 0                # rendered motion graphics
    motion_seconds: int = 0


ONE_SPEECH = 1_000   # characters of one speech request
SCRIPTS = 2          # requests to the language model: the script and one repair

MOST: dict[str, Most] = {
    "educational_graphic": Most(), "social_static": Most(), "financial_infographic": Most(), "youtube_thumbnail": Most(),
    "text_only": Most(pictures=0),  # Mission 45: a WhatsApp update of words only: the script and nothing else
    "carousel": Most(pictures=6),
    "faceless_short": Most(pictures=6, speeches=6, speech_characters=1_600),
    "presenter_short": Most(pictures=5, speeches=5, speech_characters=1_500, clips=3, clip_seconds=45, longest_clip=18),
    "hybrid_short": Most(pictures=7, speeches=7, speech_characters=1_600, clips=2, clip_seconds=30, longest_clip=16,
                         scenes=2, scene_seconds=14),
    "motion_graphic": Most(pictures=6, motion=2, motion_seconds=20),
    "longform_education": Most(pictures=10, speeches=10, speech_characters=7_000),
}


def asked(needs: Iterable[Any]) -> Most:
    """What these needs (``AssetNeed`` / ``ClipNeed``) order at most."""
    n = list(needs)
    of = lambda role: [x for x in n if x.role == role]  # noqa: E731
    said = [*of("narration"), *of("presenter")]
    clips = [(x.max_seconds or 0) + PADDING_S for x in of("presenter")]
    return Most(
        pictures=len(of("artwork")), speeches=len(said), speech_characters=sum(len(x.text) for x in said),
        clips=len(clips), clip_seconds=sum(clips), longest_clip=max(clips, default=0),
        scenes=len(of("b_roll")), scene_seconds=sum((getattr(x, "seconds", None) or 0) + 1 for x in of("b_roll")),
        motion=len(of("motion")), motion_seconds=sum((getattr(x, "seconds", None) or 0) + 1 for x in of("motion")))


def over(needs: Iterable[Any], most: Most) -> list[str]:
    """What is above the maximum, in plain words; empty when the order fits."""
    got = asked(needs)
    out = [f"{k.replace('_', ' ')}: {getattr(got, k)}, at most {getattr(most, k)}" for k in Most.__dataclass_fields__
           if getattr(got, k) > getattr(most, k)]
    long = [len(x.text) for x in needs if x.role in ("narration", "presenter") and len(x.text) > ONE_SPEECH]
    return out + ([f"one speech has {max(long)} characters, at most {ONE_SPEECH}"] if long else [])


__all__ = ["MOST", "Most", "ONE_SPEECH", "SCRIPTS", "asked", "over"]
