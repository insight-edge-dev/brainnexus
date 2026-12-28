"""Mission 40 recovery PA: deterministic research analysis, daily brief, knowledge promotion, retention and the
Central Brain research context (sandbox, pre-T00; throwaway database of ``./dev.sh test backend``).

Research rows are inserted with known topics, times, sources and competitors, so every expected number below is
recomputed here from the documented formulas (trend confidence, opportunity score, cadence, medians), not copied from
the implementation's output. Brands are created by this module only, so no other test's brand gains research data;
the brand without research proves the Central Brain context is unchanged for it.
"""

from __future__ import annotations

import hashlib
import statistics
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.tests.wire_rules import wire_errors

UTC = timezone.utc
I = "/sandbox/v1/intelligence"
_now = datetime.now(UTC)
BASE = _now.replace(microsecond=(_now.microsecond // 1000) * 1000)  # wire timestamps carry milliseconds
AN, AN2, AN3, EMPTY, ANB = "m40r-pa-an", "m40r-pa-an2", "m40r-pa-an3", "m40r-pa-an0", "m40r-pa-anb"
TOK = {k: f"m40r-pa-an-{k}-{uuid.uuid4().hex}" for k in
       ("pub", "editor", "reviewer", "viewer", "pub_an2", "editor_an2", "pub_an3", "pub_anb")}


def _table():
    from brain_nexus.tests.conftest import T1, T2

    def e(actor, roles, tenant, brand, human=False):
        return {"actor_id": actor, "roles": roles, "tenant_id": tenant, "brand_id": brand, "human": human}

    return {
        TOK["pub"]: e("m40r-pa-an-pub", ["publisher"], T1, AN),
        TOK["editor"]: e("m40r-pa-an-editor", ["brand_editor"], T1, AN, True),
        TOK["reviewer"]: e("m40r-pa-an-reviewer", ["brand_editor"], T1, AN, True),
        TOK["viewer"]: e("m40r-pa-an-viewer", ["viewer"], T1, AN),
        TOK["pub_an2"]: e("m40r-pa-an2-pub", ["publisher"], T1, AN2),
        TOK["editor_an2"]: e("m40r-pa-an2-editor", ["brand_editor"], T1, AN2, True),
        TOK["pub_an3"]: e("m40r-pa-an3-pub", ["publisher"], T1, AN3),
        TOK["pub_anb"]: e("m40r-pa-anb-pub", ["publisher"], T2, ANB),
    }


def H(k: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[k]}"}


def _d(days: float) -> datetime:
    return BASE - timedelta(days=days)


# key, topic, source, competitor, days ago, item type, extracted attributes, processing status, revoked
ITEMS = [
    ("sip1", "sip", "yt", "A", 0.5, "video", {"format": "short", "duration_seconds": 45, "hook_pattern": "question",
                                              "cta_kind": "subscribe"}, "normalized", False),
    ("sip2", "sip", "yt", "A", 2, "video", {"format": "longform", "duration_seconds": 600, "chapters": ["a", "b", "c"],
                                            "hook_pattern": "statistic", "cta_kind": "subscribe"}, "normalized", False),
    ("sip3", "sip", "web", "B", 3, "article", {"format": "article", "reading_minutes": 4, "hook_pattern": "question",
                                               "cta_kind": "download"}, "normalized", False),
    ("sip4", "sip", "web", "B", 4, "article", {"format": "article", "reading_minutes": 6, "cta_kind": "newsletter"},
     "normalized", False),
    ("sip5", "sip", "yt", "A", 9, "video", {"format": "short", "duration_seconds": 30}, "normalized", False),
    ("idx1", "index_funds", "yt", "A", 1.5, "video", {"format": "short", "duration_seconds": 50}, "normalized", False),
    ("idx2", "index_funds", "yt", "A", 2.5, "video", {"format": "longform", "duration_seconds": 480,
                                                      "chapters": ["a", "b"]}, "normalized", False),
    ("idx3", "index_funds", "yt", "A", 5, "video", {"format": "short", "duration_seconds": 40}, "normalized", False),
    ("debt1", "debt_payoff", "web", "B", 6, "article", {"format": "article", "reading_minutes": 5}, "normalized", False),
    ("debt2", "debt_payoff", "web", "B", 8, "article", {"format": "article", "reading_minutes": 5}, "normalized", False),
    ("debt3", "debt_payoff", "web", "B", 10, "article", {"format": "article", "reading_minutes": 5}, "normalized",
     False),
    ("debt4", "debt_payoff", "web", "B", 11, "article", {"format": "article", "reading_minutes": 5}, "normalized",
     False),
    ("own1", "debt_payoff", "own", None, 12, "social_post", {"format": "whatsapp_text"}, "normalized", False),
    ("old1", "sip", "yt", "A", 20, "video", {"format": "short", "duration_seconds": 35}, "normalized", False),
    ("quar", "sip", "yt", "A", 0.5, "video", {"format": "short", "duration_seconds": 20}, "quarantined", False),
    ("revk", "sip", "yt", "A", 0.5, "video", {"format": "short", "duration_seconds": 20}, "normalized", True),
    ("arch", "index_funds", "yt", "A", 0.5, "video", {"format": "short", "duration_seconds": 20}, "archived", False),
]
EXCLUDED = {"quar", "revk", "arch"}
TITLES = {"sip3": "Is a SIP better than a lump sum?"}


def _insert(c, sql: str, /, **kw):
    return c.execute(text(sql), kw).scalar_one()


def _seed_brand(c, tenant: str, brand: str, items, sources: dict[str, tuple[str, str, str]],
                competitors: dict[str, str], links: dict[str, str]) -> dict[str, str]:
    """``sources``: key -> (source_type, collector, permission_basis); ``links``: source key -> competitor key."""
    import json

    ids: dict[str, str] = {}
    for k, name in competitors.items():
        ids[f"c:{k}"] = str(_insert(c, "INSERT INTO competitors (tenant_id, brand_id, name, description) VALUES "
                                       "(:t, :b, :n, :d) RETURNING competitor_id", t=tenant, b=brand, n=name,
                                    d=f"{name}: a synthetic competitor for analysis tests"))
    for k, (st, coll, basis) in sources.items():
        ids[f"s:{k}"] = str(_insert(c, "INSERT INTO research_sources (tenant_id, brand_id, source_type, name, "
                                       "collector, permission_basis, ai_use, ai_use_by, ai_use_at) VALUES (:t, :b, :st, :n, :co, :pb, "
                                       "'allowed', 'a test person', now()) "
                                       "RETURNING source_id", t=tenant, b=brand, st=st, n=f"{brand} {k} source",
                                    co=coll, pb=basis))
    for s, comp in links.items():
        c.execute(text("INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) VALUES "
                       "(:c, :s, :t, :b)"), {"c": ids[f"c:{comp}"], "s": ids[f"s:{s}"], "t": tenant, "b": brand})
    for key, topic, src, comp, days, itype, attrs, status, revoked in items:
        at = _d(days)
        title = TITLES.get(key, f"PA {topic.replace('_', ' ')} explainer {key}")
        ids[key] = str(_insert(
            c, "INSERT INTO research_items (tenant_id, brand_id, source_id, competitor_id, item_type, title, content, "
               "url, published_at, collected_at, tags, extracted_data, processing_status, synthetic, revoked_at, "
               "content_hash) VALUES (:t, :b, :s, :c, :it, :ti, :co, :u, :at, :at, CAST(:tags AS jsonb), "
               "CAST(:ed AS jsonb), :ps, true, :rv, :h) RETURNING item_id",
            t=tenant, b=brand, s=ids[f"s:{src}"], c=ids[f"c:{comp}"] if comp else None, it=itype, ti=title,
            co=f"Synthetic note about {topic.replace('_', ' ')} for the analysis tests ({key}).",
            u=f"https://fixture.invalid/{brand}/{key}", at=at, tags=json.dumps([topic]),
            ed=json.dumps({"synthetic": True, "topics": [topic], **attrs}), ps=status,
            rv=at if revoked else None, h=uuid.uuid4().hex * 2))
    return ids


@pytest.fixture(scope="module")
def world(admin_engine):
    from brain_nexus.tests.conftest import T1, T2

    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t1, 'Brand M40R PA analysis'), (:a2, :t1, 'Brand M40R PA "
                       "analysis 2'), (:a3, :t1, 'Brand M40R PA retention'), (:e, :t1, 'Brand M40R PA no research'), "
                       "(:b, :t2, 'Brand M40R PA analysis (tenant B)') ON CONFLICT DO NOTHING"),
                  {"a": AN, "a2": AN2, "a3": AN3, "e": EMPTY, "b": ANB, "t1": T1, "t2": T2})
        an = _seed_brand(c, T1, AN, ITEMS,
                         {"yt": ("youtube_channel", "fixture", "public_api_terms"),
                          "web": ("website", "fixture", "licensed"),
                          "own": ("whatsapp_channel", "manual", "own_property")},
                         {"A": "PA Rival Alpha", "B": "PA Rival Beta", "Z": "PA Rival Quiet"},
                         {"yt": "A", "web": "B"})
        an2 = _seed_brand(c, T1, AN2,
                          [("x1", "sip", "yt", "C", 1, "video", {"format": "short"}, "normalized", False),
                           ("x2", "sip", "yt", "C", 2, "video", {"format": "short"}, "normalized", False),
                           ("x3", "sip", "yt", "C", 3, "video", {"format": "short"}, "normalized", False),
                           ("x4", "gold", "yt", "C", 4, "video", {"format": "short"}, "normalized", False)],
                          {"yt": ("youtube_channel", "fixture", "public_api_terms")}, {"C": "PA Rival Gamma"},
                          {"yt": "C"})
    return {"t1": T1, "t2": T2, "an": an, "an2": an2}


@pytest.fixture(scope="module")
def client(db, settings, world):
    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator

    mp = pytest.MonkeyPatch()
    mp.setenv("BN_RESEARCH_TEMPORAL_SYNC", "0")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(_table())))
    yield c
    mp.undo()


def _p(k: str):
    from brain_nexus.core.authz import DevTokenAuthenticator

    return DevTokenAuthenticator(_table()).authenticate(f"Bearer {TOK[k]}")


def _svc(db, settings, now: datetime = BASE):
    from brain_nexus.sandbox.intelligence_service import IntelligenceService

    return IntelligenceService(db, settings, clock=lambda: now)


def _live(world, keys=None) -> set[str]:
    return {v for k, v in world["an"].items() if ":" not in k and k not in EXCLUDED and (keys is None or k in keys)}


def _excluded(world) -> set[str]:
    return {world["an"][k] for k in EXCLUDED}


# ---- documented formulas, recomputed here ---------------------------------------------------------------------------
def _trend_conf(cur: int, prev: int, sources: int, comps: int) -> float:
    new = prev == 0 and cur >= 3
    g = (cur - prev) / max(prev, 1)
    parts = [round(min(1.0, cur / 10) * 0.4, 4), 0.3 if new else round(min(1.0, max(0.0, g) / 2) * 0.3, 4),
             round(min(1.0, sources / 3) * 0.2, 4), round(min(1.0, comps / 2) * 0.1, 4)]
    return round(sum(parts), 4)


def _opp_score(n: int, comps: int, age_days: float, window: int, gap: float | None) -> float:
    parts = [round(min(1.0, n / 8) * 0.35, 4), round(min(1.0, comps / 3) * 0.25, 4),
             round(max(0.0, 1 - age_days / window) * 0.2, 4)] + ([] if gap is None else [gap])
    return round(sum(parts), 4)


# ---- trends / opportunities / competitor analysis / creative references -------------------------------------------
def test_trends_compare_two_windows_and_explain_their_confidence(db, settings, world):
    tr = _svc(db, settings).trend_report(_p("pub"), AN, 7)
    assert (tr["status"], tr["history_days"], tr["required_history_days"], tr["min_items"]) == ("ok", 21, 14, 3)
    got = {e["topic"]: e for e in tr["topics"]}
    assert set(got) == {"sip", "index_funds", "debt_payoff"}  # a topic below 3 items in both windows is not a trend
    expect = {"sip": (4, 1, 2, 2, "rising"), "index_funds": (3, 0, 1, 1, "new"), "debt_payoff": (1, 4, 1, 1, "falling")}
    for tp, (cur, prev, s, c, direction) in expect.items():
        e = got[tp]
        assert (e["current_count"], e["previous_count"], e["sources"], e["competitors"], e["direction"]) == \
            (cur, prev, s, c, direction), tp
        assert e["confidence"] == _trend_conf(cur, prev, s, c), tp
        assert round(sum(e["components"].values()), 4) == e["confidence"]
        assert set(e["evidence_item_ids"]) <= _live(world) and e["synthetic"] is True
    assert [e["topic"] for e in tr["topics"]] == ["sip", "index_funds", "debt_payoff"]  # by confidence
    assert set(got["sip"]["evidence_item_ids"]) == _live(world, {"sip1", "sip2", "sip3", "sip4"})
    assert not (set().union(*(set(e["evidence_item_ids"]) for e in tr["topics"])) & _excluded(world))


def test_short_history_is_reported_as_insufficient_not_as_a_trend(db, settings, world):
    tr = _svc(db, settings).trend_report(_p("pub_an2"), AN2, 7)
    assert (tr["status"], tr["history_days"]) == ("INSUFFICIENT_HISTORY", 5)
    (e,) = tr["topics"]  # gold has one item: not shown
    assert (e["topic"], e["current_count"], e["previous_count"], e["direction"], e["confidence"], e["components"],
            e["growth"]) == ("sip", 3, None, "insufficient_history", None, None, None)


def test_opportunities_score_evidence_coverage_recency_and_the_own_gap(db, settings, world):
    op = _svc(db, settings).opportunity_report(_p("pub"), AN, 14)
    assert op["own_coverage_basis"] == "own_property_sources"
    got = {o["topic"]: o for o in op["opportunities"]}
    expect = {"sip": (5, ["PA Rival Alpha", "PA Rival Beta"], 0.5, 0, 0.2),
              "index_funds": (3, ["PA Rival Alpha"], 1.5, 0, 0.2),
              "debt_payoff": (4, ["PA Rival Beta"], 6, 1, 0.0)}  # own 1 vs 4 external: not under-covered (1*4 < 4 no)
    assert set(got) == set(expect)
    for tp, (n, comps, age, own, gap) in expect.items():
        o = got[tp]
        assert (o["external_count"], o["competitors"], o["own_count"], o["components"]["gap"]) == (n, comps, own, gap)
        assert o["score"] == _opp_score(n, len(comps), age, 14, gap), tp
        assert set(o["evidence_item_ids"]) <= _live(world) and world["an"]["own1"] not in o["evidence_item_ids"]
    assert [o["topic"] for o in op["opportunities"]] == sorted(got, key=lambda t: (-got[t]["score"], t))
    assert "none from the brand's own channels" in got["sip"]["rationale"]
    assert got["debt_payoff"]["rationale"] == "4 third-party items vs 1 from the brand's own channels"


def test_without_an_own_property_source_the_gap_is_not_reported(db, settings, world):
    op = _svc(db, settings).opportunity_report(_p("pub_an2"), AN2, 14)
    assert op["own_coverage_basis"] == "not_reported"
    sip = next(o for o in op["opportunities"] if o["topic"] == "sip")
    assert (sip["own_count"], sip["components"]["gap"]) == (None, None)
    assert sip["score"] == _opp_score(3, 1, 1, 14, None) and "not reported" in sip["rationale"]


def test_competitor_analysis_counts_cadence_formats_and_topics(db, settings, world):
    svc = _svc(db, settings)
    a = svc.competitor_analysis(_p("pub"), AN, world["an"]["c:A"], 28)
    keys = ["sip1", "sip2", "sip5", "idx1", "idx2", "idx3", "old1"]
    assert (a["status"], a["item_count"], a["name"]) == ("ok", 7, "PA Rival Alpha")
    assert a["by_type"] == [{"item_type": "video", "count": 7, "share": 1.0}]
    assert {x["topic"]: x["count"] for x in a["top_topics"]} == {"sip": 4, "index_funds": 3}
    assert {x["format"]: x["count"] for x in a["formats"]} == {"short": 5, "longform": 2}
    ats = sorted(_d(next(i[4] for i in ITEMS if i[0] == k)) for k in keys)
    gaps = [(b - x).total_seconds() / 3600 for x, b in zip(ats, ats[1:])]
    assert a["cadence"] == {"items_per_week": round(7 / 4, 2), "median_gap_hours": round(statistics.median(gaps), 1)}
    assert a["latest_items"][0]["item_id"] == world["an"]["sip1"] and len(a["latest_items"]) == 5
    assert sum(w["count"] for w in a["by_week"]) == 7 and [s["name"] for s in a["sources"]] == [f"{AN} yt source"]
    assert a["sources"][0]["freshness"] == "never_collected" and a["synthetic"] is True
    quiet = svc.competitor_analysis(_p("pub"), AN, world["an"]["c:Z"], 28)
    assert (quiet["status"], quiet["item_count"], quiet["cadence"], quiet["synthetic"]) == ("no_data", 0, None, False)


def test_creative_references_are_patterns_with_examples_never_copied_text(db, settings, world):
    cr = _svc(db, settings).creative_reference_report(_p("pub"), AN, 28)
    fm = {f["format"]: f for f in cr["formats"]}
    assert [f["format"] for f in cr["formats"]] == ["article", "short", "longform", "whatsapp_text"]
    assert (fm["article"]["count"], fm["article"]["median_reading_minutes"]) == (6, 5)
    assert (fm["short"]["count"], fm["short"]["median_duration_seconds"]) == (5, int(statistics.median([45, 30, 50,
                                                                                                         40, 35])))
    assert (fm["longform"]["median_duration_seconds"], fm["longform"]["median_chapters"]) == (540, 2)
    assert cr["usage"].startswith("reference_only") and cr["item_count"] == 14
    assert all(set(f["example_item_ids"]) <= _live(world) for f in cr["formats"])
    flat = str(cr)
    assert "Synthetic note about" not in flat  # patterns and ids only: no stored text is handed out as a template


def test_analysis_endpoints_are_wire_clean_scoped_and_role_checked(client, world):
    for path, params in (("/analysis/trends", {"window_days": 7}), ("/opportunities", {"window_days": 14}),
                         ("/creative-references", {}), ("/freshness", {}),
                         (f"/competitors/{world['an']['c:A']}/analysis", {"window_days": 28})):
        r = client.get(f"{I}{path}", headers=H("viewer"), params={"brand_id": AN, **params})
        assert r.status_code == 200, (path, r.text)
        assert wire_errors(r.json()) == [], path
        for k in ("pub_an2", "pub_anb"):  # another brand of the tenant, another tenant
            r2 = client.get(f"{I}{path}", headers=H(k), params={"brand_id": AN, **params})
            assert r2.status_code == 403 and r2.json()["error_code"] == "SCOPE_DENIED", (path, k)
    fr = client.get(f"{I}/freshness", headers=H("pub"), params={"brand_id": AN}).json()
    assert {s["name"]: s["freshness"] for s in fr["sources"]} == {f"{AN} own source": "manual",
                                                                  f"{AN} web source": "never_collected",
                                                                  f"{AN} yt source": "never_collected"}
    assert fr["summary"] == [{"freshness": "manual", "count": 1}, {"freshness": "never_collected", "count": 2}]
    # a competitor of another brand is not found from this brand
    r = client.get(f"{I}/competitors/{world['an2']['c:C']}/analysis", headers=H("pub"), params={"brand_id": AN})
    assert r.status_code == 404
    assert client.get(f"{I}/analysis/trends", headers=H("pub"), params={"brand_id": AN, "window_days": 31}
                      ).status_code == 422
    r = client.post(f"{I}/analysis/run", headers=H("viewer"), params={"brand_id": AN}, json={"window_days": 7})
    assert r.status_code == 403


def test_analysis_run_replaces_only_its_own_active_signals(client, db, settings, admin_engine, world):
    svc = _svc(db, settings)
    first = svc.run_analysis(_p("pub"), AN, 7)
    rising = [e for e in first["trends"]["topics"] if e["direction"] in ("new", "rising")]
    scored = [o for o in first["opportunities"]["opportunities"][:5] if o["score"] >= 0.3]
    assert [e["topic"] for e in rising] == ["sip", "index_funds"] and scored
    assert first["signals_created"] == len(rising) + len(scored)
    assert first["items_analyzed"] == len(_live(world)) - 1  # two 7-day windows: the 20-day-old item is outside
    with admin_engine.begin() as c:
        rows = c.execute(text("SELECT signal_id, signal_type, title, source_items, metadata FROM trend_signals WHERE "
                              "brand_id=:b AND status='active' ORDER BY signal_type, title"), {"b": AN}).mappings().all()
        assert len(rows) == first["signals_created"]
        for r in rows:
            assert r["metadata"]["generator"] == "intelligence.analysis.v1" and r["metadata"]["components"]
            assert set(r["source_items"]) <= _live(world)
        assert {r["title"] for r in rows if r["signal_type"] == "trending_topic"} == {"Rising: SIP investing",
                                                                                     "New: Index funds"}
        kept = rows[0]["signal_id"]
        c.execute(text("UPDATE trend_signals SET status='acknowledged' WHERE signal_id=:s"), {"s": kept})
    second = svc.run_analysis(_p("pub"), AN, 7)
    assert second["signals_expired"] == first["signals_created"] - 1  # the acknowledged one is a person's: left alone
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT status FROM trend_signals WHERE signal_id=:s"), {"s": kept}).scalar_one() == \
            "acknowledged"
        assert c.execute(text("SELECT count(*) FROM trend_signals WHERE brand_id=:b AND status='active'"),
                         {"b": AN}).scalar_one() == second["signals_created"]
        assert c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE "
                              "'%intelligence.analysis_run%' AND event::text LIKE :b"),
                         {"t": world["t1"], "b": f"%{AN}%"}).scalar_one() >= 2
    # no own channel and too little history: no trend signal, the opportunity says the gap is not reported
    r = client.post(f"{I}/analysis/run", headers=H("pub_an2"), params={"brand_id": AN2}, json={"window_days": 7})
    assert r.status_code == 200, r.text
    body = r.json()
    assert wire_errors(body) == [] and body["trends"]["status"] == "INSUFFICIENT_HISTORY"
    with admin_engine.connect() as c:
        sig = c.execute(text("SELECT signal_type, recommended_actions, metadata FROM trend_signals WHERE brand_id=:b "
                             "AND status='active'"), {"b": AN2}).mappings().all()
    assert [s["signal_type"] for s in sig] == ["opportunity"] * len(sig) and sig
    assert all(s["metadata"]["own_coverage_basis"] == "not_reported" and "not reported" in
               s["recommended_actions"][0]["reason"] for s in sig)


# ---- daily brief ----------------------------------------------------------------------------------------------------
def test_daily_brief_sections_cite_live_evidence_and_need_a_human_review(client, db, settings, world):
    svc = _svc(db, settings)
    from brain_nexus.sandbox.intelligence_models import BriefRequest

    b1 = svc.generate_brief(_p("pub"), AN, BriefRequest(title="PA daily brief", brief_type="daily"))
    assert (b1["status"], b1["synthetic"]) == ("generated", True)
    sec = {s["key"]: s for s in b1["sections"]}
    assert list(sec) == ["new_since_last_brief", "competitor_moves", "trends", "opportunities",
                         "creative_references", "data_gaps"]
    new = sec["new_since_last_brief"]
    assert (new["status"], new["content"]["count"]) == ("ok", 1)
    assert new["evidence_item_ids"] == [world["an"]["sip1"]]
    assert [(m["name"], m["new_items"]) for m in sec["competitor_moves"]["content"]] == [("PA Rival Alpha", 1)]
    assert sec["trends"]["content"]["status"] == "ok" and sec["trends"]["status"] == "ok"
    assert sec["data_gaps"]["content"]["quarantined_new_items"] == 1
    assert {g["name"] for g in sec["data_gaps"]["content"]["gaps"]} == {f"{AN} yt source", f"{AN} web source"}
    cited = set().union(*(set(s["evidence_item_ids"]) for s in b1["sections"]))
    assert cited <= _live(world) and not cited & _excluded(world) and set(b1["item_ids"]) == cited
    assert wire_errors(b1) == []
    # nothing new since the first brief
    b2 = _svc(db, settings, BASE + timedelta(minutes=1)).generate_brief(
        _p("pub"), AN, BriefRequest(title="PA daily brief 2", brief_type="daily"))
    s2 = {s["key"]: s for s in b2["sections"]}
    assert (s2["new_since_last_brief"]["status"], s2["new_since_last_brief"]["content"]["count"]) == ("no_data", 0)
    # review: a person with a write role; deterministic generation is never a review
    path = f"{I}/briefs/{b1['brief_id']}/review"
    r = client.post(path, headers=H("pub"), params={"brand_id": AN}, json={"decision": "reviewed"})
    assert (r.status_code, r.json()["error_code"]) == (403, "HUMAN_REVIEW_REQUIRED")
    assert client.post(path, headers=H("viewer"), params={"brand_id": AN}, json={"decision": "reviewed"}
                       ).status_code == 403
    assert client.post(path, headers=H("editor_an2"), params={"brand_id": AN2}, json={"decision": "reviewed"}
                       ).status_code == 404  # another brand's brief is not found
    assert client.post(path, headers=H("editor_an2"), params={"brand_id": AN}, json={"decision": "reviewed"}
                       ).status_code == 403  # and that brand's principal cannot claim this brand
    r = client.post(path, headers=H("editor"), params={"brand_id": AN}, json={"decision": "reviewed", "note": "ok"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["reviewed_by"]) == ("reviewed", "m40r-pa-an-editor")
    assert wire_errors(r.json()) == []
    r = client.post(path, headers=H("editor"), params={"brand_id": AN}, json={"decision": "rejected"})
    assert (r.status_code, r.json()["error_code"]) == (409, "BRIEF_NOT_REVIEWABLE")
    r = client.post(f"{I}/briefs/{b2['brief_id']}/review", headers=H("editor"), params={"brand_id": AN},
                    json={"decision": "rejected"})
    assert r.json()["status"] == "archived"


# ---- Central Brain research context ---------------------------------------------------------------------------------
def _ctx(db, tenant: str, brand: str, actor: str = "m40r-pa-cb"):
    from brain_nexus.agents.central_brain.context import ContextEngine
    from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
    from brain_nexus.agents.central_brain.intent import normalize
    from brain_nexus.tests.conftest import principal

    req = ObjectiveRequest(objective="Explain SIP investing for beginners", brand_id=brand, property_id=None,
                           platform="whatsapp", channel_id=f"{brand}-whatsapp-1")
    return ContextEngine(db).assemble(principal(actor=actor, tenant=tenant, brand=brand, prop=None), req,
                                      normalize(req), [], {})


def test_central_brain_context_carries_the_brands_research_and_nothing_else(db, world):
    from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust
    from brain_nexus.agents.central_brain.intelligence_hub import research_reference_sample
    from brain_nexus.agents.central_brain.skills_fm1_supporting import ReferenceIn

    ctx = _ctx(db, world["t1"], AN)
    mr = ctx.get("market_research")
    assert (mr.status, mr.trust, mr.source) == (ContextStatus.AVAILABLE, Trust.UNTRUSTED,
                                                "db:research_items+research_sources")
    assert set(mr.ref_ids) == {f"research:{i}" for i in _live(world)} and "market_research" not in ctx.missing
    refs = [ReferenceIn(**v) for v in mr.value]
    by_id = {r.reference_id: r for r in refs}
    assert by_id[f"research:{world['an']['sip1']}"].access_scope == "public"  # public API terms
    assert by_id[f"research:{world['an']['sip3']}"].access_scope == "authorized"  # licensed
    assert by_id[f"research:{world['an']['sip3']}"].audience_questions == ("Is a SIP better than a lump sum?",)
    assert all(r.rights_status == "permitted" and r.reported_metrics is None for r in refs)
    assert by_id[f"research:{world['an']['sip1']}"].topics == ("SIP investing",)
    # another brand of the same tenant sees only its own research
    other = _ctx(db, world["t1"], AN2).get("market_research")
    assert set(other.ref_ids) == {f"research:{world['an2'][k]}" for k in ("x1", "x2", "x3", "x4")}
    # a brand without research assembles exactly the item it always had
    empty = _ctx(db, world["t1"], EMPTY)
    assert empty.get("market_research") == ContextItem(key="market_research", status=ContextStatus.MISSING,
                                                       value=None, source="none:no_authorized_research_source",
                                                       trust=Trust.SYSTEM)
    assert "market_research" in empty.missing
    # the database never hands one tenant another tenant's rows, even when asked for the brand by name
    assert research_reference_sample(db, world["t2"], AN) == ([], [])


def test_c010_competitor_study_runs_on_the_research_sample(db, world):
    from brain_nexus.agents.central_brain.skills_b7d_routing import fm1_inputs
    from brain_nexus.agents.central_brain.skills_fm1_supporting import CompetitorStudyInput, competitor_reference_study

    class RT:
        def use_tool(self, _name):
            return None

    ctx = _ctx(db, world["t1"], AN)
    inputs = fm1_inputs("RP-W05-COMPETITOR-REFERENCES", "A07", "C010", "W05", ctx,
                        {"opportunities": [{"topic": "SIP investing"}]})
    res = competitor_reference_study(RT(), CompetitorStudyInput(**inputs))
    out = res.output
    assert out.availability == "AVAILABLE" and res.status.value == "NEEDS_REVIEW"
    (row,) = [r for r in out.coverage_map if r.topic == "SIP investing"]
    assert set(row.reference_ids) == {f"research:{world['an'][k]}" for k in ("sip1", "sip2", "sip3", "sip4", "sip5",
                                                                                "old1")}
    assert row.owned_coverage == "GAP" and out.gap_hypotheses[0].status == "HYPOTHESIS"
    assert set(out.gap_hypotheses[0].evidence_reference_ids) == set(row.reference_ids)
    # the brand without research: the study stays held and requests a permitted manual observation
    empty = fm1_inputs("RP-W05-COMPETITOR-REFERENCES", "A07", "C010", "W05", _ctx(db, world["t1"], EMPTY),
                       {"opportunities": [{"topic": "SIP investing"}]})
    assert empty["references"] is None
    held = competitor_reference_study(RT(), CompetitorStudyInput(**empty))
    assert held.output.availability == "UNAVAILABLE" and held.status.value == "HELD"


def test_creative_brief_is_built_from_the_brands_research(db, world):
    from brain_nexus.agents.central_brain.intelligence_hub import creative_brief_inputs, evidence_for_topic
    from brain_nexus.media.composer.creative_brief import ContentGoal, brief_from_intelligence

    inputs = creative_brief_inputs(db, world["t1"], AN, "SIP investing", ["sip"])
    assert {c["name"] for c in inputs["research_context"]["competitors"]} == {"PA Rival Alpha", "PA Rival Beta",
                                                                              "PA Rival Quiet"}
    ev_ids = {e["id"] for e in inputs["evidence_items"]}
    assert ev_ids and ev_ids <= {f"research:{i}" for i in _live(world)} and inputs["synthetic"] is True
    brief = brief_from_intelligence(tenant_id=uuid.uuid5(uuid.NAMESPACE_URL, world["t1"]),
                                    brand_id=uuid.uuid5(uuid.NAMESPACE_URL, AN), brief_id="m40r-pa-brief",
                                    goal=ContentGoal.EDUCATE, format_keys=("whatsapp_static",), topic="SIP investing",
                                    **inputs)
    (angle,) = brief.topic_angles
    assert set(angle.evidence_refs) <= ev_ids and set(brief.source_refs) <= ev_ids and brief.synthetic is True
    assert "sip" in angle.keywords and angle.trending is True  # the analysis run above left a trending signal
    assert {c.name for c in brief.competitors} == {"PA Rival Alpha", "PA Rival Beta", "PA Rival Quiet"}
    # keywords are literal text: a SQL wildcard or a regular expression never widens the match
    assert evidence_for_topic(db, world["t1"], AN, ["%"]) == ()
    assert evidence_for_topic(db, world["t1"], AN, [".*"]) == ()
    assert evidence_for_topic(db, world["t2"], AN, ["sip"]) == ()


# ---- promotion to brand knowledge, retention ------------------------------------------------------------------------
def test_promotion_is_a_persons_pending_proposal_reviewed_by_someone_else(client, admin_engine, world):
    item = world["an"]["sip3"]
    path = f"{I}/items/{item}/promote"
    r = client.post(path, headers=H("pub"), params={"brand_id": AN})
    assert (r.status_code, r.json()["error_code"]) == (403, "HUMAN_REQUIRED")
    assert client.post(path, headers=H("viewer"), params={"brand_id": AN}).status_code == 403
    q = client.post(f"{I}/items/{world['an']['quar']}/promote", headers=H("editor"), params={"brand_id": AN})
    assert (q.status_code, q.json()["error_code"]) == (409, "ITEM_QUARANTINED")
    assert client.post(f"{I}/items/{world['an2']['x1']}/promote", headers=H("editor"), params={"brand_id": AN}
                       ).status_code == 404
    r = client.post(path, headers=H("editor"), params={"brand_id": AN})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["approval_state"], out["duplicate"]) == ("PENDING", False) and out["chunks"] >= 1
    chunk = out["knowledge_chunk_id"]
    again = client.post(path, headers=H("editor"), params={"brand_id": AN}).json()
    assert (again["knowledge_chunk_id"], again["duplicate"]) == (chunk, True)
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT source_kind, source_ref, approval_state, actor_id, synthetic FROM memory_chunks "
                             "WHERE chunk_id=:c"), {"c": chunk}).mappings().one()
    assert dict(row) == {"source_kind": "research", "source_ref": f"research_item:{item}",
                         "approval_state": "PENDING", "actor_id": "m40r-pa-an-editor", "synthetic": True}
    detail = client.get(f"{I}/items/{item}", headers=H("pub"), params={"brand_id": AN}).json()
    assert detail["knowledge"] == {"chunk_id": chunk, "status": "PENDING"}
    review = f"/sandbox/v1/knowledge/chunks/{chunk}/review"
    r = client.post(review, headers=H("editor"), json={"brand_id": AN, "decision": "APPROVED", "note": "self check"})
    assert r.status_code == 403, r.text  # the person who promoted it cannot approve it
    r = client.post(review, headers=H("reviewer"), json={"brand_id": AN, "decision": "APPROVED",
                                                         "note": "independent review"})
    assert r.status_code == 200, r.text
    detail = client.get(f"{I}/items/{item}", headers=H("pub"), params={"brand_id": AN}).json()
    assert detail["knowledge"]["status"] == "APPROVED"


def test_retention_purges_expired_research_but_keeps_promoted_items(client, admin_engine, world):
    t = world["t1"]
    with admin_engine.begin() as c:
        sid = str(_insert(c, "INSERT INTO research_sources (tenant_id, brand_id, source_type, name, collector, "
                             "permission_basis) VALUES (:t, :b, 'website', 'PA retention site', 'fixture', 'licensed') "
                             "RETURNING source_id", t=t, b=AN3))
        run = str(_insert(c, "INSERT INTO research_collections (tenant_id, brand_id, source_id, status, mode, trigger, "
                             "collector) VALUES (:t, :b, :s, 'completed', 'backfill', 'api', 'fixture') "
                             "RETURNING collection_id", t=t, b=AN3, s=sid))
        raws = []
        for n, exp in (("old", _d(1)), ("new", BASE + timedelta(days=30))):
            payload = f"<html>PA retention {n}</html>"
            raws.append(str(_insert(
                c, "INSERT INTO research_raw_evidence (tenant_id, brand_id, source_id, collection_id, collector, "
                   "content_type, payload, payload_sha256, external_ref, expires_at) VALUES (:t, :b, :s, :c, 'fixture', "
                   "'text/html', :p, :h, :r, :e) RETURNING raw_evidence_id", t=t, b=AN3, s=sid, c=run, p=payload,
                h=hashlib.sha256(payload.encode()).hexdigest(), r=f"pa-retention-{n}", e=exp)))
        items = {}
        for n, exp, chunk in (("expired", _d(1), None), ("promoted", _d(1), str(uuid.uuid4())),
                              ("current", BASE + timedelta(days=30), None)):
            items[n] = str(_insert(
                c, "INSERT INTO research_items (tenant_id, brand_id, source_id, collection_id, item_type, title, "
                   "expires_at, knowledge_chunk_id, raw_evidence_id, synthetic) VALUES (:t, :b, :s, :c, 'article', "
                   ":ti, :e, :k, :r, true) RETURNING item_id", t=t, b=AN3, s=sid, c=run, ti=f"PA retention {n}",
                e=exp, k=chunk, r=raws[0] if n == "expired" else raws[1]))
        c.execute(text("INSERT INTO trend_signals (tenant_id, brand_id, signal_type, title, expires_at) VALUES "
                       "(:t, :b, 'custom', 'PA expired signal', :e), (:t, :b, 'custom', 'PA live signal', :f)"),
                  {"t": t, "b": AN3, "e": _d(1), "f": BASE + timedelta(days=3)})
    assert client.post(f"{I}/retention/apply", headers=H("pub"), params={"brand_id": AN3}).status_code == 403
    r = client.post(f"{I}/retention/apply", headers=H("pub_an3"), params={"brand_id": AN3})
    assert r.status_code == 200, r.text
    out = r.json()
    assert wire_errors(out) == []
    assert {k: out[k] for k in ("raw_evidence_deleted", "items_deleted", "promoted_items_kept", "signals_expired")} == \
        {"raw_evidence_deleted": 1, "items_deleted": 1, "promoted_items_kept": 1, "signals_expired": 1}
    with admin_engine.connect() as c:
        left = dict(c.execute(text("SELECT title, processing_status FROM research_items WHERE brand_id=:b"),
                              {"b": AN3}).all())
        assert left == {"PA retention promoted": "archived", "PA retention current": "raw"}
        assert c.execute(text("SELECT count(*) FROM research_raw_evidence WHERE brand_id=:b"),
                         {"b": AN3}).scalar_one() == 1
        assert c.execute(text("SELECT status FROM trend_signals WHERE brand_id=:b AND title='PA live signal'"),
                         {"b": AN3}).scalar_one() == "active"
    again = client.post(f"{I}/retention/apply", headers=H("pub_an3"), params={"brand_id": AN3}).json()
    assert {k: again[k] for k in ("raw_evidence_deleted", "items_deleted", "promoted_items_kept",
                                  "signals_expired")} == dict.fromkeys(("raw_evidence_deleted", "items_deleted",
                                                                        "promoted_items_kept", "signals_expired"), 0)


def test_revoking_a_source_revokes_its_promoted_knowledge_and_leaves_the_analysis(client, db, settings, admin_engine,
                                                                                world):
    """Runs last: it removes the website source's research from the analysis brand."""
    sid = world["an"]["s:web"]
    r = client.post(f"{I}/sources/{sid}/revoke", headers=H("pub"), params={"brand_id": AN},
                    json={"reason": "permission withdrawn"})
    assert r.status_code == 403, r.text  # promoted knowledge: an editor decides
    r = client.post(f"{I}/sources/{sid}/revoke", headers=H("editor"), params={"brand_id": AN},
                    json={"reason": "permission withdrawn"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["knowledge_revoked"] >= 1 and out["items_revoked"] == 6
    with admin_engine.connect() as c:
        ch = c.execute(text("SELECT knowledge_chunk_id FROM research_items WHERE item_id=:i"),
                       {"i": world["an"]["sip3"]}).scalar_one()
        assert c.execute(text("SELECT count(*) FROM memory_revocations WHERE chunk_id=:c"), {"c": ch}).scalar_one() == 1
    assert client.get(f"{I}/items/{world['an']['sip3']}", headers=H("pub"), params={"brand_id": AN}
                      ).status_code == 404
    tr = _svc(db, settings).trend_report(_p("pub"), AN, 7)
    # SIP keeps 2 current + 1 previous items (YouTube only) and Loans keeps the own item: both below the minimum
    assert [(e["topic"], e["current_count"], e["sources"]) for e in tr["topics"]] == [("index_funds", 3, 1)]
    op = _svc(db, settings).opportunity_report(_p("pub"), AN, 14)
    assert {o["topic"]: o["external_count"] for o in op["opportunities"]} == {"sip": 3, "index_funds": 3}
    web_ids = {f"research:{world['an'][k]}" for k in ("sip3", "sip4", "debt1", "debt2", "debt3", "debt4")}
    assert not set(_ctx(db, world["t1"], AN).get("market_research").ref_ids) & web_ids
