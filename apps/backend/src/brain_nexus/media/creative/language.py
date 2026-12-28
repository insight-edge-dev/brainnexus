"""Languages of a creative piece: English and Hindi (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

Nothing here translates. A Hindi piece is made from Hindi words the client approved; this module only knows the fixed
labels the layouts add themselves, which script a text is written in, and the few Hindi phrases that must never appear
in educational finance content. The Hindi labels and phrases are SANDBOX TEXT pending the compliance owner. The
required sentences (disclaimer, calculation note) exist in English only: ``wording.json`` takes an approved Hindi version
with the name of the approver and the date. Until then a Hindi piece shows the English sentence in its draft and is held.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from brain_nexus.media.subtitles import visible_len

Language = Literal["en", "hi"]
_DEVA = re.compile(r"[\u0900-\u097F]")
_LATIN = re.compile(r"[A-Za-z]")
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
HI_MIN, EN_MAX = 0.6, 0.2  # share of Devanagari letters a Hindi text needs / an English text may have

LABELS: dict[str, dict[str, str]] = {
    "en": {"myth": "Myth", "fact": "Fact", "vs": "vs", "myth_or_fact": "Myth or fact?", "recap": "Recap",
           "recap_lead": "To recap: ", "more": "More to remember", "remember": "Points to remember",
           "check_lead": "Before you start, check: ", "save": "Save this for later.",
           "save_list": "Save this list for the day you need it.", "save_choice": "Send this to someone who has to choose.",
           "save_team": "Share this with your team.", "save_habit": "Save this and look again in a week.", "save_learn": "Save this for your next session.",
           "save_pass": "Share this with someone who needs it.", "year": "Year", "month": "Month",
           "ai_badge": "Includes AI-generated media", "ai_presenter": "AI presenter", "ai_avatar": "AI-generated avatar",
           "ai_voice": "AI-generated voice", "ai_voice_visuals": "AI-generated voice and visuals",
           "ai_presenter_voice": "AI-generated presenter and voice",
           "fixture": "Test fixture, not a real picture", "fixture_spoken": "Test fixture, not a real recording",
           "tell_artwork": "Made with AI: this post contains AI-generated images.",
           "tell_ai_voice": "Made with AI: the voice in this video is AI-generated.",
           "tell_ai_voice_visuals": "Made with AI: the voice and images in this video are AI-generated.",
           "tell_ai_presenter_voice": "Made with AI: the presenter and voice in this video are AI-generated, not a real person.",
           "part": "Part {i} of {n}", "intro": "Introduction", "summary": "Summary"},
    "hi": {"myth": "भ्रम", "fact": "सच", "vs": "या", "myth_or_fact": "भ्रम या सच?", "recap": "मुख्य बातें",
           "recap_lead": "मुख्य बातें: ", "more": "ये भी याद रखें", "remember": "याद रखने की बातें",
           "check_lead": "शुरू करने से पहले देखें: ", "save": "बाद के लिए सहेज लें।",
           "save_list": "यह सूची ज़रूरत के दिन के लिए सहेज लें।", "save_choice": "इसे उसे भेजें जिसे चुनना है।",
           "save_team": "इसे अपनी टीम के साथ साझा करें।", "save_habit": "इसे सहेज लें और एक हफ़्ते बाद फिर देखें।", "save_learn": "इसे अगली पढ़ाई के लिए सहेज लें।",
           "save_pass": "इसे उसके साथ साझा करें जिसके काम आए।", "year": "वर्ष", "month": "महीना",
           "ai_badge": "AI से बनी सामग्री शामिल", "ai_presenter": "AI प्रस्तुतकर्ता", "ai_avatar": "AI से बना अवतार",
           "ai_voice": "AI से बनी आवाज़", "ai_voice_visuals": "आवाज़ और दृश्य AI से बने",
           "ai_presenter_voice": "प्रस्तुतकर्ता और आवाज़ AI से बने",
           "fixture": "परीक्षण का नमूना, असली चित्र नहीं", "fixture_spoken": "परीक्षण का नमूना, असली आवाज़ नहीं",
           "tell_artwork": "AI की मदद से बना: इस पोस्ट के चित्र AI से बनाए गए हैं।",
           "tell_ai_voice": "AI की मदद से बना: इस वीडियो की आवाज़ AI से बनाई गई है।",
           "tell_ai_voice_visuals": "AI की मदद से बना: इस वीडियो की आवाज़ और चित्र AI से बनाए गए हैं।",
           "tell_ai_presenter_voice": "AI की मदद से बना: इस वीडियो के प्रस्तुतकर्ता और आवाज़ AI से बनाए गए हैं, कोई असली व्यक्ति नहीं।",
           "part": "भाग {i} / {n}", "intro": "परिचय", "summary": "सारांश"}}

# what the viewer can do with a piece, by what the piece is for (the first that fits)
_NEXT = (("save_list", re.compile(r"\b(check ?list|\blist\b|before (you )?(sign|buy|rent|start)\w*)\b|सूची|जाँच", re.I)),
         ("save_choice", re.compile(r"\b(compar\w+|choos\w+|choice|versus|vs|which (one|of))\b|तुलना|चुनें|चुनना", re.I)),
         ("save_team", re.compile(r"\b(teams?|meetings?|colleagues?|office|staff)\b|टीम|बैठक", re.I)),
         ("save_learn", re.compile(r"\b(exams?|revis\w+|stud(y|ies|ents?)|lessons?|course)\b|परीक्षा|पढ़ाई", re.I)),
         ("save_habit", re.compile(r"\b(habits?|every (day|evening|morning|week)|routine|daily)\b|आदत|रोज़", re.I)))


def next_step(language: Language, topic: str, takeaway: str) -> str:
    """The soft request at the end, from what the piece is for: a list is saved, a choice is sent on, a team is told."""
    text = f"{topic} {takeaway}"
    return label(language, next((k for k, rx in _NEXT if rx.search(text)), "save" if len(text) % 2 else "save_pass"))


# promises and calls to trade that are never allowed (the English rules live in ``central_brain.compliance``)
PROHIBITED_HI = ("गारंटी", "गारंटीड", "पक्का मुनाफ", "पक्का रिटर्न", "पक्का फायद", "निश्चित रिटर्न", "निश्चित मुनाफ",
                 "जोखिम मुक्त", "जोखिम-मुक्त", "बिना जोखिम", "पैसा दोगुना", "पैसे दोगुने", "अभी खरीदें", "तुरंत खरीदें",
                 "अभी निवेश करें", "जल्दी अमीर", "टिप्स के लिए")
FINANCIAL_HI = ("निवेश", "शेयर", "म्यूचुअल फंड", "एसआईपी", "ट्रेडिंग", "फॉरेक्स", "क्रिप्टो", "ब्याज", "रिटर्न", "महंगाई",
                "मुद्रास्फीति", "पोर्टफोलियो", "डिविडेंड", "बॉन्ड", "स्टॉक", "आपातकालीन फंड", "इमरजेंसी फंड")
_GLOSS = {"निवेश": "invest", "एसआईपी": "sip monthly habit", "बचत": "savings jar", "महंगाई": "inflation prices",
          "समय": "time", "लक्ष्य": "goal target", "जोखिम": "risk", "आपात": "emergency fund umbrella", "घर": "home",
          "सेहत": "health", "व्यायाम": "exercise workout", "रोटी": "bread loaf", "ब्रेड": "bread loaf", "दुकान": "shop",
          "पढ़ाई": "learning", "योजना": "plan calendar", "सुरक्षा": "protection shield", "रास्ता": "path signpost"}


def devanagari_share(text: str) -> float:
    d, a = len(_DEVA.findall(text)), len(_LATIN.findall(text))
    return d / (d + a) if d + a else 0.0


def matches(text: str, language: str) -> bool:
    """A text without letters (a figure) fits every language; borrowed names and terms are allowed in Hindi."""
    if not (_DEVA.search(text) or _LATIN.search(text)):
        return True
    s = devanagari_share(text)
    return s >= HI_MIN if language == "hi" else s <= EN_MAX


def ascii_digits(text: str) -> str:
    return text.translate(_DIGITS)


def prohibited(text: str) -> list[str]:
    return [p for p in PROHIBITED_HI if p in text]


def is_financial_hi(text: str) -> bool:
    return any(w in text for w in FINANCIAL_HI)


def gloss(text: str) -> str:
    """English key words for the picture search (``illustration`` matches English words only)."""
    return " ".join(v for k, v in _GLOSS.items() if k in text)


@lru_cache(maxsize=1)
def _wording() -> dict[str, dict[str, dict[str, str]]]:
    doc = json.loads((Path(__file__).parent / "wording.json").read_text(encoding="utf-8"))
    return {k: v for k, v in doc.items() if isinstance(v, dict)}


def approved(language: str, sentence: str) -> str | None:
    """The approved wording of a required English sentence in ``language``; None: a person has to decide on one."""
    if language == "en" or not sentence:
        return sentence
    e = _wording().get(language, {}).get(sentence) or {}
    return e["text"] if e.get("text") and _is_approved(e) else None


DRAFT = "draft_testing"
DRAFT_NOTE = "draft wording: a financial reviewer must approve it before publication"


def _is_approved(e: dict[str, str]) -> bool:
    return bool(e.get("approved_by") and e.get("approved_at"))


def draft(language: str, sentence: str) -> str | None:
    """A wording that may be shown in development and tests only, until a financial reviewer has approved it."""
    e = _wording().get(language, {}).get(sentence) or {} if language != "en" else {}
    return e["text"] if e.get("text") and e.get("status") == DRAFT and not _is_approved(e) else None


def shown(language: str, sentence: str) -> str:
    """What a piece shows for a required sentence: the approved wording, else the draft, else the English sentence (the
    quality check then holds the piece). ``produce_brief`` refuses a draft in staging and production."""
    return approved(language, sentence) or draft(language, sentence) or sentence


def drafts(language: str) -> dict[str, str]:
    """{draft wording: English sentence} of one language."""
    return {t: s for s in _wording().get(language, {}) if (t := draft(language, s)) is not None}


def label(language: str, key: str, **kw: object) -> str:
    return LABELS.get(language, LABELS["en"])[key].format(**kw)


def sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.?!।॥])\s+", text) if x.strip()]


__all__ = ["DRAFT_NOTE", "LABELS", "Language", "PROHIBITED_HI", "approved", "ascii_digits", "devanagari_share", "draft", "drafts", "gloss", "is_financial_hi",
           "label", "matches", "prohibited", "sentences", "shown", "visible_len"]
