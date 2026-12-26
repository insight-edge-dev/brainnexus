"""The pieces of the real benchmark (Mission 44, operator OP-11/OP-13, beyond RC4; sandbox, pre-T00).

A piece is one order to the product, not a text: a topic, a format, a language. ``runner`` starts an ordinary Central Brain
production run in real mode for it. The language model writes its script from the brand's approved facts, the creative
engine plans every scene and its picture, the gateway buys the media, the same engine composes the file and measures it.
There is no second composer and no prepared script.

What a script will need is not known before it is written, so a person approves the fixed maximum per kind of order
(``media.piece_limits``) that ``costs`` adds up here. Topics are covered by the facts named in ``KNOWLEDGE``.

``smoke`` is the small stage: four pieces and one Hindi speech. ``full`` is every piece. A piece the small stage made is used
again. The presenter Short of the small stage is made with Avatar 6 (three clips). The hybrid and the Hindi presenter are made
with Avatar 3: the owner's USD 10 for HeyGen do not reach for more Avatar 6 videos.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.piece_limits import MOST, Most

Stage = Literal["smoke", "full"]
PROVIDER = {"openai_text": "openai", "openai_image": "openai", "elevenlabs": "elevenlabs", "avatar_6": "heygen",
            "avatar_3": "heygen", "video_1": "heygen", "hyperframes": "heygen"}


@dataclass(frozen=True)
class Piece:
    piece_id: str
    title: str
    category: str
    pipeline: str
    format: str
    platform: str
    aspect: str
    topic: str
    knowledge: tuple[str, ...]      # titles of the facts that cover the topic
    stage: Stage = "full"
    language: Literal["en", "hi"] | None = None
    calc: dict[str, Any] = field(default_factory=dict)
    steps: dict[str, str] = field(default_factory=dict)  # settings of this run only: which engine makes which part

    @property
    def presenter_engine(self) -> str:
        return self.steps.get("presenter_engine", "avatar_6")

    @property
    def most(self) -> Most:
        return MOST[self.format]

    @property
    def kind(self) -> str:
        return {"youtube_thumbnail": "thumbnail", "carousel": "carousel"}.get(
            self.format, "video" if self.most.speeches or self.most.motion else "static")


_YT, _WA = "youtube", "whatsapp"
PIECES: tuple[Piece, ...] = (
    Piece("D01", "Financial graphic: decide the risk first", "static_graphic", "static", "educational_graphic", _WA, "1:1",
          "Risk per trade for forex beginners", ("Risk per trade",), "smoke"),
    Piece("D06", "YouTube thumbnail: position sizing", "youtube_thumbnail", "static", "youtube_thumbnail", _YT, "16:9",
          "Position sizing for forex beginners", ("Position sizing",), "smoke"),
    Piece("D09", "Faceless Short: leverage works both ways", "faceless_short", "shorts", "faceless_short", _YT, "9:16",
          "Leverage in practice for forex beginners", ("Leverage in practice",), "smoke"),
    Piece("D10", "Presenter Short: placing a stop-loss", "presenter_short", "shorts", "presenter_short", _YT, "9:16",
          "Placing a stop-loss for forex beginners", ("Placing a stop-loss", "Stop-loss discipline"), "smoke"),
    Piece("D04", "Financial infographic with an example calculation", "financial_infographic", "static",
          "financial_infographic", _WA, "4:5", "Risk management in practice for forex beginners", ("Risk per trade",),
          calc={"calc_kind": "emergency_fund", "calc_inputs": {"monthly_expenses": 40000.0, "months": 6.0}}),
    Piece("D05", "Carousel: keeping a trading journal", "carousel", "carousel", "carousel", _WA, "1:1",
          "Keeping a trading journal for forex beginners", ("Keeping a trading journal",)),
    Piece("D13", "Hindi faceless Short: what leverage does", "faceless_short", "shorts", "faceless_short", _YT, "9:16",
          "लीवरेज क्या करता है", ("Leverage in practice",), language="hi"),
    Piece("D11", "Hybrid Short: reading a currency pair", "hybrid_short", "shorts", "hybrid_short", _YT, "9:16",
          "Reading a currency pair for forex beginners", ("Reading a currency pair",),
          steps={"broll": "video_1", "presenter_engine": "avatar_3"}),
    Piece("D18", "Hindi presenter Short: placing a stop-loss", "presenter_short", "shorts", "presenter_short", _YT, "9:16",
          "स्टॉप-लॉस कहाँ लगाएँ", ("Placing a stop-loss", "Stop-loss discipline"), language="hi",
          steps={"presenter_engine": "avatar_3"}),
    Piece("D08", "Motion graphic: stop-loss discipline", "motion_graphic", "shorts", "motion_graphic", _YT, "9:16",
          "Stop-loss discipline for forex beginners", ("Stop-loss discipline",), steps={"motion": "hyperframes"}),
    Piece("D12", "Long educational video: from risk to position size", "longform", "longform", "longform_education", _YT,
          "16:9", "Risk per trade and position sizing step by step for forex beginners",
          ("Risk per trade", "Position sizing", "Placing a stop-loss")),
    Piece("D02", "Social graphic: size before entry", "static_graphic", "static", "social_static", _WA, "1:1",
          "Position size before the trade for forex beginners", ("Position sizing",)),
    Piece("D03", "Social graphic: leave the stop where it is", "static_graphic", "static", "social_static", _WA, "1:1",
          "Leaving a stop-loss in place for forex beginners", ("Stop-loss discipline",)),
    Piece("D14", "Social graphic: leverage works both ways", "static_graphic", "static", "social_static", _WA, "1:1",
          "Leverage works both ways for forex beginners", ("Leverage in practice",)),
    Piece("D15", "Market education graphic: base and quote currency", "static_graphic", "static", "educational_graphic", _WA,
          "1:1", "Base and quote currency of a forex pair for beginners", ("Reading a currency pair",)),
    Piece("D16", "WhatsApp post: write your trades down", "static_graphic", "static", "social_static", _WA, "1:1",
          "Writing a forex trading journal every day for beginners", ("Keeping a trading journal",)),
    Piece("D17", "Branded announcement: our stop-loss lesson", "static_graphic", "static", "social_static", _WA, "1:1",
          "New lesson: where a forex stop-loss belongs", ("Placing a stop-loss",)),
    Piece("D07", "YouTube thumbnail: reading a currency pair", "youtube_thumbnail", "static", "youtube_thumbnail", _YT, "16:9",
          "How to read a forex currency pair", ("Reading a currency pair",)),
)
BY_ID = {p.piece_id: p for p in PIECES}

# The Hindi speech of the small stage: one full scene, to hear the Hindi voice before a Hindi video is made with it. A sample
# for the ear, not a finished piece; its meaning is the approved fact on leverage.
HINDI_SPEECH = ("लीवरेज आपके संभावित फ़ायदे और नुकसान, दोनों को बढ़ाता है। इसलिए बाज़ार की छोटी सी चाल भी आपके खाते के मुकाबले "
                "बड़ा नुकसान कर सकती है।")
SAMPLE_ID = "V1"
SAMPLE_BRIEF = "bf-" + hashlib.sha256(b"brain-nexus benchmark m44 voice").hexdigest()[:16]
SAMPLE = AssetNeed(need_id="say:v1", role="narration", purpose="voice_over", text=HINDI_SPEECH, language="hi")


def pieces_of(stage: str) -> tuple[Piece, ...]:
    return tuple(p for p in PIECES if stage == "full" or p.stage == "smoke")


# ---- the facts a script may use ---------------------------------------------------------------------------------------
def facts_of(db: Any, principal: Any, brand: str) -> list[dict[str, str]]:
    """Every active fact of the brand, with the hash of its text. The owner's sentence confirms exactly these."""
    from brain_nexus.memory.brand_memory import BrandMemory

    rows = BrandMemory(db).knowledge(principal, brand, ("knowledge",), limit=200)
    return [{"item_id": str(r["item_id"]), "title": " ".join(str(r["title"] or "").split()), "text": str(r["content"]),
             "sha256": hashlib.sha256(str(r["content"]).encode()).hexdigest()} for r in sorted(
                 rows, key=lambda r: (str(r["title"]), str(r["item_id"])))]


def facts_problem(confirmed: dict[str, str] | None, now: list[dict[str, str]]) -> str | None:
    """A script may use every active fact of the brand, so each one must be exactly what the owner confirmed."""
    if not confirmed:
        return "nobody has confirmed the facts the scripts may use"
    new = [f["title"] for f in now if confirmed.get(f["item_id"]) != f["sha256"]]
    if new:
        return "changed or added since the owner confirmed them: " + ", ".join(new[:8])
    return None if now else "the brand has no active fact"


__all__ = ["BY_ID", "HINDI_SPEECH", "PIECES", "PROVIDER", "Piece", "SAMPLE", "SAMPLE_BRIEF", "SAMPLE_ID", "facts_of",
           "facts_problem", "pieces_of"]
