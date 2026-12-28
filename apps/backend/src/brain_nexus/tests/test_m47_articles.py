"""An article written by the language model (Mission 47, C065, PROPOSED): the way of every real piece, words only. One order for the
script and nothing else; a person approves exactly its words; it is in no calendar, and it can never become a post because publishing on a
website is switched off. Throwaway database, stand-in providers in this process: no key, no spend."""

from __future__ import annotations

import secrets
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.agents.central_brain import production_design as pd
from brain_nexus.agents.central_brain import production_script as ps
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.intelligence import script_task as sc
from brain_nexus.agents.central_brain.production_package import build_package, pipeline_view
from brain_nexus.core import content_passport as CP
from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.publishing.whatsapp import from_approved
from brain_nexus.scenarios import inprocess
from brain_nexus.scenarios.runner import SCENARIOS
from brain_nexus.tests import m44_real as MR
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.m44_support import COMMERCIAL, approve_waiting
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, stage  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_commercial_db import A, BOSS, CHARGES, M, fresh, price_body, refused, start, world  # noqa: F401

RUNS = "/sandbox/v1/production/runs"
NOT_FOR_AN_ARTICLE = (11, 12, 13, 14, 17, 18, 19)
WORDS = {"title": "Decide your loss before you trade", "hook": "What may one trade cost?", "key_message": "A calm limit comes first.",
         "points": [{"heading": "Write it down", "text": "The limit is on paper. " * 12}, {"heading": "Then the size", "text": "The size follows it. " * 12}],
         "closing": "Read it again tomorrow.", "language": "en", "format": "article"}


def ask(**kw):
    return pb.ProductionRunCreate.model_validate({"brand_id": "b", "pipeline": "article", "topic": "Loss limits", **kw})


# ---- the request, the words, the package (no database) -----------------------------------------------------------------------------
def test_an_article_is_always_words_only_and_has_no_day():
    assert ask().text_only and ask(text_only=False).text_only
    for bad in ({"planned_date": "2027-05-01"}, {"slot_local": "10:00"}, {"studio": {}}, {"design": {"background": "studio"}},
                {"design": {"format": "carousel"}}):
        with pytest.raises(ValidationError):
            ask(**bad)
    assert "article" not in SCENARIOS and pb.stage_model()["pipelines"]["article"]["platform"] == "website"


def test_it_costs_what_a_piece_of_words_costs_and_no_picture_can_be_bought():
    assert ClientSpending._format(ask()) == "text_only" and pd.REAL_PIECE["article"] == 0


def test_the_writer_is_asked_for_sections_and_paragraphs_and_the_answer_is_measured():
    shape = sc.SHAPES["article"]
    assert shape.points[0] >= 5 and shape.words[0] >= 300 and not shape.spoken and shape.on_camera is None
    assert sc.ScriptPoint.model_fields["text"].metadata[1].max_length == 600
    given = SimpleNamespace(format="article", language="en", category="", topic="Forex for beginners",
                            knowledge=[SimpleNamespace(item_id=f"ev{i}", text=c) for i, (_t, c) in enumerate(MR.facts())])
    ev = "\n".join(f"<<<EVIDENCE evidence_id={k.item_id} trust=trusted kind=knowledge>>>\n{k.text}\n<<<END" for k in given.knowledge)
    said = f"format=article points_min={shape.points[0]} words_per_point={shape.per_point} spoken=False language=en\n{ev}"
    out = sc.ScriptOut.model_validate(MR.script(SimpleNamespace(messages=[SimpleNamespace(parts=[SimpleNamespace(text=said)])])))
    assert sc._checks(out, given, None) == []
    short = out.model_copy(update={"points": tuple(p.model_copy(update={"text": "Too short to explain it."}) for p in out.points)})
    assert any("words in hook" in e for e in sc._checks(short, given, None))


def test_the_text_has_headings_of_their_own_and_the_view_of_a_search_engine_comes_from_it():
    words = ps.text_of(WORDS)
    assert "\n\nWrite it down\nThe limit" in words and words.startswith(WORDS["title"])
    assert ps.text_of({**WORDS, "format": "social_static"}) != words  # every other piece reads as before
    view = ps.search_view({**WORDS, "title": WORDS["title"] + " and never look back at a loss again", "key_message": "A calm limit comes first. " * 12})
    assert len(view["title"]) <= 60 and len(view["description"]) <= 155 and view["slug"].startswith("decide-your-loss")
    assert ps.search_view({**WORDS, "title": "नुकसान की सीमा", "language": "hi"})["slug"].startswith("article-")


def test_the_package_misses_no_file_but_everything_an_article_needs():
    whole = build_package("article", text=f"{ps.text_of(WORDS)}\n\n{FINANCE_DISCLAIMER}", metadata=ps.search_view(WORDS), text_only=True)
    assert whole["complete"] is True and whole["files"] == [] and whole["publish"] == "BLOCKED"
    assert build_package("article", text=ps.text_of(WORDS), metadata=ps.search_view(WORDS))["missing"] == ["disclaimer"]
    bare = build_package("article", text="A line.", financial=False)
    assert bare["failing"] == ["article_text"] and set(bare["missing"]) == {"article_sections", "search_title", "search_description", "page_address"}
    view = {x["key"]: x for x in pipeline_view([], whole, "article")}
    assert view["subtitles"]["status"] == "NOT_APPLICABLE" and view["metadata"]["status"] == "PASS"


def test_an_article_never_becomes_a_post(monkeypatch):
    p = {"script": {"format": "article"}, "text_only": True, "files": [], "post_sha256": "x", "sha256": "y"}
    monkeypatch.setattr(from_approved, "piece", lambda *_a: p)
    conn = SimpleNamespace(execute=lambda *_a: SimpleNamespace(scalar=lambda: "y"))
    code, why = from_approved.refusal(conn, "t", "b", "00000000-0000-0000-0000-000000000001", "x", [])
    assert code == "WEBSITE_OFF" and "switched off" in why


# ---- the whole way (throwaway database) ---------------------------------------------------------------------------------------------
def test_a_practice_article_waits_for_a_person_and_is_in_no_calendar(db, settings, tmp_path, monkeypatch):
    for k, d in (("BN_PRODUCTION_RUNS_DIR", "runs"), ("BN_MEDIA_STORE_DIR", "media")):
        monkeypatch.setenv(k, str(tmp_path / d))
    b, prop = f"brand-m47art-{secrets.token_hex(3)}", f"prop-{secrets.token_hex(3)}"
    pr = inprocess.principals(T1, b, prop, "m47art")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=b, property_id=prop)
    author = next(k for k, v in pr.table.items() if "publisher" in v["roles"])
    with inprocess.build_client(settings, db, pr.table) as c:
        def ask_for(key, **kw):
            return c.post(RUNS, headers={"Authorization": f"Bearer {author}", "Idempotency-Key": f"{b}-{key}"}, json={
                "brand_id": b, "property_id": prop, "pipeline": "article", "ai_mode": "mock", **kw})

        assert ask_for("day", planned_date="2027-05-01").status_code == 422
        r = ask_for("one")
        assert r.status_code == 202, r.text
        v = r.json()
        st = {s["index"]: s for s in v["stages"]}
        assert v["run_status"] == "AWAITING_APPROVAL", [(i, s["status"], s["reason"]) for i, s in st.items() if s["status"] != "PASS"]
        assert v["workflow_id"] == "W11" and v["synthetic"] is True and v["channel_id"] == f"{b}-website"
        assert {st[i]["status"] for i in (11, 12, 13, 14)} == {"NOT_APPLICABLE"} and not any(s["media"] for s in v["stages"])
        assert v["package"]["content_type"] == "article"
        with db.scoped(T1, b) as conn:
            assert conn.execute(text("SELECT count(*) FROM content_calendar_entries WHERE brand_id = :b"), {"b": b}).scalar_one() == 0
            assert from_approved.piece(conn, T1, b, v["waiting_for"]["approval_id"]) is None  # its words are samples
        # the same subject again: nothing is written until a person says what the second one is for
        again = {s["index"]: s for s in ask_for("two").json()["stages"]}
        assert again[5]["status"] == "HELD" and "already has an article" in again[5]["reason"]
        third = ask_for("three", other_purpose="For readers who know the basics").json()
        assert third["run_status"] == "AWAITING_APPROVAL", [(s["index"], s["status"], s["reason"]) for s in third["stages"] if s["status"] != "PASS"]


def test_the_agents_check_an_article_as_words_nobody_listens_and_a_person_decides(db, settings, tmp_path, monkeypatch):
    """PROPOSED ADR-0080. Also with routine operation on, and also in a practice run: an article never goes on by itself, because the website is off."""
    from brain_nexus.core import ai_governance as AG

    for k, d in (("BN_PRODUCTION_RUNS_DIR", "runs"), ("BN_MEDIA_STORE_DIR", "media")):
        monkeypatch.setenv(k, str(tmp_path / d))
    b, prop = f"brand-m47art-{secrets.token_hex(3)}", f"prop-{secrets.token_hex(3)}"
    pr = inprocess.principals(T1, b, prop, "m47art")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=b, property_id=prop)
    with db.scoped(T1, b) as conn:
        conn.execute(text("INSERT INTO ai_review_settings (tenant_id, brand_id, mode, statement, person_name, actor_id) VALUES (:t, :b, 'ROUTINE', :s, 'Nora Named', 'nora')"),
                     {"t": T1, "b": b, "s": AG.STATEMENT["ROUTINE"]})
    head = {"Authorization": f"Bearer {next(k for k, v in pr.table.items() if 'publisher' in v['roles'])}"}
    with inprocess.build_client(settings, db, pr.table) as c:
        v = c.post(RUNS, headers={**head, "Idempotency-Key": "checked"}, json={"brand_id": b, "property_id": prop, "pipeline": "article", "ai_mode": "mock"}).json()
        assert v["run_status"] == "AWAITING_APPROVAL", v
        p = c.get(f"/sandbox/v1/ai-review/pieces/{v['run_id']}", headers=head).json()
    assert p["checked"] and len(p["checks"]) == 3 and "MISSING" not in {x["result"] for x in p["checks"]} and p["goes_on"] == "person", p
    assert AG.why("WEBSITE_OFF") in p["why"] and AG.why("NOBODY_LISTENED") not in p["why"] and not p["listening"]["needed"]
    with db.scoped(T1, b) as conn:
        assert AG.requests_of(conn, T1, b) == 3
        assert conn.execute(text("SELECT count(*) FROM ai_routine_releases WHERE brand_id = :b"), {"b": b}).scalar_one() == 0


def _article(x, **kw):
    return {k: v for k, v in x.piece().items() if k not in ("design", "studio", "planned_date", "slot_local")} | {"pipeline": "article", **kw}


def test_a_real_article_is_one_order_and_a_person_decides_about_exactly_its_words(client, monkeypatch, db, settings):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "art")
    body = _article(x)
    assert x.offer(body)["possible"] is False  # nobody has allowed any money
    x.allow()
    offer = x.offer(body)
    assert offer["possible"], offer["missing"]
    v = x.pay(body)
    assert x.fake.calls == {}  # the start alone orders nothing
    x.work(v["run_id"])
    done = x.get_run(v["run_id"])
    assert x.fake.calls == {"openai": 1}, [(s["index"], s["status"], s["reason"]) for s in done["stages"] if s["status"] != "PASS"]
    assert (done["run_status"], stage(done, 16)["status"]) == ("AWAITING_APPROVAL", "WAITING"), [
        (s["index"], s["status"], s["reason"]) for s in done["stages"] if s["status"] != "PASS"]
    assert {stage(done, i)["status"] for i in (11, 12, 13, 14)} == {"NOT_APPLICABLE"}
    assert done["package"]["complete"] is True, (done["package"]["missing"], done["package"]["failing"])
    aid = done["waiting_for"]["approval_id"]
    with db.scoped(x.tn, x.b) as conn:
        assert conn.execute(text("SELECT workflow_kind FROM client_paid_runs WHERE execution_id=:e"), {"e": v["run_id"]}).scalar() == "article"  # budgets see it
        s = conn.execute(text("SELECT result->'state'->'script' FROM brain_executions WHERE execution_id=:e"), {"e": v["run_id"]}).scalar()
        a = conn.execute(text("SELECT asset_sha256, decision, property_id FROM approvals WHERE approval_id=:a"), {"a": aid}).one()
        assert s["format"] == "article" and s["link"]["code"] == "WEBSITE" and "cta" not in s and FINANCE_DISCLAIMER in ps.text_of(s)
        assert (a.asset_sha256, a.decision) == (ps.piece_sha(s["sha256"], []), "PENDING")
        assert conn.execute(text("SELECT count(*) FROM content_calendar_entries WHERE brand_id = :b"), {"b": x.b}).scalar_one() == 0
        p = from_approved.piece(conn, x.tn, x.b, aid)
        assert from_approved.refusal(conn, x.tn, x.b, aid, p["post_sha256"], [])[0] == "WEBSITE_OFF"
        live = CP.of_approval(conn, {"tenant_id": x.tn, "approval_id": aid, "subject_ref": None})
        assert (live.platform, live.format, live.content_id) == ("website", "article", f"pr-{v['run_id']}")
    with db.scoped(T1, "brand-other") as conn:
        assert from_approved.piece(conn, T1, "brand-other", aid) is None  # another client never sees it
    # a second article on the same subject orders nothing
    twice = x.pay(body)
    x.work(twice["run_id"])
    held = x.get_run(twice["run_id"])
    assert "already has an article" in stage(held, 5)["reason"] and x.fake.calls == {"openai": 1}


def test_without_an_answer_of_the_model_there_is_no_article(client, monkeypatch, db, settings):  # noqa: F811
    from brain_nexus.connectors.provider_types import ErrorKind, ProviderError

    x = paid_client(client, monkeypatch, db, settings, "arn")
    x.allow()
    v = x.pay(_article(x))

    def refuse(_provider, _request, _n):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "no answer")

    x.fake.rule = refuse
    x.work(v["run_id"])
    done = x.get_run(v["run_id"])
    assert stage(done, 6)["status"] == "BLOCKED" and "REAL_SCRIPT_MISSING" in stage(done, 6)["reason"]
    with db.scoped(x.tn, x.b) as conn:
        assert conn.execute(text("SELECT count(*) FROM approvals WHERE brand_id = :b AND decision = 'PENDING' AND subject_ref LIKE '%Article%'"),
                            {"b": x.b}).scalar_one() == 0  # the sample of the plan is withdrawn as well


# ---- credits: the price of an article may be missing, then nobody can order one -------------------------------------------------------
def test_an_article_needs_an_approved_credit_price(db, settings, fresh, world, admin_engine):  # noqa: F811
    from brain_nexus.core.commercial import subscriptions as S

    def hold(key):
        with db.scoped(A) as conn:
            return S.hold_piece(conn, A, f"{A}-one", key, "article", "x", work_kind="production_run")

    start(fresh)
    assert "Article" in refused("PLAN_KIND_NOT_INCLUDED", hold, "k1").message  # the plan names its kinds, and an article is none of them
    old = next(x for x in world.plans(BOSS)["items"] if x["plan_id"] == "m45c-basic")
    n, terms = old["history"][0]["version"], old["terms"]["terms"]

    def agree(version, kinds):
        world.set_terms(BOSS, "m45c-basic", {"person_name": "Example Person", "reason": "with articles", "status": "EXAMPLE",
                                             "expected_version": version, "terms": {**terms, "pipelines": kinds}})
        approve_waiting(db, settings)

    agree(n, [*terms["pipelines"], "article"])
    with admin_engine.begin() as c:  # the client begins again, now with this plan
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in COMMERCIAL:
            if t not in ("plan_terms", "credit_price_versions", "shared_cost_shares", "shared_costs", "billing_cases", "billing_case_decisions"):
                c.execute(text(f"DELETE FROM {t} WHERE tenant_id = :t"), {"t": A})
        for t in ("credit_ledger_entries", "credit_reservations", "credit_wallets"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id = :t"), {"t": A})
    start(fresh)
    refused("CREDIT_PRICE_UNKNOWN", hold, "k1")
    last = world.price_versions(BOSS)["items"][0]["version"]
    world.add_price(BOSS, price_body(last, charges={**CHARGES, "article": 3 * M}))
    refused("CREDIT_PRICE_UNKNOWN", hold, "k1")  # entered by one person: it does not count yet
    approve_waiting(db, settings)
    try:
        assert hold("k1")["decision"] == "RESERVED"  # the running period had no price for it: the version in force counts
        with db.scoped(A) as conn:
            assert conn.execute(text("SELECT amount_microcredits, price_version FROM credit_reservations WHERE idempotency_key='run:k1'")).one() == (
                3 * M, last + 1)
    finally:
        with admin_engine.begin() as c:  # the next test begins without it
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM price_decisions WHERE kind='CREDIT_PRICE' AND ref=:v"), {"v": str(last + 1)})
            c.execute(text("DELETE FROM credit_price_versions WHERE version=:v"), {"v": last + 1})
        agree(n + 1, terms["pipelines"])
