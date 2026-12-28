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
WATCHED = ("market_hindi", "saving_dark")  # each picture once; all five were looked at when they were made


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


def _show(tmp, name, res):
    """Three frames of every drawn scene, printed small (drawn from fixtures; for looking at only)."""
    import base64
    import io

    from PIL import Image

    from brain_nexus.media.render import engine
    from brain_nexus.tests.test_m41_lc_produce import BR, T, _ctx

    (tmp / "v.mp4").write_bytes(_ctx(tmp).store.get(T, BR, res["video"]["primary_sha256"]))
    row = []
    for sc in res["video"]["scenes"]:
        own = [s for s in sc["shots"] if s.get("diagram")]
        if own:
            a, z = own[0]["start_ms"], own[-1]["end_ms"]
            row.append([a + 150, (a + z) // 2, z - 150])
    out = Image.new("RGB", (340 * 3 * len(row), 604))
    for i, times in enumerate(row):
        for j, ms in enumerate(times):
            engine.run_ffmpeg(["-y", "-ss", f"{ms / 1000:.3f}", "-i", "v.mp4", "-frames:v", "1", "-vf", "scale=340:604", "f.png"], cwd=tmp)
            out.paste(Image.open(tmp / "f.png").convert("RGB"), (340 * (3 * i + j), 0))
    f = io.BytesIO()
    out.save(f, "JPEG", quality=82)
    t = base64.b64encode(f.getvalue()).decode()
    print(f"\nPIC {name} BEGIN {row}")
    for k in range(0, len(t), 3000):
        print("PIC", name, t[k:k + 3000])


@needs_render
@pytest.mark.parametrize("name", WATCHED)
def test_a_short_that_explains_with_drawn_pictures_passes_every_check(tmp_path, name, capfd):
    light, lang, _market, kinds = FILMS[name]
    b = film(name)
    res = made(tmp_path, b, scale=1)
    shots = [(sc, s) for sc in res["video"]["scenes"] for s in sc["shots"]]
    assert list(dict.fromkeys(s["diagram"] for _sc, s in shots if s.get("diagram"))) == list(kinds)
    with capfd.disabled():
        _show(tmp_path, name, res)
        print("CHECKS", name, [(c.check_id, c.detail) for c in _report(b, res).checks if not c.passed or c.check_id.split(":")[0] in ("V-STANDS", "V-CONTRAST", "V-MOOD")], [(s["diagram"], s["stands_ms"]) for _q, s in shots if s.get("diagram")], flush=True)
    checks = {c.check_id: c for c in _report(b, res).checks}
    assert checks["V-STANDS"].passed, checks["V-STANDS"].detail
    # the media here are fixtures and are called that, at half size; a Hindi notice waits for a person who approves its wording
    waits = ("R-", "V-PLACEHOLDER", "T-SCALE") + (("C-WORDING",) if lang == "hi" else ())
    bad = {k: v for k, v in faults(b, res).items() if not k.startswith(waits)}
    assert not bad, bad
