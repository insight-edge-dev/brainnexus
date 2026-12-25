"""What the real benchmark buys, piece by piece (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00). Pure.

Every order is one ``generation`` need with fixed words, so its request key is the same in the ``smoke`` and the ``full``
stage and in every later run: nothing is bought twice. The owner's HeyGen set (H1..H6) is used inside the deliverables
(presenter Short, hybrid, long form, motion graphic); only H6, the Avatar 3 comparison, stands alone.

Words: approved brand knowledge of the deliverable (``definition``), no price, return, prediction or number. The person
who speaks reads exactly these words; everything on the screen is in the language of the speech.

Order of ``PRIORITY``: when the approved money does not cover everything, the last ones are left out first and the plan
says so. An order that is not in ``MAY_BE_LEFT_OUT`` is never dropped: the stage is refused instead.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.clip_tasks import ClipNeed, MotionScene, MotionStory
from brain_nexus.media.creative.asset_need import AssetNeed

Stage = Literal["smoke", "full"]
Engine = Literal["openai_image", "elevenlabs", "avatar_6", "avatar_3", "video_1", "hyperframes"]
PROVIDER = {"openai_image": "openai", "elevenlabs": "elevenlabs", "avatar_6": "heygen", "avatar_3": "heygen",
            "video_1": "heygen", "hyperframes": "heygen"}
MAX_REPAIRS = {"openai": 6, "elevenlabs": 3, "heygen": 2}  # paid replacements, each asked for by a person
BRIEF_ID = "bf-" + hashlib.sha256(b"brain-nexus benchmark m44").hexdigest()[:16]  # one gateway run for both stages
LOOK = ("Editorial 3D illustration, calm and precise, deep navy and teal with one warm accent, soft studio light, "
        "generous empty space for a headline. No text, no letters, no numbers, no logos, no currency symbols, no price "
        "charts, no recognisable people.")


class BenchmarkOrder(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,11}$")
    title: str
    deliverable_id: str | None         # None: a comparison that is used in no deliverable
    engine: Engine
    stage: Stage                       # "smoke": bought in the smoke stage and used again in the full one
    section_index: int | None = None   # the section of the deliverable's script this file belongs to
    language: Literal["en", "hi"] | None = None
    art: AssetNeed | None = None
    clip: ClipNeed | None = None

    @property
    def need(self) -> AssetNeed | ClipNeed:
        n = self.art or self.clip
        assert n is not None
        return n

    @property
    def provider_id(self) -> str:
        return PROVIDER[self.engine]


H1 = ("Before you open a forex trade, decide how much of your trading capital you are prepared to lose on that single "
      "trade. Write the limit down. A stop-loss order then acts on it: it closes the position at a level you set in "
      "advance, although fast markets can fill it at a worse price. Size the position from the distance to the "
      "stop-loss, not from how confident you feel. Limit first, trade second.")
H2 = ("लीवरेज आपके संभावित फ़ायदे और नुकसान, दोनों को बढ़ाता है। इसलिए बाज़ार की छोटी सी चाल भी आपके खाते के मुकाबले बड़ा नुकसान कर "
      "सकती है। ट्रेड खोलने से पहले तय करें कि आप एक ट्रेड में कितना नुकसान सह सकते हैं। फिर स्टॉप-लॉस की दूरी देखकर पोज़ीशन का आकार "
      "चुनें, भरोसे के आधार पर नहीं। लीवरेज को पहले जोखिम की सेटिंग समझें।")
H3 = ("Position sizing links two things: the distance to your stop-loss, and the amount you are willing to risk. Start "
      "with the amount. Decide, before the trade, how much of your trading capital you are prepared to lose if the idea "
      "is wrong. Next, place the stop-loss where the trade idea is proven wrong, not at a distance chosen only to feel "
      "comfortable. Now measure the distance from your entry to that level. The position size follows from these two "
      "decisions. A wider stop means a smaller position, so the planned loss stays the same. Remember that fast markets "
      "can fill a stop-loss at a worse price, and that leverage increases both potential gains and potential losses.")
STORY = MotionStory(
    title="Keep a trading plan and a journal", disclaimer="Educational content only. Not financial advice.",
    scenes=(MotionScene(heading="Write the plan", text="Decide the entry, the exit and the loss limit before the trade."),
            MotionScene(heading="Record each decision", text="A trade journal keeps the reason, not just the result."),
            MotionScene(heading="Review the journal", text="Look for emotional, unplanned trades and name the pattern."),
            MotionScene(heading="Improve one rule", text="Change the plan between trades, never during one."),
            MotionScene(heading="Review decisions, not just results")))

# The videos of the real benchmark: exactly the script the composer renders (``media/composer``).
Disclosure = {"kind": "disclosure", "heading": "", "text": "The voice, the pictures and any presenter are made with AI. "
              "Educational content only. Not financial advice. Trading involves risk of loss."}
DisclosureHi = {"kind": "disclosure", "heading": "", "text": "इस वीडियो की आवाज़, चित्र और दिखने वाला कोई भी प्रस्तुतकर्ता AI से बने हैं। "
                "यह सामग्री केवल शिक्षा के लिए है, वित्तीय सलाह नहीं। ट्रेडिंग में नुकसान का जोखिम होता है।"}
SCRIPTS: dict[str, dict[str, Any]] = {
    "D08": {"format": "youtube_short", "language": "en", "title": "Keep a trading plan and a journal",
            "cta": "Review decisions, not just results", "sections": [
                {"kind": "point", "heading": "", "text": "Write the plan before the trade, record each decision and "
                 "review the journal."}]},
    "D09": {"format": "youtube_short", "language": "hi", "title": "स्टॉप-लॉस कहाँ रखें",
            "cta": "एंट्री से पहले एग्ज़िट तय करें", "sections": [
                {"kind": "hook", "heading": "स्टॉप-लॉस क्या करता है",
                 "text": "स्टॉप-लॉस ऑर्डर आपकी पोज़ीशन को पहले से तय स्तर पर बंद करता है, ताकि नुकसान सीमित रहे।"},
                {"kind": "point", "heading": "जहाँ आइडिया गलत साबित हो",
                 "text": "इसे वहाँ रखें जहाँ आपका ट्रेड आइडिया गलत साबित होता है, और यह स्तर ट्रेड खोलने से पहले तय करें।"},
                {"kind": "point", "heading": "तसल्ली के लिए नहीं",
                 "text": "सिर्फ़ मन की तसल्ली के लिए दूरी न चुनें। अपना फ़ैसला लिखकर रखें।"},
                {"kind": "point", "heading": "तेज़ बाज़ार में सावधानी",
                 "text": "ध्यान रखें, तेज़ बाज़ार में यह ऑर्डर तय स्तर से खराब कीमत पर भी पूरा हो सकता है।"}, DisclosureHi]},
    "D10": {"format": "presenter_short", "language": "en", "title": "Your loss limit comes first",
            "cta": "Save this before your next trade", "sections": [
                {"kind": "presenter", "heading": "Limit first", "speaker": "AI presenter", "text": H1}, Disclosure]},
    "D11": {"format": "presenter_short", "language": "hi", "title": "लीवरेज छोटी चाल को कैसे बदलता है",
            "cta": "लीवरेज से पहले संभावित नुकसान जानें", "sections": [
                {"kind": "presenter", "heading": "लीवरेज", "speaker": "AI प्रस्तुतकर्ता", "text": H2},
                {"kind": "point", "heading": "पहले योजना लिखें",
                 "text": "अपना ट्रेडिंग प्लान पहले लिखें और हर फ़ैसले को जर्नल में दर्ज करें। इससे आप अपने फ़ैसलों की समीक्षा कर सकते हैं और "
                         "भावना में किए गए ट्रेड से बच सकते हैं।"}, DisclosureHi]},
    "D12": {"format": "presenter_long", "language": "en", "title": "Position sizing, step by step",
            "cta": "Plan the size before you trade", "sections": [
                {"kind": "hook", "heading": "Why size matters",
                 "text": "Two traders can share the same idea and the same stop, and still take a very different loss. The "
                         "difference is the size of the position. In this lesson we go through position sizing step by "
                         "step, as an educational topic and not as advice."},
                {"kind": "presenter", "heading": "The method", "speaker": "AI presenter", "text": H3},
                {"kind": "point", "heading": "The stop comes first",
                 "text": "A stop-loss order closes a position at a pre-set level to limit a loss. It belongs where the "
                         "trade idea is proven wrong. When you choose it only to feel comfortable, the size of the "
                         "position no longer means anything."},
                {"kind": "point", "heading": "Leverage works both ways",
                 "text": "Leverage increases both potential gains and potential losses. A small move against a highly "
                         "leveraged position can remove a large share of the account in a short time. Treat leverage as a "
                         "risk setting first."},
                {"kind": "point", "heading": "Plan and journal",
                 "text": "Write the plan before the trade and record each decision in a journal. The journal helps you "
                         "review decisions and avoid emotional, unplanned trades. Every trade then risks a similar, "
                         "planned share of the account."}, Disclosure]},
}


def _art(oid: str, did: str, what: str, frame: tuple[int, int], *, stage: Stage = "full", section: int | None = None,
         purpose: str = "hero") -> BenchmarkOrder:
    return BenchmarkOrder(order_id=oid, title=f"Picture for {did}", deliverable_id=did, engine="openai_image", stage=stage,
                          section_index=section, art=AssetNeed(
                              need_id=f"art:{oid.lower()}", role="artwork", purpose=purpose, text=f"{what} {LOOK}",
                              width=frame[0], height=frame[1]))


def _say(oid: str, did: str, section: int, *, stage: Stage = "full") -> BenchmarkOrder:
    s = SCRIPTS[did]
    return BenchmarkOrder(order_id=oid, title=f"Narration for {did}, part {section + 1}", deliverable_id=did,
                          engine="elevenlabs", stage=stage, section_index=section, language=s["language"], art=AssetNeed(
                              need_id=f"say:{oid.lower()}", role="narration", purpose="voice_over",
                              text=s["sections"][section]["text"], language=s["language"]))


def _speaker(oid: str, title: str, did: str | None, text: str, lang: str, seconds: int, frame: tuple[int, int],
             engine: Engine = "avatar_6", *, stage: Stage = "full", section: int | None = None) -> BenchmarkOrder:
    return BenchmarkOrder(order_id=oid, title=title, deliverable_id=did, engine=engine, stage=stage, section_index=section,
                          language=lang, art=AssetNeed(  # type: ignore[arg-type]
                              need_id=f"pres:{oid.lower()}", role="presenter", purpose="presenter", text=text,
                              language=lang, width=frame[0], height=frame[1], max_seconds=seconds))  # type: ignore[arg-type]


def _roll(oid: str, did: str, section: int, what: str, ratio: str) -> BenchmarkOrder:
    return BenchmarkOrder(order_id=oid, title=f"Generated background scene for {did} (15 seconds)", deliverable_id=did,
                          engine="video_1", stage="full", section_index=section, clip=ClipNeed(
                              need_id=f"roll:{oid.lower()}", role="b_roll", text=what, seconds=15,
                              aspect_ratio=ratio))  # type: ignore[arg-type]


SQ, TALL, WIDE, POST = (1080, 1080), (1080, 1920), (1920, 1080), (1080, 1350)
ORDERS: tuple[BenchmarkOrder, ...] = (
    _art("A1", "D01", "A closed trading notebook beside a simple brass balance scale, one side held by a small stop "
         "block.", SQ, stage="smoke"),
    _speaker("H1", "30 second English presenter, Avatar 6", "D10", H1, "en", 30, TALL, stage="smoke", section=0),
    _say("N1", "D09", 0, stage="smoke"),
    _art("A2", "D02", "A smooth marble rolling down a gentle ramp and resting against a solid safety barrier.", POST),
    _art("A3", "D03", "A long lever on a small pivot: a light touch on one end lifts a heavy block on the other.", SQ),
    _art("A4", "D04", "A sturdy glass jar standing on stable ground next to an open umbrella and a small house.", POST),
    _art("A5", "D05", "Four stepping stones in a row that grow in height, the last one level with a calm platform.", SQ),
    _art("A6", "D06", "Precise measuring tools laid out in order on a desk: a ruler, a divider and four blocks of "
         "different size.", WIDE, purpose="thumbnail"),
    _art("A7", "D07", "A single red flag planted at the edge of a safe path, the path clearly ends before a drop.", TALL,
         purpose="thumbnail"),
    _art("S1", "D09", "A ball on a slope stopped by a clean barrier, seen from the side.", TALL, section=0,
         purpose="scene"),
    _art("S2", "D09", "A map with one route crossed by a clear stop marker.", TALL, section=1, purpose="scene"),
    _art("S3", "D09", "An open notebook with empty lined pages and a pen in quiet morning light.", TALL, section=2,
         purpose="scene"),
    _art("S4", "D09", "Fast water rushing around a fixed post, motion blur on the water, the post sharp.", TALL,
         section=3, purpose="scene"),
    _say("N2", "D09", 1), _say("N3", "D09", 2), _say("N4", "D09", 3),
    _speaker("H2", "30 second Hindi presenter, Avatar 6", "D11", H2, "hi", 30, TALL, section=0),
    _roll("H4A", "D11", 1, "Hands write a plan in a paper notebook at a tidy desk near a window, slow push in, shallow "
          "depth of field, no screen in view.", "9:16"),
    _say("N5", "D11", 1),
    BenchmarkOrder(order_id="H5", title="30 second motion graphic, HyperFrames", deliverable_id="D08",
                   engine="hyperframes", stage="full", section_index=0, language="en", clip=ClipNeed(
                       need_id="motion:h5", role="motion", text="Motion graphic: a trading plan and a journal", seconds=30,
                       language="en", story=STORY)),
    _art("S5", "D12", "Two identical boxes on two scales, one scale tips far more than the other.", WIDE, section=0,
         purpose="scene"),
    _art("S6", "D12", "A clean architectural barrier at the end of a runway, seen from a low angle.", WIDE, section=2,
         purpose="scene"),
    _art("S7", "D12", "A desk with a closed journal, a pen and a cup, calm evening light.", WIDE, section=4,
         purpose="scene"),
    _say("N6", "D12", 0), _say("N7", "D12", 2), _say("N8", "D12", 3), _say("N9", "D12", 4),
    _roll("H4B", "D12", 3, "A long wooden lever balances on a pivot on a dark table; a small weight is placed on one end "
          "and the other end rises quickly; slow side tracking shot.", "16:9"),
    _speaker("H3", "60 second educational presenter, Avatar 6", "D12", H3, "en", 58, WIDE, section=1),
    _speaker("H6", "60 second comparison, Avatar 3 (same words as H3)", None, H3, "en", 58, WIDE, "avatar_3"),
)
BY_ID = {o.order_id: o for o in ORDERS}
# what the plan gives up first when the approved money does not cover everything
MAY_BE_LEFT_OUT = ("H6",)


def orders_of(stage: str) -> tuple[BenchmarkOrder, ...]:
    return tuple(o for o in ORDERS if stage == "full" or o.stage == "smoke")


def selection_for(o: BenchmarkOrder, brand: Any) -> Any:
    """The brand's selected providers with the engine this order tests (a benchmark compares engines on purpose)."""
    up: dict[str, Any] = {"presenter_audio": "external_audio_lipsync", "broll": "video_1", "motion": "hyperframes"}
    if o.engine in ("avatar_6", "avatar_3"):
        up["presenter_engine"] = o.engine
    return brand.model_copy(update=up)


__all__ = ["BRIEF_ID", "BY_ID", "BenchmarkOrder", "MAX_REPAIRS", "MAY_BE_LEFT_OUT", "ORDERS", "PROVIDER", "SCRIPTS",
           "orders_of", "selection_for"]
