"""A WhatsApp update of words only is a format of the production (Mission 45, PROPOSED): no picture is ordered, a person approves exactly
the words, and the approved piece can be planned. Throwaway database, stand-in providers in this process: no key, no spend."""

from __future__ import annotations

import hashlib
import secrets
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.production_package import build_package
from brain_nexus.agents.central_brain.production_script import piece_sha
from brain_nexus.media import media_status
from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.media.creative import language as wording
from brain_nexus.publishing.whatsapp import from_approved
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, stage  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture

NO_FILE = (11, 12, 13, 14)
RUNS = "/sandbox/v1/production/runs"


def ask(**kw):
    return pb.ProductionRunCreate.model_validate({"brand_id": "b", "pipeline": "whatsapp", "topic": "Loss limits", "text_only": True, **kw})


@pytest.mark.parametrize("bad", [{"pipeline": "shorts"}, {"pipeline": "static"}, {"design": {"background": "studio"}}, {"studio": {}}])
def test_only_a_whatsapp_update_without_design_can_be_words_only(bad):
    with pytest.raises(ValidationError, match="text only"):
        ask(**bad)
    assert ask().text_only and not pb.ProductionRunCreate(brand_id="b", pipeline="whatsapp").text_only


def test_the_highest_cost_of_a_words_only_piece_has_no_picture():
    assert ClientSpending._format(ask()) == "text_only"
    from brain_nexus.media.benchmark.costs import orders_of
    from brain_nexus.media.piece_limits import MOST

    of = lambda f: [o["engine"] for o in orders_of(SimpleNamespace(most=MOST[f], presenter_engine="avatar_3"), {})]  # noqa: E731
    assert of("text_only") == ["openai_text"] and "openai_image" in of("social_static")


def test_the_package_misses_no_picture_but_an_update_with_a_picture_does():
    words = f"Decide first.\n\n{FINANCE_DISCLAIMER}"
    assert build_package("whatsapp", text=words, text_only=True)["complete"] is True
    assert build_package("whatsapp", text=words)["missing"] == ["image_card"]
    assert build_package("whatsapp", text="", text_only=True)["complete"] is False


def test_a_draft_of_a_required_sentence_is_remembered(monkeypatch):
    """A text-only piece shows the notice in its words: a wording that nobody approved bars its publication like in a picture."""
    ctx = lambda **st: SimpleNamespace(req={"text_only": True, "language": "hi"}, st=st)  # noqa: E731
    monkeypatch.setattr(wording, "draft", lambda _lang, s: s if s == "not approved" else None)
    for notice, want in (("not approved", ["notice:hi"]), ("approved", []), (None, [])):
        c = ctx(script={"notice": notice})
        with pytest.raises(pb._NotApplicable, match="TEXT_ONLY"):
            pb._Ctx._words_only(c)
        assert c.st["draft_wording"] == want and c.st["text_only"] is True
    c = SimpleNamespace(req={}, st={})
    assert pb._Ctx._words_only(c) is None and c.st == {}


def test_a_simulated_words_only_run_makes_no_file_and_can_never_be_published(db, settings, admin_engine, tmp_path, monkeypatch):
    for k, d in (("BN_PRODUCTION_RUNS_DIR", "runs"), ("BN_MEDIA_STORE_DIR", "media")):
        monkeypatch.setenv(k, str(tmp_path / d))
    b, prop = f"brand-m45text-{secrets.token_hex(3)}", f"prop-{secrets.token_hex(3)}"
    pr = inprocess.principals(T1, b, prop, "m45text")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=b, property_id=prop)
    author = next(k for k, v in pr.table.items() if "publisher" in v["roles"])
    with inprocess.build_client(settings, db, pr.table) as c:
        def start(key, **kw):
            return c.post(RUNS, headers={"Authorization": f"Bearer {author}", "Idempotency-Key": key}, json={
                "brand_id": b, "property_id": prop, "pipeline": "whatsapp", "ai_mode": "mock", **kw})

        assert start("no", text_only=True, pipeline="shorts").status_code == 422
        r = start("one", text_only=True, planned_date=(date.today() + timedelta(days=120)).isoformat())
        assert r.status_code == 202, r.text
        v = r.json()
    st = {s["index"]: s for s in v["stages"]}
    assert {st[i]["status"] for i in NO_FILE} == {"NOT_APPLICABLE"}, [(i, st[i]["status"], st[i]["reason"]) for i in NO_FILE]
    assert "words only" in st[14]["reason"] and not any(s["media"] for s in v["stages"])
    assert (v["run_status"], st[16]["status"]) == ("AWAITING_APPROVAL", "WAITING")
    aid = v["waiting_for"]["approval_id"]
    with db.scoped(T1, b) as conn:
        assert conn.execute(text("SELECT result->'state'->'text_only' FROM brain_executions WHERE execution_id=:e"),
                            {"e": v["run_id"]}).scalar() is True
        assert from_approved.piece(conn, T1, b, aid) is None  # its words are samples
        assert media_status.of_approval(conn, T1, b, aid) is None


def test_a_real_words_only_piece_is_bought_reviewed_and_can_be_planned(client, monkeypatch, db, settings, admin_engine):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "txt")
    x.allow()
    body = {k: v for k, v in x.piece().items() if k not in ("design", "studio")} | {"pipeline": "whatsapp"}
    words, picture = x.offer({**body, "text_only": True}), x.offer(body)
    assert words["possible"] and words["max_microcredits"] < picture["max_microcredits"]
    v = x.pay({**body, "text_only": True})
    x.work(v["run_id"])
    done = x.get_run(v["run_id"])
    assert x.fake.calls == {"openai": 1}, x.fake.calls  # the script and nothing else
    assert {stage(done, i)["status"] for i in NO_FILE} == {"NOT_APPLICABLE"}, [stage(done, i)["reason"] for i in NO_FILE]
    assert (done["run_status"], stage(done, 16)["status"]) == ("AWAITING_APPROVAL", "WAITING"), stage(done, 16)["reason"]
    aid = done["waiting_for"]["approval_id"]
    with db.scoped(x.tn, x.b) as conn:
        p = from_approved.piece(conn, x.tn, x.b, aid)
        s = conn.execute(text("SELECT result->'state'->'script' FROM brain_executions WHERE execution_id=:e"), {"e": v["run_id"]}).scalar()
        assert p["text_only"] and p["files"] == [] and p["sha256"] == piece_sha(s["sha256"], [])
        assert p["text_sha256"] == hashlib.sha256(p["text"].encode()).hexdigest() == s["sha256"]
        assert conn.execute(text("SELECT asset_sha256, decision FROM approvals WHERE approval_id=:a"), {"a": aid}).one() == (p["sha256"], "PENDING")
        was = media_status.of_approval(conn, x.tn, x.b, aid)
        assert was["origin"] == "REAL_AI_GENERATED" and was["release"] != "APPROVED_FOR_PUBLICATION"  # a person decides first
        assert from_approved.refusal(conn, x.tn, x.b, aid, p["post_sha256"], []) is not None
    with db.scoped(T1, "brand-other") as conn:
        assert from_approved.piece(conn, T1, "brand-other", aid) is None  # another client never sees it
