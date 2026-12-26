"""Mission 43 Lane B (operator OP-13/OP-16, beyond RC4): supplied data, market updates, trading concept diagrams, brand
promotion and non-financial categories. The rules under test: a number needs a supplied source, market data needs a date
and is never invented or stale, a sample says so on the picture, and no category switches the finance rules off.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER, content_policy
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import charts as ch
from brain_nexus.media.creative import dataset as D
from brain_nexus.media.creative import finance as fin
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import qc
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative.palette import derive_palette
from brain_nexus.media.creative.playbook import SCRIPT_FIRST, TOPICS

T, BR = "tenant-a", "brand-a1"
TODAY = datetime.now(UTC).date()
needs_renderer = pytest.mark.skipif(not R.available(), reason="Chromium not available")


def _src(basis="sample", as_of: date | None = None, name="Sample feed") -> D.DataSource:
    return D.DataSource(name=name, basis=basis, as_of=as_of or TODAY, as_of_time="15:30 IST")


def _data(shape="snapshot", rows=None, unit="points", market=True, source=None, title="Index close", measure="Closing level"):
    rows = rows or [("Index A", 24812.35, 24708.1), ("Index B", 81440.2, 81690.75), ("Index C", 52310, 52310)]
    return D.DataRequest(title=title, measure=measure, unit=unit, shape=shape, market=market, source=source or _src(),
                         rows=tuple(D.DataRow(label=r[0], value=r[1], previous=r[2] if len(r) > 2 else None)
                                    for r in rows))


def _copy(**kw) -> B.CopyOverride:
    base = {"script_ref": "s1", "headline": "Back up before you update", "key_message": "A copy made first saves a bad day.",
            "points": ("Copy: Keep one copy elsewhere.", "Test: Open a file from it.", "Update: Start after that."),
            "takeaway": "No copy, no update."}
    return B.CopyOverride(**{**base, **kw})


def _brief(seed="t", **kw) -> B.StructuredCreativeBrief:
    req = B.BriefRequest(**{"topic": "Index close", "format_key": "market_update", "platform": "whatsapp", **kw})
    return B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed=seed).briefs[0]


# ---- supplied data -------------------------------------------------------------------------------------------------
def test_a_snapshot_shows_the_supplied_values_and_derives_only_the_change():
    ds = D.build(_data())
    assert [f.text for f in ds.figures] == ["24,812.35", "81,440.20", "52,310"]
    assert ds.changes == (("Index A", "+0.42%", 1), ("Index B", "-0.31%", -1), ("Index C", "0%", 0))
    assert all(f.text in f.claim for f in ds.figures)
    assert "Sample figures" in ds.disclosure and "Sample feed" in ds.disclosure and D.PAST_NOTE in ds.disclosure
    assert D.verify(ds) == ds


def test_a_changed_figure_no_longer_verifies():
    ds = D.build(_data())
    bad = ds.model_copy(update={"figures": (ds.figures[0].model_copy(update={"text": "25,000"}), *ds.figures[1:])})
    with pytest.raises(fin.CalculationRefused) as e:
        D.verify(bad)
    assert e.value.code == "CALCULATION_MISMATCH"


@pytest.mark.parametrize(("value", "unit", "text"), [
    (24812.35, "points", "24,812.35"), (0.999, "count", "1"), (1234567, "count", "12,34,567"), (-4.5, "percent", "-4.5%"),
    (1234.5, "INR", "₹1,234.50"), (12500000, "INR", "₹1.25 crore"), (12345678, "INR", "₹1,23,45,678")])
def test_values_are_written_without_losing_digits(value, unit, text):
    assert D.value_text(value, unit) == text


@pytest.mark.parametrize(("data", "code"), [
    (lambda: _data(source=_src(as_of=TODAY - timedelta(days=9))), "MARKET_DATA_STALE"),
    (lambda: _data(source=_src(as_of=TODAY + timedelta(days=3))), "DATASET_DATE_IN_FUTURE"),
    (lambda: _data(market=False), "MARKET_DATA_NOT_DECLARED")])
def test_market_data_is_dated_recent_and_declared(data, code):
    with pytest.raises(B.BriefRefused) as e:
        _brief(dataset=data())
    assert e.value.code == code


def test_a_market_update_is_never_made_without_supplied_market_data():
    with pytest.raises(B.BriefRefused) as e:
        _brief()
    assert e.value.code in ("TOPIC_NOT_IN_PLAYBOOK", "DATASET_REQUIRED")
    plain = _data("compare", [("Food", 31), ("Housing", 24)], "percent", False, title="Monthly spending",
                  measure="Share of spending")
    with pytest.raises(B.BriefRefused) as e:
        _brief(dataset=plain)
    assert e.value.code == "MARKET_DATA_REQUIRED"
    with pytest.raises(B.BriefRefused) as e:
        _brief(dataset=_data(), calc_kind="emergency_fund", calc_inputs={"monthly_expenses": 1000, "months": 6})
    assert e.value.code == "ONE_SOURCE_OF_NUMBERS"


@pytest.mark.parametrize("bad", [
    {"shape": "trend", "rows": [("a", 1), ("b", 2)]}, {"shape": "snapshot", "rows": [("a", 1), ("b", 2)]},
    {"shape": "compare", "rows": [("a", 1), ("a", 2)]}, {"shape": "compare", "rows": [("a", float("nan")), ("b", 2)]},
    {"shape": "trend", "rows": [("a", 1, 1), ("b", 2, 1), ("c", 3, 1)]}])
def test_malformed_tables_are_refused(bad):
    with pytest.raises(ValidationError):
        _data(**bad)


def test_the_words_of_a_market_update_state_the_table_and_nothing_else():
    br = _brief(dataset=_data())
    text = br.all_text()
    assert not [f for f in content_policy(text + "\n" + FINANCE_DISCLAIMER, financial=True, max_chars=9999)
                if f.severity != "INFO"]
    for word in ("because", "will ", "expect", "should", "outlook", "rally"):
        assert word not in text.lower()
    assert br.calculation is not None and br.calculation.sample and br.synthetic
    with pytest.raises(B.BriefRefused) as e:  # a script beside the table cannot add a figure of its own
        _brief(dataset=_data(), copy_override=_copy(headline="Index A at 26,000 soon"))
    assert e.value.code == "UNVERIFIED_NUMBER"


@pytest.mark.parametrize("shape", ["trend", "compare", "snapshot"])
def test_a_data_chart_draws_every_value_and_the_same_labels_at_any_size(shape):
    rows = {"trend": [(f"D{i}", v) for i, v in enumerate((101.5, 99.25, 104, 103.1, 98.75, 107))],
            "compare": [("Rise", 12.5), ("Fall", -7.25), ("Flat", 0)], "snapshot": None}[shape]
    ds = D.build(_data(shape, rows, "percent" if shape == "compare" else "points"))
    pal = derive_palette(None, "brand_light")
    a, b = (ch.chart_for(ds, pal, w, h, unit_px=u) for w, h, u in ((936, 520, 1.0), (400, 700, 0.5)))
    assert (a.end_labels, a.axis_labels, a.kind) == (b.end_labels, b.axis_labels, b.kind)
    if shape != "trend":
        assert all(D.value_text(r.value, ds.request.unit) in a.svg for r in ds.request.rows)
    else:  # every point is on the line; the first, last, highest and lowest carry their number where it is clean
        assert a.svg.split('<path d="')[1].split('"')[0].count("L") == 5 and "107" in a.end_labels


def test_a_long_trend_is_never_shortened_to_a_few_milestones():
    rows = [(str(2010 + i), 10 + i) for i in range(9)]
    ds = D.build(_data("trend", rows, "percent", False, title="Household savings", measure="Savings rate"))
    assert B._milestones(ds) == ()
    assert len(B._milestones(D.build(_data("trend", rows[:5], "percent", False, title="Household savings",
                                           measure="Savings rate")))) == 5


# ---- categories, sources, promotion ------------------------------------------------------------------------------
@pytest.mark.parametrize(("category", "part"), [("healthcare", "Not medical advice"), ("technology", "general information"),
                                                ("real_estate", "Not investment")])
def test_a_non_financial_item_carries_the_notice_of_its_category(category, part):
    br = _brief(topic="Safe updates", format_key="educational_graphic", category=category, copy_override=_copy())
    assert [d.kind for d in br.disclaimers] == ["category"] and part in br.disclaimers[0].text


@pytest.mark.parametrize("words", ["Pick a mutual fund before you update", "Trading apps need a backup",
                                   "Your portfolio needs a backup"])
def test_financial_words_bring_the_finance_rules_back_whatever_the_category_says(words):
    br = _brief(topic="Safe updates", format_key="educational_graphic", category="technology",
                copy_override=_copy(headline=words))
    assert br.disclaimers[0].kind == "finance" and br.disclaimers[0].text == FINANCE_DISCLAIMER


def test_a_promotion_uses_only_the_clients_words_and_keeps_the_finance_call_to_action_rule():
    kw = {"topic": "Free first class", "format_key": "brand_promo"}
    with pytest.raises(B.BriefRefused) as e:
        _brief(topic="SIP basics", format_key="brand_promo")
    assert e.value.code == "COPY_REQUIRED"
    ok = _brief(**kw, category="education", copy_override=_copy(headline="Register now for a free class"))
    assert ok.disclaimers[0].kind == "category"
    with pytest.raises(B.BriefRefused) as e:
        _brief(**kw, copy_override=_copy(headline="Register now for our trading course"))
    assert e.value.code == "COPY_POLICY_BLOCKED"


@pytest.mark.parametrize("seed", ["t", "gallery", "x3"])
def test_a_carousel_of_the_clients_points_gives_each_point_its_own_slide(seed):
    b = _brief(seed, topic="Safe updates", format_key="carousel", copy_override=_copy(), category="technology")
    first, *body, last = b.units
    assert last.role == "takeaway" and [(u.headline, u.body) for u in body] == [
        ("Copy", "Keep one copy elsewhere."), ("Test", "Open a file from it."), ("Update", "Start after that.")]
    b = _brief(seed, topic="Safe updates", format_key="carousel", copy_override=_copy(), category="technology", units=4)
    lists = [u.points for u in b.units[1:-1] if u.points]
    assert lists and all(": " in x for p in lists for x in p)  # points that share a slide keep their explanation


def test_named_sources_are_shown_and_may_carry_their_year():
    br = _brief(topic="Safe updates", format_key="educational_graphic", category="technology",
                copy_override=_copy(sources=("IT handbook, 2025",)))
    spec, _c, _w = P.page_spec(br, br.units[0], "4:5", (1080, 1350))
    assert spec.source_line == "Source: IT handbook, 2025." and spec.source_line in H.page_html(spec)


def test_earlier_requests_keep_their_ids():
    import hashlib

    req = B.BriefRequest(topic="SIP basics", format_key="carousel", platform="whatsapp",
                         copy_override=_copy(), calc_kind="sip_growth", calc_inputs={"monthly_amount": 5000})
    doc = req.identity()
    assert not any(k in doc for k in ('"category"', '"dataset"', '"sources"', '"artwork_led"', '"language"'))
    old = req.model_dump_json(exclude={"artwork_led": True, "category": True, "dataset": True, "language": True,
                                       "copy_override": {"sources", "pictures", "exact", "place", "scenes", "background"}})
    assert hashlib.sha256(doc.encode()).digest() == hashlib.sha256(old.encode()).digest()


# ---- trading concept diagrams --------------------------------------------------------------------------------------
def test_diagram_labels_are_plain_words_without_figures():
    for scene, labels in ill.CALLOUTS.items():
        words = " ".join(x[0] for x in labels)
        assert scene in ill.SCENES and not any(c.isdigit() for c in words)
        assert not [f for f in content_policy(words + "\n" + FINANCE_DISCLAIMER, financial=True, max_chars=999)
                    if f.severity != "INFO"]
        assert "<text" in ill.scene_svg(scene, derive_palette(None, "brand_dark"), 600, 600, callouts=True)


@pytest.mark.parametrize("key", sorted(SCRIPT_FIRST))
def test_a_concept_topic_opens_with_its_diagram_and_says_it_is_a_schematic(key):
    br = _brief(topic=TOPICS[key].label, topic_key=key, format_key="concept_explainer")
    assert P.unit_scenes(br)[0] in ill.DIAGRAMS
    spec, _c, _w = P.page_spec(br, br.units[0], "4:5", (1080, 1350))
    assert spec.source_line == ill.DIAGRAM_NOTE
    script = _brief(topic=TOPICS[key].label, format_key="concept_explainer", copy_override=_copy())
    assert script.topic_key == "caller_copy", "an approved script on the subject is used as it is written"


# ---- rendered ------------------------------------------------------------------------------------------------------
CASES = [("market_update", a, s) for a in ("4:5", "1:1", "9:16") for s in ("snapshot", "trend")] + \
    [("data_visualization", a, s) for a in ("4:5", "1:1", "16:9", "9:16") for s in ("compare", "trend", "short", "two")] + \
    [("concept_explainer", a, k) for a in ("4:5", "1:1", "16:9", "9:16") for k in sorted(SCRIPT_FIRST)] + \
    [("brand_promo", a, "promo") for a in ("1:1", "4:5", "9:16", "16:9")]


def _case(fmt: str, aspect: str, what: str, seed: str) -> B.StructuredCreativeBrief:
    if fmt == "concept_explainer":
        return _brief(seed, topic=TOPICS[what].label, topic_key=what, format_key=fmt, aspect=aspect, platform="youtube")
    if fmt == "brand_promo":
        return _brief(seed, topic="Free first class", format_key=fmt, aspect=aspect, category="education", copy_override=_copy(
            headline="Your first class is on us", highlight="on us",
            key_message="Join a live online class and see how our teachers work before you decide."))
    years = [("2018", 20.1), ("2019", 19.6), ("2020", 22.7), ("2021", 20.4), ("2022", 18.9), ("2023", 18.4), ("2024", 18.1)]
    data = {"snapshot": lambda: _data(rows=[(f"Index name {c}", 24812.35 + i, 24708.1) for i, c in enumerate("ABCDEF")]),
            "trend": lambda: _data("trend", years, "percent", fmt == "market_update", title="Household savings rate",
                                   measure="Savings rate"),
            "short": lambda: _data("trend", years[:5], "percent", False, title="Household savings rate", measure="Savings rate"),
            "compare": lambda: _data("compare", [("Food and groceries", 31), ("Housing", 24), ("Transport", 14.5),
                                                 ("Education", 11), ("Health", 8.5), ("Other", 11.2)], "percent", False,
                                     title="Where monthly spending goes", measure="Share of spending"),
            "two": lambda: _data("compare", [("Paper", 4200), ("Digital", 13650)], "count", False,
                                 title="Paper and digital payments", measure="Payments a month")}[what]()
    return _brief(seed, topic=data.title, format_key=fmt, aspect=aspect, platform="youtube", dataset=data)


@needs_renderer
@pytest.mark.parametrize("seed", ["s1", "s2"])
def test_every_new_type_renders_complete_in_every_frame(tmp_path, seed):
    pages, meta = [], {}
    for fmt, aspect, what in CASES:
        br = _case(fmt, aspect, what, seed)
        fr = P.frame_for(br, aspect)
        spec, chart, win = P.page_spec(br, br.units[0], aspect, fr)
        pid = f"p{len(pages):02d}"
        pages.append(R.Page(id=pid, html=H.page_html(spec), width=fr[0], height=fr[1], shots=[R.Shot(id="full")]))
        meta[pid] = (fmt, aspect, what, br, spec, chart, win, fr)
    res = R.render_pages(pages, tmp_path)
    bad = []
    for pid, (fmt, aspect, what, br, spec, chart, win, fr) in meta.items():
        m = P._metrics_summary(res[pid].metrics, chart, spec.safe, fr, win)
        allowed = B._allowed_numbers(br.calculation) | {
            n for x in (chart.axis_labels if chart else []) for n in B._NUM.findall(x)}
        found = {"fit": [b["id"] for b in m["fit_boxes"] if not b["fit_ok"] or b["scale"] < 0.62],
                 "collisions": m["collisions"], "clipped": m["clipped"], "unsafe": m["outside_safe"],
                 "over_picture": m["picture"]["text_over"], "no_picture": spec.scene is None,
                 "numbers": B.numbers_outside(qc.rendered_text(m, numbers=True), allowed)}
        if any(found.values()):
            bad.append((fmt, aspect, what, br.visual.design.layout_family, {k: v for k, v in found.items() if v}))
    assert not bad, bad


def test_every_page_of_a_data_item_names_its_source_a_thumbnail_too():
    br = _brief(topic="Index close", format_key="carousel", dataset=_data("trend", [
        ("22 Dec", 101.5), ("23 Dec", 99.25), ("24 Dec", 104)]))
    for u in br.units:
        for thumb in (False, True):
            spec, _c, _w = P.page_spec(br, u, "1:1", (1080, 1080), thumbnail=thumb)
            assert "Sample figures" in spec.source_line and "Sample feed" in H.page_html(spec)
