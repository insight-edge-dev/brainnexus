"""Mission 45: finished Shorts that explain with the drawn pictures which stood still before, through every check of a film.
The voice and the photographs are local fixtures (``m44_media``), never AI output, and no provider is called."""

from __future__ import annotations

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative.palette import derive_palette
from brain_nexus.media.creative.references import ReferenceGuide
from brain_nexus.tests.test_m41_lc_produce import BR, T
from brain_nexus.tests.test_m44_category_look import directed
from brain_nexus.tests.test_m44_directed_pieces import faults, made, needs_render
from brain_nexus.tests.test_m44_media_quality import _report

BRAND = {"primary": "#17385B", "secondary": "#3E7CB1", "accent": "#D09A3A", "background": "#FFFFFF", "text": "#1F2933"}
SAYS = {
    "en": {
        "leverage": "The whole position: leverage lets a small deposit carry a larger position, so gains and losses both become larger.",
        "trend_range": "Trend or range: in a trend the price keeps moving one way, and in a range it moves up and down between two levels.",
        "funnel_steps": "Many ideas, few choices: many ideas come in at the top, some of them are worth a closer look, and only a few stay.",
        "steps_flow": "One after the other: first write the plan down, then get everything ready, and finally begin without any hurry.",
        "growth_curve": "Time does the work: what is saved regularly grows slowly in the beginning and faster the longer it is left alone."},
    "hi": {
        "leverage": "पूरी पोजीशन देखें: लीवरेज से छोटी जमा रकम बड़ी पोजीशन संभालती है, इसलिए फ़ायदा और नुकसान दोनों बड़े हो जाते हैं।",
        "trend_range": "ट्रेंड या रेंज: ट्रेंड में भाव एक ही दिशा में चलता रहता है, और रेंज में वह दो स्तरों के बीच ऊपर नीचे होता है।",
        "funnel_steps": "कई विचार, कम चुनाव: ऊपर से कई विचार आते हैं, उनमें से कुछ पर ध्यान दिया जाता है, और आखिर में थोड़े ही बचते हैं।",
        "steps_flow": "एक के बाद एक: पहले योजना लिखें, फिर सारी तैयारी करें, और आखिर में बिना जल्दबाज़ी के शुरू करें।",
        "growth_curve": "समय काम करता है: नियमित बचत शुरू में धीरे बढ़ती है, और जितना लंबा समय मिले उतनी तेज़ी से बढ़ती है।"}}
FRAME = {
    "en": ("Take it one step at a time", "What would a careful person look at first?", "A calm look at the whole picture helps more than speed does.",
           "Read it again tomorrow, slowly and without any hurry."),
    "hi": ("एक बार में एक कदम", "सावधान व्यक्ति सबसे पहले क्या देखेगा?", "पूरी तस्वीर को शांति से देखना जल्दबाज़ी से ज़्यादा मदद करता है।",
           "कल इसे फिर से पढ़ें, धीरे धीरे और बिना किसी जल्दबाज़ी के।")}
TOPIC = {("en", True): "Forex basics for beginners", ("en", False): "A savings habit for beginners",
         ("hi", True): "फ़ॉरेक्स की शुरुआत", ("hi", False): "बचत की आदत"}
FILMS = {  # the light, the language, a market piece or not, the pictures of its three points
    "market_dark": ("dark", "en", True, ("leverage", "trend_range", "funnel_steps")),
    "market_light": ("light", "en", True, ("leverage", "trend_range", "steps_flow")),
    "market_hindi": ("dark", "hi", True, ("leverage", "trend_range", "steps_flow")),
    "saving_dark": ("dark", "en", False, ("steps_flow", "growth_curve", "funnel_steps")),
    "saving_hindi_light": ("light", "hi", False, ("steps_flow", "growth_curve", "funnel_steps"))}
WATCHED = ("market_dark", "market_light", "saving_hindi_light")  # each picture once; all five were looked at when they were made


def film(name: str) -> B.StructuredCreativeBrief:
    light, lang, market, kinds = FILMS[name]
    head, hook, key, last = FRAME[lang]
    words = B.CopyOverride(script_ref="production-run:r1", exact=True, headline=head, hook=hook, key_message=key,
                           points=tuple(SAYS[lang][k] for k in kinds), takeaway=last)
    b = B.build_batch(tenant_id=T, brand_id=BR, seed="s", requests=[B.BriefRequest(
        topic=TOPIC[lang, market], format_key="faceless_short", platform="youtube", copy_override=words, units=5, language=lang)],
        guide_for=lambda *_a: ReferenceGuide(light=light)).briefs[0]
    b = directed(b, ("place", ""), *(("diagram", k) for k in kinds), ("place", ""))
    return b.model_copy(update={"visual": b.visual.model_copy(update={"palette": derive_palette(BRAND, f"brand_{light}")})})


@needs_render
@pytest.mark.parametrize("name", WATCHED)
def test_a_short_that_explains_with_drawn_pictures_passes_every_check(tmp_path, name):
    light, lang, _market, kinds = FILMS[name]
    b = film(name)
    res = made(tmp_path, b)
    shots = [(sc, s) for sc in res["video"]["scenes"] for s in sc["shots"]]
    assert list(dict.fromkeys(s["diagram"] for _sc, s in shots if s.get("diagram"))) == list(kinds)
    checks = {c.check_id: c for c in _report(b, res).checks}
    assert checks["V-STANDS"].passed, checks["V-STANDS"].detail
    # the media here are fixtures and are called that, at half size; a Hindi notice waits for a person who approves its wording
    waits = ("R-", "V-PLACEHOLDER", "T-SCALE") + (("C-WORDING",) if lang == "hi" else ())
    bad = {k: v for k, v in faults(b, res).items() if not k.startswith(waits)}
    assert not bad, bad


LONG_POINTS = (
    "Position size: position sizing sets how large a trade is, so that the distance to the stop-loss and the size together stay inside the loss you "
    "accepted before the trade. A stop-loss order closes a position at a pre-set level to limit a loss. Place it where your trade idea is proven wrong, "
    "not where it feels comfortable.",
    "Keeping a trading journal: a journal records why each position was opened, the planned exit and what happened. Reviewing it shows which habits help.",
    "Risk per trade: risk management means deciding in advance how much of your account you are prepared to lose on a single trade, and writing that "
    "limit down before you open a position.")


@needs_render
def test_a_long_lesson_without_photographs_keeps_moving_and_its_brand_name_can_be_read(tmp_path, monkeypatch):
    """A long scene with one drawing: it goes on in views with pages of words between them, and never stands still."""
    from brain_nexus.tests import test_m44_directed_pieces as pieces

    planned = pieces.plan_assets
    monkeypatch.setattr(pieces, "plan_assets", lambda *a, **k: [x for x in planned(*a, **k) if x.role != "artwork"])
    topic = "How position sizing and a stop-loss work together"
    words = B.CopyOverride(script_ref="production-run:r1", exact=True, headline=topic, hook="How do the size and the stop-loss work together?",
                           key_message="Decide the loss first, then the size.", points=LONG_POINTS, takeaway=FRAME["en"][3])
    b = B.build_batch(tenant_id=T, brand_id=BR, seed="s", requests=[B.BriefRequest(
        topic=topic, format_key="longform_education", platform="youtube", copy_override=words, units=6, language="en")],
        guide_for=lambda *_a: ReferenceGuide(light="dark")).briefs[0]
    b = b.model_copy(update={"visual": b.visual.model_copy(update={"palette": derive_palette(BRAND, "brand_dark")})})
    res = made(tmp_path, b)
    drawn = [[s["kind"] for s in sc["shots"]] for sc in res["video"]["scenes"] if any(s.get("diagram") for s in sc["shots"])]
    assert max(map(len, drawn)) >= 4 and all("type" in kinds for kinds in drawn if len(kinds) > 2)
    checks = {c.check_id: c for c in _report(b, res).checks}
    assert checks["V-STANDS"].passed, checks["V-STANDS"].detail
    bad = {k: v for k, v in faults(b, res).items() if not k.startswith(("R-", "V-PLACEHOLDER", "T-SCALE"))}
    assert not bad, bad
